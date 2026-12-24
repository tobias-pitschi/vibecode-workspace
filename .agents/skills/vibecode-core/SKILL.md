---
name: vibecode-core
description: Architecture, invariants, JXA pitfalls and verification of the VibeCode base app in core/ — the main window, saved workspaces, Desktop shortcuts (Finder aliases) and the module.json registry. Use when changing core/, a module.json, VibeCode Workspace.command, the launcher's --project / --list-projects flags, or when shortcuts, aliases or the main window misbehave.
---

# VibeCode base app (`core/`)

`VibeCode Workspace.command` in the repo root (a short forwarder) → `core/vibecode.py`. It is **not** the launcher of
the same name in `workspaces/`; that one is reached through the window (`launch`).
No arguments opens the window, otherwise it is a command line. Stdlib Python only (3.9 is
enough: no `match`, no `X | Y` types).

| Thing | Path |
|-------|------|
| Logic + CLI | `core/vibecode.py` |
| Overview window (JXA/AppKit) | `core/window.js` |
| macOS Terminal lifetime | `core/terminal_session.py` |
| Module registry | `*/module.json` (`entries`: `id`, `title`, `run`, `menu`, optional `order` and `status`; `{module}` = module dir) |
| Saved workspaces (user data) | `~/.config/vibecode-workspace/workspaces.json` |
| Generated starters / repo path | `~/.config/vibecode-workspace/shortcuts/`, `.../home` |
| Tests | `tests/test_core.py`, `tests/core-window.test.js`, `tests/launcher-projects.test.js`, `tests/presets.test.js`, `tests/test_local_folders.py` |

## How a Desktop shortcut works

1. The workspace stores project **names** (not paths — paths change, see the `~/Documents/GitHub`
   → `~/Projects` move) and `shortcut: true`.
2. Saving writes a starter `shortcuts/<slug>-<hash>.command` and a **Finder alias** to it on the
   Desktop, named like the workspace plus the Mac's name (`Demo (Mac A)`, see below).
3. Double-click → alias resolves to the starter → starter reads `~/.config/.../home` (the repo
   path, refreshed on every app start, so a moved repo only needs one app start) → `vibecode.py
   run NAME` → `workspaces/VibeCode Workspace.command --project A --project B`.

`--list-projects` exists so the window shows exactly the list the launcher shows, including
auto-discovered sibling repos. Do not re-implement discovery in Python.

## One Desktop on several Macs (per-Mac aliases)

The Desktop can be shared (iCloud "Desktop & Documents"), the starters in `~/.config` cannot. An alias resolves **by path** on
another Mac (verified with two disk images of the same name and different volume UUID: a file at the same path is found, none
means `alias-broken`), so on a Mac with a different account name or folder path the other Mac's alias is dead. The old code
treated a dead alias of that name as its own, unlinked and recreated it, and the two Macs overwrote each other's alias for good.

- **Every Desktop file name goes through `desktop_name(base)`** = `base (label)`; `desktop_alias()` is the single place that applies
  it, so `add_shortcut`, `remove_shortcut`, `install_quick_shortcut`, `remove_quick_shortcut` and `save_workspace` (rename, case-only
  rename) stay unchanged. The stores (`workspaces.json`, `search-folders.json`) and the starters keep the **base** names; the
  suffix exists only on the Desktop. Anything shown to the user (`folder['shortcut']`, `set_workspace_quick`, the quick-open
  messages) shows `desktop_name(...)`.
- `mac_label()` order: env `VIBECODE_MAC_LABEL` (empty = none), file `config/mac-label` (empty = none), the computer name
  (`scutil --get ComputerName`, then `LocalHostName`, then the host name). Sanitized (`/ \ :` and control characters become spaces,
  no leading dot) and capped at `MAC_LABEL_MAX` (30). Tests set it to `''` in `setUp` so they keep reading base names.
- **Never touch another Mac's alias.** There is deliberately no glob over `base (*)`: an alias with a different suffix is the other
  Mac's, even if it happens to resolve to our own starter (it does when both Macs use the same paths).
- **Migration** (`retire_unlabelled`): the plain `base` alias of an older version is removed only if it resolves to our starter or
  is dead (the existing "ours" rule), after the labelled one exists; anything else under that name stays. It runs in add and remove.
- Regression tests: `test_two_macs_on_one_desktop_*` (one Desktop, two config folders and labels, the other Mac's alias is dead and
  survives sync, quick off, rename, delete and folder removal) and `test_an_unlabelled_alias_of_an_older_version_*`.
- Not verified: a real second Mac and the real iCloud Desktop. After updating, run **Shortcuts erneuern** on each Mac; a Mac that
  still has the old version keeps recreating the plain name.

## Terminal lifetime

`core/terminal_session.py` runs a command with its real exit code. Owned Apple Terminal windows close on success,
including cancelled dialogs (exit 0); failures keep a process and the diagnosis alive until Enter, independently
of Terminal's profile preferences. The delayed closer matches the exact TTY and waits for its process list to
be empty. Terminal only implements scripted close for windows: it closes the window only if it has one tab.
Shared windows with multiple tabs, a manual caller's shell and other commands remain open. VS Code terminals and non-interactive pipes are not managed.

`vibecode.py` wraps its CLI before dispatch, so existing generated workspace/folder starters work without
regeneration and `execv` routes still retain their status. `open_in_terminal()` starts the wrapper with `exec`;
the remote script wraps itself (also its automatic control terminal), and direct shell scripts bootstrap it
before their work begins. `VIBECODE_TERMINAL_SESSION_TTY` prevents nested wrappers on the same TTY; a new tab
gets its own wrapper. Don't add per-script delayed closers or discard the exit status of the wrapped command.

Test with `python3 -m unittest tests.test_terminal_session`: real child processes, a pseudo-terminal failure
that waits for Enter, direct script bootstraps, and the actual AppleScript against isolated window/tab records.
These tests never inspect or close the user's real Terminal windows.

## The overview window

One real `NSWindow` (not an `NSAlert`) with sections **Workspaces**, **Repository-Suche**, **Presets pro Repository**, **Remote** (SSH rows first, then Tailscale: one section header, `tailscaleRows()` has none of its own),
**App-Einstellungen** (module-specific controls only appear if their module is present). Every row shows
its status (a coloured dot: green ok, orange warn, grey off) and has its own buttons, so nothing is hidden behind a menu.
The dialogs for editing a workspace, entering a pasted line and confirming a key are still `NSAlert`s.

- **No duplicate module entry points.** `launch` is offered as **Einmaliger Workspace…** (a one-off selection, nothing saved) in the Workspaces footer next to **Workspace anlegen…** (a saved, named selection);
  `setup` stays available through the CLI, while folders/presets/SSH have their own sections. Only extras such as
  Local Dev use `menu: true`. The bottom section has a direct control for **Wachhalten**. (A Desktop alias for the app itself was a setting here once and
  was removed on purpose: whoever wants one makes a Finder alias of the root `VibeCode Workspace.command` by hand, never a copy.)
- **Wake switch.** `settings keep-awake on|off` calls the remote module's existing on/off commands without closing the
  overview. `remote wake-state` returns the requested `enabled` mode separately from controller health, so a failed
  controller start still offers **Ausschalten**. Config/status errors remain visible. Wake is plain `caffeinate` and never starts or
  stops an app (the Codex app has its own key `[m]` in the control terminal). A controller that predates a change keeps running its old code
  until `CONTROLLER_VERSION` is bumped: `install()` only restarts it when `health.json` reports another version.

- **Claude Code auto-continue switch.** `settings auto-continue on|off` edits only the key `autoContinueAtUsageLimit` in Claude Code's
  user settings (`$CLAUDE_CONFIG_DIR` or `~/.claude`, symlink resolved). Verified against the official settings reference: user-scope
  key, **default `true`**. So **off writes `false`, on removes the key** (never write `true`; `/config key=value` cannot either). Every
  other key is kept; unparsable JSON raises and the file stays untouched. `state()['settings']['autoContinue']` is `None` without a
  Claude folder (no row). Tests point `CLAUDE_CONFIG_DIR` at a temp folder; never read or write the real one.

- **Model and rendering are separate.** `dashboardModel(state)` returns plain rows (`title`, `section`, `item`, `note`,
  `footer`) and is tested as data; `buildDashboard(rows)` makes the views. `perform()` / `flow()` turn the chosen action
  into backend calls and are tested with a scripted UI.
- **Buttons need a target.** `ObjC.registerSubclass` defines `VibeWorkspaceHandler` (`act:` and `windowWillClose:`); the
  result lands in `dashboardAction` and the handler calls `stopModalWithCode`. `presentDashboard()` is the single place
  that shows the window (tests replace it, like `present()` for alerts). Verified with a timer clicking inside the real modal loop.
- **Status comes from the modules.** An entry's optional `status` is a command that prints one JSON line
  `{"text", "level": ok|warn|off}`; `entry_status()` runs them in parallel, a broken one becomes a visible warning, never a
  broken window. `order` (smaller = higher) sorts the rows. Producers: launcher `--summary`, `remote.py summary`,
  `local-dev/summary.py`.
- **The overview must never contact SSH hosts.** The launcher scans hosts live unless the flag is in its `--cached` list
  (`--check`, `--list-projects`, `--summary`). Adding another read-only flag without adding it there makes every window
  open wait on every unreachable host (5 s each). `tests/launcher-projects.test.js` pins this.
- **The window grows with the screen** (`maxContent()`, 420 to 780) so the buttons at the end of a section are not behind a
  scroll. Notes and titles truncate visibly (with `…` and a tooltip); paths truncate in the **middle** so the folder name stays.
- **To look at the layout without showing a window:** render `window.contentView.superview` (the frame view) with
  `bitmapImageRepForCachingDisplayInRect` + `cacheDisplayInRectToBitmapImageRep` into a PNG and read it. Rendering the
  *content view* alone comes out blank.

## Search folders and presets (workspaces module, driven from the window)

**Search folders.** `workspaces/local-folders.py` is the local counterpart of `remote-hosts.py`: `add|remove|list|discover`
over `~/.config/vibecode-workspace/search-folders.json` (same rules: corrupt file raises and is never overwritten, atomic
writes). The launcher calls `discover` on every start. Rules live in one place (`find_repos`: depth 4, prune list, hidden
and symlinked folders skipped, a found repo is not searched further, `MAX_DIRS` cutoff reported as `truncated`). The core
never re-implements the scan: `folder_state()` asks the module, `folder_action()` wraps add/remove/add-remote/remove-remote.
Adding a remote folder runs `discover` **without** `--interactive` and keeps the host even if the search fails.

**Quick open (a Desktop shortcut per local search folder).** The checkbox next to Entfernen creates a Finder alias named
`<folder> öffnen (<Mac>)` (`folder_shortcut_name` + `desktop_name`), same mechanics as workspace shortcuts: alias -> starter in `shortcuts/` -> `vibecode.py
open-folder PATH`. The shared `STARTER` template takes a `{command}`. The folder starter is keyed by the **folder path**
(`folder_starter_path`), not the name, so two folders both called "Github" never share a starter; the second one is refused as
"foreign" instead of stealing the alias. Store: `"quickOpen": true` in `search-folders.json` (written only when on, a non-boolean raises and
the file is never rewritten; `local-folders.py quick CONFIG PATH on|off`; `add`/`remove` go through `entries()`/`write_entries()` so
they keep other folders' flags). **Shortcut first, store second**: if the alias fails (foreign file) the flag stays off; if the store step
fails the new shortcut is taken back. Removing a search folder removes its shortcut first, and `sync_shortcuts()` recreates
workspace, folder and host shortcuts (it reads both lists before changing anything, so a corrupt `search-folders.json` or `remote-hosts.json`
stops it early; `quick_open_entries(module, key)`).
`open_folder()` finds the folder's launcher projects (`projects_in`: real-path prefix, never remote), shows the launcher's own
`project-selection.js` dialog through `pick_projects()` (nothing preselected; the single hook tests replace) and then `execv`s the
launcher with `--project`, like a workspace shortcut; no workspace is saved. APFS lists `ö` decomposed, so tests compare names NFC.
The window row carries `shortcut` (the name) and shows it in the detail; it never opens a dialog itself.

**Quick open of a remote search folder (a host).** Same checkbox, same mechanics, one code path: `folder_action('quick-open', host=H, …)` picks
`remote_shortcut_name` / `add_remote_shortcut` / `remove_remote_shortcut` and the `hosts` module instead of the local ones (the CLI needs
`--host=H`, never a positional word: a positional is the path). The alias is named after the **host** (`short_host`: `studio` for
`user@studio.example-tailnet.ts.net`), not its folder, and the starter is keyed by the host: `add-remote` replaces a host's folder, so a
folder-based name would leave a dead alias behind when the folder changes. Store: `"quickOpen": true` on the host's entry in
`remote-hosts.json` (only written when on, non-bool raises, `add_host` keeps it, `remote-hosts.py quick CONFIG HOST on|off`).
`remove-remote` removes the shortcut first. `open_remote(host)` and `open_folder(path)` share `open_projects(select, empty)` (live host
refresh, `pick_projects`, `execv`); the remote one offers the launcher projects whose URI starts with `vscode-remote://ssh-remote+HOST/` (the
trailing slash keeps `studio2` out of `studio`) and only that host's open windows. `add-remote` accepts a folder relative to home
(`location()` in `remote-hosts.py` prefixes `~/`; `..`, `.` and `~other` stay invalid) and the message shows the saved form.

**Remote tab rows.** `sshItems()` gives one row per device: a host entry whose text equals the saved target (`user@host`, port 22) is the same
device and shows once (kind `mac`, detail "Mac · direkter Zugang · Repository-Suche"). The **Entfernen** button's action (`removeConnection`)
carries what to forget (`host`, `mac`), never inside the `connect` item (tests compare that payload exactly). Order: the host's search first
(`remove-remote`; its failure leaves the target), then `_ssh forget` (`workspace remote ssh forget`: deletes only `ssh.json`).

**Quick open for workspaces** is a *second* alias `<workspace> öffnen` next to the normal direct one, same helpers
(`install_quick_shortcut` / `remove_quick_shortcut`, `quick_shortcut_name`, `quick_starter_path`), starter command `open-workspace NAME`
(`open_workspace()`: the workspace's projects the launcher still knows, in stored order, through `pick_projects()`, then `execv`).
Store: optional `"quickOpen": true` in `workspaces.json` (non-boolean raises). `save_workspace(..., quick=None)` **keeps** the flag when
`quick` is not given (the window's edit dialog does not know it: rebuilding the entry from name/projects/shortcut would silently drop
it) and moves/removes the alias on rename; quick is handled before the normal shortcut so a foreign file stops the save before
anything changed. `set_workspace_quick()` is the checkbox (`workspace-quick --name N on|off`; the window passes `--name=` so `-x` is no option).
A workspace and a search folder with the same name both want `<name> öffnen`: the second is refused as foreign, never overwritten.

**Sharing windows with the user's other Macs (`shared`, `shareAll`).** Optional `"shared": true` per workspace and top-level
`"shareAll": true` in `workspaces.json` (non-bool raises like `quickOpen`; `share_all()` alone treats a broken file as "no"). They only decide
whether a window **starts** shared: `launcher_argv()` adds `--share` (and `--workspace NAME`, display only) when either is set, so `run`,
`start`, `open_workspace` and, with `shareAll`, `open_folder` and the one-off `launch` entry (`--share` only, no name) all carry it. The state
itself is the control terminal's file (see the remote-ssh skill), **not** the store: a closed window is gone everywhere, whatever the flags say.
`save_workspace()` keeps `shared` like `quickOpen`. `workspace-share --name N on|off` and `settings share-all on|off` are the CLI. The window
shows the checkbox and the global row only when `state.ssh.share` (the remote module, i.e. the control terminal, exists).
`open_folder()` with `remote-hosts.json` configured first runs `refresh_hosts()` (`tailscale_autostart(None)` + live `hosts discover`, best effort,
up to 60 s worst case, never stops anything), then asks the launcher for `--list-paths` and maps `hosts sessions` rows to the **launcher's own project
names by URI** (`shared_windows`), so a repository found by the search and in a window is one project. `pick_projects(names, windows)` passes
them as the dialog's third file only when there are some. Without hosts the module is never called (tests rely on that).

**Local Dev per workspace.** Optional `"localDev": {provider, model, framework}` in `workspaces.json` (all three non-empty strings, no
control characters; anything else raises, `clean_local_dev`). `save_workspace(..., local_dev=None)` **keeps** it (the CLI `save` without
`--local-dev-*` and every other switch must not drop it), `False` removes it, a dict sets it. `launcher_argv()` appends
`--local-dev P M F`, so **every** start path carries it: window Starten, Desktop shortcut (`run`) and quick open. The window's dialog gets
its choices lazily from `local_dev_options()` (`vibecode.py local-options`, only when the dialog opens, never in `state()`), which only
reads `local-dev/launcher.zsh --options`: one tab-separated row per startable combination, so detection of installed/reachable
providers, models and compatible CLIs exists once, in the module. One popup lists the combinations (no dependent lists, no invalid
pairs); an unavailable saved value is kept as its own item and a missing/failed module hides the popup, in which case `localDev` is
left out of the save so it stays as it was (`undefined` = untouched, `null` = remove).

**Local Dev setting (the global preselection).** The Local Dev row in App-Einstellungen has **Einstellen…** (`localSetup`): a popup of
`local-settings` = `launcher.zsh --options-all` (every *configured, compatible* provider x model x CLI, **including not installed**,
each row carries `providerReady`/`frameworkReady`; the workspace dialog uses `--options`, startable only, same nine fields) plus
`--current`. Saving calls `local-default` -> `launcher.zsh --set-default P M F`, which validates (configured, compatible, no control
characters) and writes `provider`, `model`, `framework`, `providers.<p>.default_model` exactly like `--setup`; the model goes
through argv positionally, so a leading `-` is fine. Nothing is re-detected in Python or JS; the module's `fail` text (`× …`) is
shown without the `×`. The status line comes from `summary.py` and names a model only while a session runs, never the
preselection: `--start` asks for everything, so showing it looked like something was running.

**LLM runtimes (Local Dev tab, section LLM-Runtime).** `local-dev/hosts.py` (hidden entry `local-hosts`, CLI
`vibecode host-software install|remove|add ID | pull ID NAME | remove-model STORE NAME`)
reads the catalog `hosts.json`. The window passes only an ID; URL and cask come from the catalog. `list` reads files only. `install` never
pipes `curl` into `sh`: it loads to a temp file, runs it, checks the program is there, then `add` copies the profile with the same ID from
`local-ai.example.json` into the personal `local-ai.json` if it is missing (existing users never get new template providers otherwise)
and leaves the selection alone. `remove` recomputes from disk what is there (`removal()`: Homebrew formula, cask, app, folders; one Mac can have
several at once), stops programs running from inside it (`proc_pidpath`, because `ps` shows a name the program chose), uninstalls each the
way it was installed (Homebrew, else the Trash) and only reports success if `executable()` finds nothing. Models, profile and selection stay.
Never run it by hand for a test without `LOCAL_DEV_SYSTEM_ROOT`: an isolated HOME does not hide `/Applications` or Homebrew. Magnitude facts: `models pull` returns at once, so `pull` polls `models list` until `Installed`; all
`models` commands need the service, so `pull` runs one if none answers; downloaded models are read from `~/.magnitude/models/hub`.
Two things that looked done and were not: a requested download resumes at the next `serve` unless `models cancel` reached the running
service (so `serve` gets its own session, and `terminal_session.py` waits after Ctrl-C instead of killing the command); a model can be absent from `models list` right after `pull`.

Models: `STORES` maps a store (`magnitude`, `ollama`, `lmstudio`, `huggingface`) to a function that returns `{name: [paths]}`; listing and
`remove-model` both use it, so only a listed name can be removed. There are no suggestions and no library API: `homepage` in `list` is the
catalog's `library` page once the runtime is installed, and `model_name()` turns a pasted link into the name (`check` runs it, so a bad name
fails in the window, not in a Terminal). A model in the shared Hugging Face folder does not run in every runtime that uses the folder, so
`used_by()` names a profile of the user's own first. The window shows `list` → `models`; removal runs without a Terminal and refuses the model of the running
session or one loaded in LM Studio. Hugging Face: `huggingface_hub` keeps big files in a shared `hub/blobs` store with `.refs` lists, and
`models--*/blobs/*` are only links into it. Removing the folder, or `delete_revisions` of a version that does not know the store, reports
success and leaks the gigabytes, so `HUB_REMOVE` runs with a runtime's Python and exits 3 if the library is too old. `scan_cache_dir` silently
skips a model whose `refs` name a version that never arrived; `HUB_REMOVE` clears those refs and fails if it still finds nothing. LM Studio has no
command to remove a model, and `lms get NAME` finds only its own catalog; Hugging Face needs the link. Tests that remove anything must set
`HF_HOME` and `OLLAMA_MODELS` as well as `HOME`; `ollama rm` reaches the real service on port 11434 even then, so use a fake `ollama`.

LM Studio facts: `lms server start` returns at once, so `hosts.py serve lmstudio PORT` stays in the foreground as the process the launcher stops.
Every `lms` command except `daemon status` opens LM Studio if it is closed; ask that first in any cleanup. `lms load` takes only the
`modelKey`, the API any `--identifier`; the launcher loads under the listed name with a TTL, and only models with a TTL are ever unloaded.
vLLM: with a parser of the wrong model family the reply comes back empty without an error, so `vllm_parser_args` reads the chat template.
MLX-LM and vLLM run a Python outside their own folder, so `stop_processes` looks at the script path for Python programs.

**Ollama models and combinations (Local Dev tab).** `local-dev/models.py` (stdlib, Python 3.9, imported by `hosts.py`) lists installed
models from the manifests on disk (name, size = sum of layer sizes), never calls `ollama` and never touches the network, so `state()` can
call `hosts.py list` on every redraw (`launcher.zsh --options*` starts many `jq` processes and must not run per redraw). Ollama deletes with
`ollama rm`, because models share layers; `service()` runs `ollama serve` for that long if none answers (with `OLLAMA_NOPRUNE`, else the
start deletes interrupted downloads). Names: `MODEL_NAME`, no leading `-`, no `..`, argv only. Combinations are
`{provider, model, framework}` in `~/.config/vibecode-workspace/local-combos.json` (`combos_load/combo_action`, same reject-never-replace
rule as `workspaces.json`, parts limited to `COMBO_PART` because they travel space-separated in a preset prompt). The preset editor offers
them as extra items of the "Terminal" popup and stores the **triple itself** in the terminal (`type: "Local Dev"`, `prompt: "P M F"`),
never a reference, so deleting a combination cannot break a preset; a triple that is not saved stays as "(nicht gespeichert)". The stored
`command` holds only the placeholders `@LOCAL_DEV_SCRIPT@` and `@REPOSITORY@` (no path of this Mac in `terminals.json`); the launcher
fills them at start, shows an explanatory terminal on SSH hosts or without the module, and skips the workspace-level Local Dev terminal
when a preset starts the same triple for that repo. The type list exists in `presets.js`, `terminal-setup.js` (validation) and `window.js`
(`PRESET_TYPES`); a missed copy makes `readStore` reject the whole file.

**Presets.** `workspaces/presets.js` reads and writes `terminals.json` (the wizard's file, v1 read / v2 written). It loads
`terminalCommand`, `defaultTerminals`, `validateTerminals`, `validateUrls`, `normalizeEntry` **from `terminal-setup.js`'s own
source** (`new Function`), so the command building and its shell quoting exist once. The window sends only type, name, prompt
and cwd; the `command` is derived. Presets are keyed by the project **path as the launcher resolves it** (`--list-paths`),
which is why a moved repo orphans its preset; `presets_state()` surfaces those with a unique same-name suggestion and
`move` copies first, deletes second. `presets.js` is stricter than the wizard on purpose (http/https tabs, unique names,
at most 12 terminals) and creates the config directory on a fresh Mac.

**General default.** `terminals.json` may carry a top-level `"default": {terminals, urls}` next to `projects`. It applies to every
selected repo **without its own `projects` entry** (an own entry, even with zero terminals, always wins) and replaces the built-in
`AUTO_TERMINALS`; unset, the built-ins apply as before. Commands are stored local (zsh): the launcher swaps `exec zsh -l` for
`exec bash -l` on SSH repos and falls back to the repo root when a local `cwd` subfolder does not exist (remote cannot be checked).
Three writers must keep it: `presets.js` (`general | save-general | reset-general`, invalid or `null` is rejected, never replaced),
the wizard (`terminal-setup.js` rewrites the whole file, so it has to carry `default` over and starts unconfigured repos from it) and
the launcher JXA (`generalDefault`). `"default": null` must throw, not read as "unset" (pitfall 9 of the launcher skill).
In the window it is the first row of the section (`GENERAL_REPO`, actions `editGeneralPreset` / `resetGeneralPreset`; the scope hint
is its own note row because a long detail text is cut next to the buttons).

Pitfall that bit once: in `state()` a second variable called `projects` silently replaced the names list with tuples. Names are
now derived from `list_project_paths()`, one launcher call instead of two.

## SSH in the window

`ssh_state()` merges `hosts list` (workspaces module: `remote-hosts.json` plus the repository cache, **no** SSH
connection) and `remote ssh show` (the saved Mac target). `available` is true if any of the hosts, remote or setup
modules is present, so a removed module only hides what it provided.

- The window may trigger **only** `SSH_ACTIONS` (`share`, `share-wake`, `share-recheck`, `join`, `allow-check`, `allow`) through
  `vibecode.py _ssh ACTION --line=…`. It always answers `{code, out, err}` and never raises on exit codes:
  **`join` exit 2 means "not authorized yet" and is not an error.** Do not add a generic "run any command" path.
- **New connection is one dialog** (`askConnection`: paste field + *Verbinden* / *Geführte Einrichtung…*), not a chooser followed by a
  paste dialog. `join` can block for up to 30 s with **no window on screen** (the overview is ordered out while an action runs), so
  `notify()` shows a banner first; without it a slow or unreachable Mac looks like "nothing happened". A join line (and an allow line) on
  the clipboard is prefilled only if `joinLineFrom` / `allowLineFrom` accept it as exactly one well-formed line; allowing a key still
  needs the fingerprint confirmation. *Zeile kopieren* (`copy` via `copyToBoard`, tests use `pasteboardWithUniqueName`, never the real
  clipboard) re-copies the line; after the not-yet-authorized join result it copies the allow line.
- **The share mask shows state, not terminal text.** `share*` call `remote ssh share --json` (`--wake`, `--no-open`), which prints
  `{remoteLogin, awake, line, fingerprint, copied, settingsOpened}` from `ssh_facts()`; the plain `ssh share` text for the terminal is
  unchanged and uses the same facts. `buildShare` shows only what is missing while Remote Login is off (**Erneut prüfen** =
  `share-recheck` = `--no-open`, so System Settings is not opened again on every check) and, when it is on, the status, the join line
  in its own selectable field and the two steps. No terminal commands (`sudo systemsetup`, `--wake`) in the mask. A reply that is not
  JSON is reported, never rendered.
- **Invitations** ("Gerät aus Tailscale freigeben…" in the share mask, "Einladungen abholen" in the Tailscale footer): `SSH_ACTIONS` gained `invite`,
  `inbox`, `accept`, `grant-check`, `grant`; `ssh_action` passes a device (invite) or exactly one 32-hex code (the others) and nothing else.
  `shareFlow(ui, backend, tailscale)` hands `canInvite` to `ui.share` as a **separate argument** (tests compare the backend's share object strictly,
  so it must not be mutated); `inviteFlow`/`inboxFlow` live next to `allowFlow`. The inbox is read **only on the click**, never in `state()`.
- **Agent scan** (`core/agent_scan.py`, used only by the control terminal's "Sessions in diesem Fenster", `window_agents()` in `remote/remote.py`): one
  stdlib file, Python 3.9, that reads the END of Claude Code (`~/.claude/projects/*/*.jsonl`) and Codex (`~/.codex/sessions/**/rollout-*.jsonl`) session
  files and prints JSON `{agent, cwd, branch, state, age}` — **never message text** (a test plants secret-like text and asserts it is absent). States are
  estimates: Claude from the last non-sidechain `user`/`assistant` record (`end_turn` = ready, unanswered `tool_use` > 20 s = tool_wait, recent unfinished =
  working, silent > 90 s = stalled), Codex from the last turn event (`task_complete`/`turn_aborted` = ready). Roots are configurable
  (`VIBECODE_CLAUDE_PROJECTS`, `VIBECODE_CODEX_SESSIONS`, `$CODEX_HOME`, `$CLAUDE_CONFIG_DIR`). Not verified: the heuristics against every agent version. The
  window's own agent overview (`vibecode agents`, `remote ssh agents`) was removed on request; its section is now "Autocontinue" with only the limit switches.
- **Tailscale section.** `state()['tailscale']` is `tailscale_info()` (`remote tailscale show`, run in the same thread pool as the module
  statuses; `{'available': False}` without the remote module, `{'available': True, 'error'}` when unreadable, never an exception). The
  window triggers `TAILSCALE_ACTIONS` (`up down login logout auto-on auto-off setup`) and `dashboard` through `vibecode.py tailscale ACTION`. `setup`
  just opens a Terminal with the module's fixed script. `tailscale_autostart(names)` runs before **every** workspace launch (`run_workspace`,
  `start_workspace`, `open_workspace`, `open_folder`, the one-off `launch` entry both as `open launch` and directly) and never opens or
  fails anything itself; it waits up to 10 s only for `[SSH: …]` projects or an unknown selection. Opening the overview does **not**
  trigger it. Tests replace the hook in `setUp` (`self.autostart`) and set `VIBECODE_TAILSCALE=''`; `REAL_AUTOSTART` tests the real one.
  The Remote tab uses `tailscaleRows()` with `TAILSCALE_STATES`. While visible, `watchTailscale()` runs
  `vibecode.py tailscale show` asynchronously every four seconds, including after setup, browser login and read errors.
  Keep the timer and pipe notifications in `NSModalPanelRunLoopMode`. Refresh only the changed Remote rows and keep
  `state.tailscale` current for device selection. Avoid running the full `_state` on the timer.
- **Tailscale in the share mask.** `share --json` also carries `via`, `localLine` and `tailscale` (see the remote-ssh skill). `buildShare`
  adds one status line about how far the line reaches and shows nothing for an older module that does not send them. The
  *Remote-Ordner hinzufügen…* dialog is prefilled with the saved Mac's `user@host` (port 22 only), so the host is spelled the same everywhere.
- Pasted lines are parsed in Python (`line_tokens`: `shlex`, then every `--option` is dropped) and validated again
  by `remote.py`. `allow` goes through `allow --check` (name + fingerprint as JSON, writes nothing) and an explicit
  confirmation in the window before `allow --yes`.
- `ssh-open --kind host|mac|guided` opens Terminal; a host name must be in the configured hosts list, because the name
  comes from the window and must never reach `ssh` unchecked. The guided setup is `Setup … --connect-remote`.
- `join` saves the target *before* probing, so the Mac appears in the list even while it is not yet authorized.
- Tests run the real modules with a fake `HOME` / `VIBECODE_REMOTE_DIR` (`fake_home()`); **never run the real `share`
  in a test**: it opens System Settings and writes the clipboard.

## Invariants (each has a test — keep them meaningful)

- **Never touch a foreign Desktop file.** Create refuses, delete leaves it alone. Only an alias
  that resolves to *our* starter, or a dead alias of that exact name, is ours.
- **Alias/shortcut first, store second.** If creating the alias fails, `workspaces.json` stays unchanged.
- **Corrupt `workspaces.json` / `module.json` raise**, they are never replaced by "empty" (same rule as
  pitfall 9 of the launcher skill).
- **Names are validated** (no `/ \ :`, no control chars, no leading dot, ≤ 60) and compared case-insensitively.
- **Names reach the shell only quoted** (`shlex.quote` in the starter, `shellQuote` + `--name=` in the
  window, so a name like `-x` is not read as an option) and reach AppleScript only as `argv`.
- **`--project` does not touch `last-selection.txt`**: "last used" belongs to the selection dialog.
- **Handled launcher errors set `HANDLED_ERROR=true`** before `exit 1`. The EXIT trap otherwise shows a
  second, generic alert ("konnte nicht gestartet werden") on top of the specific one.
- Tests must never touch `~/.config` or the real Desktop: they set `VIBECODE_CONFIG_DIR` and
  `VIBECODE_DESKTOP_DIR`. Keep it that way.

## JXA pitfalls found while building this (each cost a failed run)

- **Pasting into any text field of the window did nothing.** The process runs with the Accessory activation policy and has no main menu,
  so macOS never routes Cmd+V / Cmd+C / Cmd+X / Cmd+A to a focused field (`NSAlert` accessory fields and `displayDialog` alike). `run()`
  calls `installEditMenu()` first: an invisible Bearbeiten menu (`cut:` `copy:` `paste:` `selectAll:`, target nil, so the responder
  chain gets it) behind an empty application menu item. Verified: `mainMenu.performKeyEquivalent` returns `false` for Cmd+V without it
  and `true` with it; a real paste into a focused field needs a key window and cannot be tested headless.

- **`window.center` and other no-argument methods are called by property access** (no parentheses), like `alert.runModal`.
- **Nil for object parameters is `$()`, not `null`.** `null` arrives as `NSNull` and crashes with
  `-[NSNull _cfurl]: unrecognized selector`. (`null` is fine for the `error:` out-parameters.)
- **NSInteger values and AppKit constants are JavaScript strings** (`$.NSAlertFirstButtonReturn` is
  `"1000"`, `+ 1` gives `"10001"`, `alert.buttons.count` is a string). `===` between a number and a
  constant is false. Always compare with `Number(...)` (`isButton()` in `window.js`).
- `osascript -l JavaScript -e '<script>' a b c` passes `a b c` to `run(argv)`.
- Finder aliases are made with `NSURL` bookmark data (`NSURLBookmarkCreationSuitableForBookmarkFile`
  + `writeBookmarkData…`): no Finder automation prompt, they follow a moved target, and
  `URLByResolvingAliasFileAtURL…` plus `NSURLIsAliasFileKey` tell alias / other / dead apart.
- In **zsh, `path` is tied to `PATH`**: `read -r name path` silently breaks every later command
  (`command not found: basename`). Never use it as a variable name.

## Testing

```bash
node --test tests/*.test.js
python3 -m unittest tests.test_remote tests.test_core tests.test_terminal_session
```

`tests/test_local_dev.py`, `tests/test_local_models.py` and `tests/test_local_hosts.py` cover `local-dev/`.
Widget tests build the real `NSAlert` views and replace only `present()`, the one place that shows a
window — keep it that single hook.

## Verified vs. not verified

Verified: the overview rendered offscreen in dark mode (real state and a state with workspaces, hosts and a warning),
real button clicks and the red close box through the real modal loop, alias create/inspect/resolve/replace/remove
against real aliases in a temp dir; the whole
launcher with `--project` / `--list-projects` / missing projects; window flow and real widgets with
scripted answers; the real `doShellScript` round trip with umlauts, quotes and `&`; the app with
`remote/` and `local-dev/` removed.

**Not verified** (needs a person at the screen): light mode, a real mouse click, clicking through every SSH dialog,
opening the Sharing settings pane, a real SSH session started from the window's Terminal, the
first-time macOS prompt for Desktop access, and that a Desktop double-click starts the launcher.
Automatic closing of real Terminal tabs has not been tested through computer use: access to Terminal is blocked
by that tool. The closer compiles against Terminal's dictionary and runs against isolated tab/window records.
