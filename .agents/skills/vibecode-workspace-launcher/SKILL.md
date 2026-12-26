---
name: vibecode-workspace-launcher
description: Known pitfalls, verified fixes and verification commands for the VibeCode Workspace launcher, its terminal/browser-tab configurator, and the auto-open-tabs VS Code extension. Use when changing the launcher scripts, the setup wizard, per-project terminals or auto-opened URLs, or when debugging symptoms like tabs opening as empty files, localhost opening in the system browser, a blank Storybook tab, wrong terminal order, or duplicate VS Code icons in the macOS Dock.
---

# VibeCode Workspace launcher

Hard-won knowledge about this launcher. Every pitfall below was hit for real and the
fix was verified on macOS with VS Code 1.138. Read the relevant section **before**
changing behaviour — several of these look like obvious one-liners and are not.

## Where things live

| Thing | Path |
|-------|------|
| Launcher (source of truth) | `workspaces/VibeCode Workspace.command` |
| Project checkbox dialog (JXA/AppKit) | `workspaces/project-selection.js` |
| Only root starter (forwarder into `core/`) | `VibeCode Workspace.command` — reaches the launcher as `launch`, the wizard as `setup` |
| Setup wizard (JXA dialogs) | `workspaces/terminal-setup.js` |
| Auto-open-tabs extension | `workspaces/vscode-extension/auto-open-tabs/` |
| Per-project config (user data) | `~/.config/vibecode-workspace/terminals.json` |
| Generated workspace | `~/.vibe-workspaces/Vibe-Session - A+B.code-workspace` (one file per selection) |
| Tests | `tests/terminals.test.js` |

## Rules that always apply

- **Terminal cleanup is shared.** Direct shell starters bootstrap `core/terminal_session.py` on an Apple Terminal
  TTY; the core CLI and module launches also use it. It closes the matching single-tab window after exit 0, including
  cancellation, and keeps failures visible until Enter. Shared multi-tab windows are preserved. Don't reintroduce success-only flags or per-script closers;
  `VIBECODE_TERMINAL_SESSION_TTY` prevents nested cleanup. Non-interactive invocations and VS Code terminals stay untouched.
- **Never duplicate a starter.** `VibeCode Workspace.command` is the only root starter and a short
  forwarder (`exec python3 "${0:A:h}/core/vibecode.py" "$@"`) so the logic exists exactly once.
  Older root starters (`Launch Workspace.command`, `Setup Workspace.command`, `Local Dev.command`)
  were removed on purpose; they used to be full copies that had to be kept in sync by hand —
  do not reintroduce them. Desktop starters are Finder *aliases*; copying a forwarder to the
  Desktop breaks it, because it resolves the module path relative to its own location.
- **Run the tests after any change:** `node --test tests/*.test.js` (the launcher flags have their own
  `tests/launcher-projects.test.js`).
  They drive the real JXA code with scripted dialog answers, so **adding a dialog to the
  wizard breaks every scripted answer array** — update the answers in the tests too.
- **Codex auto-resume.** Local tasks whose command has the generated form `if command -v codex … then [CODEX_HOME=… ]exec codex …`
  are rewritten at launch to `exec python3 '<workspaces/codex-auto-resume.py>' …` (`CODEX_WRAPPER_VALUE`); saved presets stay as they
  are, SSH tasks and other commands are never touched. Off (no `codex-auto-resume` file in the config folder) the wrapper just
  `execvp`s codex. On, it finds its session by folder and start time in `$CODEX_HOME/sessions`, reads `token_count.rate_limits`
  (`rate_limit_reached_type`, `used_percent`, `resets_at`, `window_minutes` ≥ 1 day = weekly) and `error` events with
  `usage_limit_reached`, then kills the TUI and runs `codex resume <flags> <id> <prompt>`. The interactive TUI cannot be typed into
  from outside, which is why it restarts. Never verified against a real limit hit: the field names come from the Codex binary and
  normal rollouts. Tests: `tests/test_codex_auto_resume.py` (fake `codex` on PATH, temp `CODEX_HOME`).
- Syntax-check shell and embedded JXA before trusting a change:
  ```bash
  zsh -n "workspaces/VibeCode Workspace.command"
  awk '/^osascript -l JavaScript - /{f=1;next} /^JXA$/{f=0} f' \
    "workspaces/VibeCode Workspace.command" > /tmp/jxa.js && node --check /tmp/jxa.js
  ```
- `~/.config/vibecode-workspace/terminals.json` is **user data**, not repo state.
  Changing the default template does not change already-configured projects.
- The launcher uses independent project checkboxes; do not restore the Cmd-dependent
  `choose from list` dialog. An empty JXA result still gives `osascript` a trailing
  newline, so cancellation must check command output rather than file size.
  Otherwise cancelling overwrites the saved selection and workspace with empty lists.
- Terminal startup and split layout come from `vibecodeWorkspace.autoStartTerminals`.
  The extension uses `createTerminal({ location: { parentTerminal: previous } })`
  for a whole group **synchronously, before awaiting any process IDs**. In VS Code
  1.138, parents already opened are serialized as numeric IDs but looked up only by
  their initial extension IDs; awaiting between creations silently produces standalone
  tabs. Commands start directly via `/bin/zsh -l -c`, not `sendText` into an interactive
  shell, which lets Python's environment activation interfere with running agents.
  Each project has its own split group; the control terminal stays separate.
  Disable `python.terminal.activateEnvironment` and
  `python.terminal.activateEnvInCurrentTerminal` in this generated workspace;
  Python activation otherwise types `source .../activate` into agent prompts even
  with a direct shell command. `python-envs.terminal.autoActivationType` is machine-scoped
  and cannot be overridden in a workspace; with no explicit global override, the
  Python Environments extension respects `python.terminal.activateEnvironment`.
  Preserve these splits and the requested start order in the default `panel` layout.
  **VibeCode: Terminal-Layout wählen** saves the VS Code user setting `vibecodeWorkspace.terminalLayout`.
  The opt-in `tabs` and `grid` layouts open project terminals in stacked editor rows, with
  one shared tab group or one pane per terminal respectively. The ungrouped control terminal stays in the panel.
- VS Code's task runner always splits after the **first** terminal of a task group,
  producing `Frontend, Codex 2, Codex 1, Claude, Storybook` despite correct process start
  order. `presentation.group` is retained for manual tasks, not automatic layout.
  `autoStartTasks` remains a fallback for older workspace files; it waits for
  `onDidStartTaskProcess` because `executeTask()` resolves before actual startup.

## Flags the base app relies on

- `--list-projects` prints the project names the selection dialog would show (no side effects).
- `--list-paths` prints `name<TAB>path` exactly as the launcher looks projects up. `terminals.json` (presets) is keyed by that
  path, so anything writing presets must use these paths, not paths it computed itself.
- `--summary` prints one `{"text", "level"}` status line for the app.
- All read-only flags (`--check`, `--list-projects`, `--list-paths`, `--summary`) must stay in the `--cached` list for the
  remote scan, or opening the app window waits on every unreachable SSH host.
- Local search folders (`search-folders.json`, found by `local-folders.py discover`) are added before the sibling scan and
  on every flag, including the read-only ones: a local scan is fast and does not touch the network.
- `--local-dev PROVIDER MODEL CLI` (after the `--project`s, exactly three values, else exit 2) adds a **Local Dev terminal**: a
  `process` task `/bin/zsh local-dev/launcher.zsh start` in the group of the **first selected local project**, with
  `LOCAL_DEV_PROVIDER/MODEL/FRAMEWORK/REPOSITORY_PATH` in its env so Local Dev asks nothing. It sits last in the task array but
  shares that project's `group`, which is what puts it as the last split beside the agents (the extension appends to the last terminal
  of a group). Never created for SSH groups; a missing `local-dev/` prints a hint and the workspace starts without. It is **not** a
  preset terminal: preset rows are skipped for repos with their own preset, so it is added separately like the control terminal.
- `--share` and `--workspace NAME` (before or between the `--project`s; `--workspace` needs a name, else exit 2) only reach the **control terminal's** environment
  (`VIBECODE_WORKSPACE_SHARE` = `1`/`0`, `VIBECODE_WORKSPACE_NAME`): they say whether the window starts shared and under which name. Nothing else changes.
- After the remote search the launcher calls `remote-hosts.py sessions` (cache only, every flag, never a host) and adds the projects of windows other Macs
  have open as ordinary remote projects (same URI as the search, so `add_project` does not duplicate them; a project outside the searched root shows up
  in `--list-projects` while its window is open). `TMP_SHARED` (`label<TAB>project name`) is the **third argument** of `project-selection.js`, which
  lists them above the repositories, one checkbox per label; a checked window selects all its projects once, after the checked repositories. A failing
  `sessions` call only prints a note. `tests/launcher-projects.test.js` fakes `remote-hosts.py`, so keep `sessions` separate from `discover` there.
- `--project NAME` (repeatable) opens exactly those projects **without the dialog** and does not touch
  `last-selection.txt`. Unknown names: partial → notification and continue; none → alert, exit 1.
- The EXIT trap shows a generic "konnte nicht gestartet werden" alert on every non-zero exit. A failure
  that already showed its own alert must set `HANDLED_ERROR=true` first, or the user gets two alerts.

See `.agents/skills/vibecode-core/SKILL.md` for the shortcut side.

## Pitfall 1 — `code <url>` does not open a browser tab

**Symptom:** tabs named `localhost:5173` that are empty text editors showing
"Use Cmd + I to generate code".

`code <url>` treats the URL as a file path and opens an empty untitled editor.
The VS Code CLI has **no `--command` flag** (check `code --help`), so a URL can never be
passed to `simpleBrowser.show` from a shell script. Any approach built on
"just call the CLI with the URL" is a dead end.

## Pitfall 2 — the built-in Simple Browser is a singleton

`simpleBrowser.show` keeps a single `_activeView`; a second call **navigates the existing
tab** instead of opening a second one. Confirmed in
`/Applications/Visual Studio Code.app/Contents/Resources/app/extensions/simple-browser/dist/extension.js`.

So N URLs need N webview panels, which is why `workspaces/vscode-extension/auto-open-tabs`
exists: it creates one `createWebviewPanel` per URL. Do not "simplify" it back onto
`simpleBrowser.show`.

## Pitfall 3 — `allow-popups` in the iframe sandbox leaks to the system browser

**Symptom:** localhost keeps opening in Safari/Chrome over and over.

VS Code forwards popups originating in webview content to the system browser. If the
embedded page calls `window.open()`, an `allow-popups` sandbox lets it escape the editor.
Use exactly the sandbox set the official Simple Browser uses:

```
sandbox="allow-scripts allow-forms allow-same-origin allow-downloads"
```

Never add `allow-popups` or `allow-modals`.

## Pitfall 4 — extension changes need the right kind of restart

- **New extension folder** dropped into `~/.vscode/extensions`: needs a **full quit (⌘Q)
  and relaunch**. "Developer: Reload Window" does *not* pick it up.
- **Code change** in an already-known extension: "Developer: Reload Window" is enough.

The launcher builds a local VSIX and installs it into the selected editor with
`--install-extension ... --force` on every run. A copied extension directory can remain
marked uninstalled in `.obsolete` and never activate, even after restarting the editor.
Do not replace the regular installation with raw file copies. Check registration with:

```bash
# "code" is often not on PATH; fall back to the binary inside the app bundle
"$(command -v code || echo '/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code')" \
  --list-extensions | grep vibecode
```

**The extension also sends a heartbeat** (since 0.0.7) for "Tailscale mit VibeCode starten und beenden": at the very top of `activate()` (before
the trust wait and before any `await`, or untrusted/slow windows never report) it touches `<remote dir>/tailscale-sessions/<pid>.json`
every 15 s, only for windows whose `workspaceFile` has a `.vibe-workspaces` path component (the scheme is deliberately ignored: an SSH window
opens a local `…-SSH-<host>.code-workspace` with `remoteAuthority`, and VS Code may hand its address over with the remote scheme; **which one
it really is was not verified**, if SSH windows never report, Tailscale simply stays on) and only while that folder exists (the extension never
creates it). `deactivate()` and the disposable remove the file. Bump the version in **both** `package.json` and `extension.vsixmanifest`
or the forced install keeps the old code. A VS Code that is already running keeps the old extension until ⌘Q; the watcher is
fail-safe for that (no heartbeat = Tailscale is never disconnected). Tests: `tests/tailscale-heartbeat.test.js` (mocked `vscode`, fake `setInterval`).

**The sidebar view "Einstellungen"** (since 0.0.17, `sidebar-settings.js`) never stores app settings itself: it reads `vibecode settings show` and
writes `vibecode settings NAME on|off` through the root starter. The installed extension lives outside the repo, so `install.zsh` writes the
starter's path into the package as `app-path` (never commit such a file). A new app switch needs `settings_state()` in `core/vibecode.py` and a
row in `macSettings()`. `ELECTRON_*`/`VSCODE_*` are stripped from the environment of these calls. New files must be added to the `cp` line in
`install.zsh`. Tests: `tests/sidebar-settings.test.js`.

**The extension also registers its window for "Local Dev in einem offenen Fenster"** (since 0.0.9): every *local* VibeCode window (same
`.vibe-workspaces` test; never an SSH window, because `createTerminal` would start on the host) writes `<pid>.json` (name, folders,
workspace file, app bundle) to `$VIBECODE_WINDOWS_DIR` (default `~/.config/vibecode-workspace/windows`, mode 0700) on start and every 10 s,
and polls once a second for `<pid>.request.json`. `local-dev/launcher.zsh` lists fresh entries of live pids in its "Wo soll Local Dev
geoeffnet werden?" dialog and writes a request that is **data only** (`id, at, provider, model, framework, repository, script`); the
extension validates every field itself (absolute existing repository, script must be `local-dev/launcher.zsh`, request younger than 30 s,
trusted window), builds the terminal itself (same name as the workspace start, so a running one is only shown) and answers in
`<pid>.result.json`. The race is decided by `rename`: the window moves the request to `.taken`, the launcher moves it to `.cancelled`
after its wait (`LOCAL_DEV_WINDOW_WAIT_SECONDS`, default 8); whoever loses does nothing. A window that is already open keeps the old
extension until "Developer: Reload Window", and a new extension version only reaches VS Code after one workspace start installed the
VSIX. Tests: `tests/local-dev-window.test.js` (extension side) and the `open_windows` tests in `tests/test_local_dev.py` (launcher side).
Never let the request carry a command or a path to run.

**The Activity Bar entry is manifest-only** (since 0.0.14): container `vibecodeWorkspace`, view `vibecodeWorkspace.actions` and `viewsWelcome`
buttons in `package.json`, no data provider (VS Code 1.151 shows the welcome content without one). Preview and phone buttons need a `when`: outside
VibeCode windows only the two terminal commands are registered, any other button would fail there. A new command needs a button too, the packaging test in
`tests/terminal-order.test.js` compares both lists. `displayName` may change, **never `name` or `publisher`**: a new ID installs a second extension.

**One dictation key for every CLI** (since 0.0.18, `dictation.js`, `⌘⌥A`, in every window). The extension only picks the terminal; recording and typing are
VS Code's own `workbench.action.terminal.startVoice`. Verified live in VS Code 1.151 (local window only, SSH was not tried):

- The same command **toggles**: a second call stops and types the text, without Enter. It always uses the *active* terminal, and changing the active terminal
  discards a running dictation (read in its source). That is why a terminal dictated into on purpose stays a target even if its CLI is unknown.
- With the focus in a terminal that terminal wins (`args: true` from the `terminalFocus` keybinding). Otherwise the most recently used terminal with a
  CLI among its processes (`ps`); in SSH windows only the terminal name after ` · ` is available. New CLIs go into `CLIS`.
- `agents.voice.language` = `auto` means VS Code's **display** language, so German speech into an English VS Code was transcribed as `en-US`. The extension
  sets it from `AppleLanguages` once, only while the user has no value. It is application-scoped: a workspace file cannot set it.
- `terminal.show()` alone does not focus an editor terminal; `workbench.action.terminal.focus` after it does.
- VS Code strips punctuation in terminals and lowercases the first letter. Nothing in the extension API can change that.
- Live test without a microphone: separate `--user-data-dir`, `--remote-debugging-port`, real key events over CDP, and `getUserMedia` replaced in the page by a
  `say -o` file (Chromium's fake audio file stays silent, its sandbox cannot read it). `open -g` does **not** keep that window from taking the keyboard once,
  and the user types into it. Start with `--inspect-brk`, and at the first `Debugger.paused` (not earlier) call `app.setActivationPolicy('prohibited')`, replace
  `BrowserWindow.prototype.show`/`focus` and set opacity 0. Kill the instance if that did not report success.

**The preview has two views** (since 0.0.13, user setting `vibecodeWorkspace.previewMode`: `full` or `split`). Verified live in VS Code 1.151:

- **One tab per running dev server** (since 0.0.20): the preview finds them with `discover()` from `mobile-projects.js`, limited to the window's
  folders, and scans every 3 s while it is open (5 minutes), because Storybook is slower than Vite. Local trusted windows only; otherwise, or
  with no server found, it asks for an address. All preview tabs move together (`revealAll`), or the leftover group counts as an agent column.
  pnpm starts Storybook 10 as `storybook/dist/bin/dispatcher.js dev`, so `framework()` must match that path too.
- Terminal editor groups are **locked**, so a new webview opens its **own group** beside them. `splitEditor()` first moves the preview into an
  agent group; otherwise that extra group counts as an agent and the target column is off by one.
- A single row of agents stays a row (since 0.0.15): the preview is one more top-level column. Nesting the row would **stack** it, because VS Code
  alternates the orientation per level and drops nested levels with one child. Only if the 220 px minimum per group leaves the preview clearly
  less than half does `splitEditor()` nest and thus stack. Two layouts in a row leave groups at their minimum size (seen live: 862/220), hence `evenEditorWidths`.
- **A click may blow up one pane** (fixed in 0.0.19): when a group at exactly its minimum width *or* height becomes active, VS Code expands it and shrinks
  all others to their minimum, the preview included. Agents sharing half a window often sit at 220 px, and giving the focus back after opening
  triggers it too. `keepSplit()` halves again on every focus change, but only while the preview is at its minimum; otherwise widths dragged by hand stay.
- Pass `setEditorLayout` **real pixels** whenever a group may hit its minimum. With fractions VS Code first builds the grid 1 px wide, clamps every group
  to its minimum and hands the rest to the *active* group, so the call looks like it did nothing.
- `vscode.setEditorLayout` with fewer groups than exist **merges** the surplus, i.e. it stacks agents into one tab bar. `leaveSplit()` only
  restores the saved layout when the number of agent groups is unchanged.
- Moving a webview with `reveal()` **unpins** its tab (italic title). Files opened from the Explorer land in the only unlocked group, i.e. beside the
  preview, and would replace it; hence `keepEditor`, which needs the tab active. Give the focus back to the same agent afterwards, or the user types into the wrong one.
  `Terminal.show()` does **not** activate an editor group (seen in 5 of 7 live runs); use `workbench.action.focus<First…Eighth>EditorGroup`.
- VS Code restores the split after a restart but not the webview: an empty right group, or the panel stuck on the left. The previous layout
  therefore lives in `workspaceState` (`previewSplit`) and is restored after the terminals started.
- `WebviewPanel.viewColumn` **throws** once the panel is disposed, and it updates asynchronously after `reveal()`.
- Agents in the bottom panel: the panel moves left; its width can only be changed in 60 px steps (`decreaseViewWidth`), and only with a single editor group.

## Pitfall 5 — VS Code restores stale editor tabs

VS Code persists open editors per workspace and restores them on every reload **and**
after a full restart. Broken tabs from earlier experiments reappear and look like a
current bug. Close them by hand before judging whether a fix worked.

**Empty `zsh` tabs beside the agents** (fixed in 0.0.16): closing only the *window* while another one is open kills its terminals but keeps their
editor tabs, and the next open turns each into an empty login shell, one more per agent every time. ⌘Q revives terminals with their name and
command, Reload Window keeps the processes, so a test with a single window never shows it. `closeLeftoverShells()` runs once per window load, after
the agents started, and only if no configured terminal survived. It closes shells that existed at activation, are not older than the window and have
no child process. It checks repeatedly, because `.zshrc` has children for a moment. SSH windows are skipped (`ps` cannot see remote shells).

Do not "simplify" this with `isTransient: true` (Reload Window would kill running agents) or `persistentSessionReviveProcess: onExitAndWindowClose`
(VS Code would revive the *old* commands and `startTerminals()` would skip the changed preset, because the name already exists).

## Pitfall 6 — Storybook opens the system browser by itself

`storybook dev` opens a browser unless `--no-open` is passed. Fix it in the **terminal
command** (`npm run storybook -- --no-open`), not by editing the project's
`package.json` — those repos are shared with the team.

## Pitfall 7 — dev servers start at very different speeds

Vite is ready in ~2s, Storybook takes far longer. An iframe created at editor startup
loads into nothing and stays blank. The extension therefore probes the URL
(1s interval, up to 5 minutes), shows a waiting state, and only then loads the iframe.
Keep that behaviour when touching the extension.

## Pitfall 8 — duplicate VS Code icons in the Dock

**Symptom:** a new VS Code icon appears in the Dock on every launch.

`code <path>` execs the app bundle's binary directly and bypasses LaunchServices, which
registers the app again each time. Diagnose:

```bash
LSREG="/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/LaunchServices.framework/Versions/A/Support/lsregister"
"$LSREG" -dump | grep -c "Visual Studio Code.app"          # >1 with a single install = duplicates
"$LSREG" -dump | grep -oE "/[^ ]*Visual Studio Code\.app" | sort -u
```

Fix: resolve the `.app` bundle from the CLI path and launch through LaunchServices.
The launcher does this; keep it:

```zsh
EDITOR_BINARY="${${$(command -v "$EDITOR_CMD" 2>/dev/null):-$EDITOR_CMD}:A}"
EDITOR_APP="${EDITOR_BINARY%%.app/*}.app"
[[ -d "$EDITOR_APP" ]] || EDITOR_APP=""
...
open -a "$EDITOR_APP" "$WORKSPACE_PATH"
```

Stale Dock tiles do not disappear on their own; clearing the Dock's recents list removes
them (`defaults write com.apple.dock recent-apps -array && killall Dock`) — ask before
running it, it restarts the Dock.

## Pitfall 9 — normalizers must not swallow invalid data

`terminals.json` is schema v2 — per project `{ "terminals": [...], "urls": [...] }` —
while v1 (a bare terminal array) is still read. The normalizers that bridge both versions
must **pass unknown values through unchanged** so the following validation rejects them.
Defaulting a malformed value to `[]` silently turns corrupt config into "no terminals"
and was a real bug. Tests cover this; keep them meaningful.

## How auto-opened tabs actually work

1. The wizard asks for comma-separated URLs per project and stores them under
   `projects.<path>.urls` in `terminals.json`.
2. The launcher's embedded JXA collects the URLs of the selected projects, dedupes them,
   and writes them into the generated workspace as the setting
   `vibecodeWorkspace.autoOpenUrls`.
3. The launcher syncs the extension into the editor's extensions folder, then opens the
   workspace via `open -a`. The sync is a regular VSIX installation so the extension is
   registered even after a previous uninstall.
4. The extension activates `onStartupFinished`, reads that setting, and opens one polling
   webview tab per URL.

The bash side never opens URLs itself. If you find an `open <url>` or
`"$EDITOR_CMD" <url>` call in the launcher, it is a regression — see pitfalls 1 and 3.

## Verifying without the interactive dialogs

The wizard needs GUI dialogs, but the workspace generation can be driven headlessly:

```bash
cd workspaces
awk '/^osascript -l JavaScript - /{f=1;next} /^JXA$/{f=0} f' "VibeCode Workspace.command" > /tmp/jxa.js
d="$(mktemp -d)"
printf 'example-api\n' > "$d/sel.txt"
printf 'example-api\t%s/Documents/GitHub/example-api\n' "$HOME" > "$d/cfg.tsv"
: > "$d/defaults.tsv"
AUTO_START_VALUE=true CONTROL_TERMINAL_ENABLED_VALUE=false \
CONTROL_SCRIPT_VALUE="" CONTROL_CONFIG_DIR_VALUE="" \
osascript -l JavaScript /tmp/jxa.js "$d/sel.txt" "$d/cfg.tsv" "$d/defaults.tsv" \
  "$d/out.json" "$HOME/.config/vibecode-workspace/terminals.json"
python3 -c "import json;d=json.load(open('$d/out.json'));print(d['settings'].get('vibecodeWorkspace.autoOpenUrls'));print([t['label'] for t in d['tasks']['tasks']])"
```

## Remote SSH workspaces

- `ssh-setup.py` is the guided connection wizard (`--connect-remote` in setup).
  It imports existing aliases, can create a dedicated Ed25519 key and prefixes
  a validated Host block in `~/.ssh/config` with a backup. The trailing `Host *`
  resets context before the untouched original config. Preserve symlinked configs.
  Register discovery only after a fresh BatchMode SSH probe and scan succeed;
  disable ControlPath reuse for probes so stale authenticated sockets cannot hide
  broken key setup. Never capture passwords/passphrases in application dialogs.
  Test with `python3 -m unittest discover -s tests -p 'test_ssh_setup.py'`.
- Host discovery lives in `remote-hosts.py`: `remote-hosts.json` stores SSH hosts
  and scan roots; `remote-repositories.json` stores the last successful inventory.
  The POSIX scanner runs over SSH stdin, uses NUL-delimited paths and prunes
  dependency/cache directories. Keep shell quoting on the remote root argument.
  Normal launches use BatchMode and bounded timeouts; `--check` reads cache only.
  Offline/partial scans retain previous entries. Dynamic entries must never be
  written into `projects.tsv`, including when editing their terminal settings.
- Remote projects are entries in `projects.tsv` whose path is a
  `vscode-remote://ssh-remote+HOST/encoded/absolute/path` URI. `remote-project.js`
  handles setup dialogs and `--add-remote HOST /path [name]`. Never stat these
  paths on the Mac or discard them because the host is offline.
- Generate one workspace per SSH authority and a separate local workspace.
  Every workspace file is named after its selection, an SSH one also after the host
  (`Vibe-Session - A+B.code-workspace`, `Vibe-Session-SSH-HOST - A+B.code-workspace`; one `workspaceFile()` builds both):
  VS Code only focuses a window whose workspace file is already open, so one fixed name
  made a new selection replace the open window instead of opening a new one. The local
  file used to be the single `Vibe-Session.code-workspace`; an old copy may remain in
  `~/.vibe-workspaces/` and is harmless. The Tailscale heartbeat only checks the folder
  `.vibe-workspaces`, never the file name. Several local windows each start a control terminal,
  and only the first (it holds `control.lock`) has the switches, the others run `share_loop`.
  Remote files need both `folders[].uri` **and** top-level `remoteAuthority`;
  VS Code reads that authority from the local `.code-workspace` when opening it.
  Pass all generated workspace files together to `open -a` so window reuse
  cannot replace one selected workspace with the next.
- The bundled extension declares `extensionKind: ["ui"]` and is installed
  locally. VS Code's terminal API starts remote processes; preserve the
  `vscode-remote` cwd as a `vscode.Uri`, and use `/bin/bash` on SSH hosts instead
  of assuming that zsh exists. The control task `VibeCode · Wachhalten` is in **both** kinds of workspace, but not the same one: locally a
  `process` task of this Mac's `remote.py control`; in an SSH workspace a `shell` task that runs **on the host** and starts the host's own
  `remote.py remote-control` (see the remote-ssh skill). Its command is a fixed string, its env only `VIBECODE_WORKSPACE_PROJECTS`, and it needs an explicit `cwd`
  (the first project's host path) or `remoteUri(authority, undefined)` throws. Local Dev as a workspace terminal (`--local-dev`) is still never created for SSH groups.
- UI-side HTTP probes and iframes must use the full URI returned by
  `vscode.env.asExternalUri` for remote localhost URLs. This forwards the port
  and handles conflicts between hosts. Keep the iframe sandbox unchanged.
- Run `node --test tests/terminals.test.js tests/terminal-order.test.js tests/terminal-lifecycle.test.js tests/remote-tabs.test.js`.

## Example project ports

| Project | Dev server | Storybook |
|---------|-----------|-----------|
| example-api | 5173 | 6006 |
| example-web | 5174 | 6007 |
| example-docs | 5175 | 6008 |

These are illustrative values. Read the actual ports from the project's `frontend/vite.config.ts` and `frontend/package.json`
rather than assuming — each repo uses a different port.
