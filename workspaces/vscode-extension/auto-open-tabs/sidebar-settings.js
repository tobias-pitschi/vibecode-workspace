// Bereich „Einstellungen“ in der VibeCode-Seitenleiste. Die Schalter unter „Dieser Mac“ gehören der VibeCode-App: gelesen und geändert
// werden sie nur über deren Kommandozeile, damit es jede Einstellung einmal gibt. Auch ein SSH-Fenster zeigt den Mac, an dem du sitzt.
const vscode = require("vscode");
const fs = require("node:fs");
const path = require("node:path");
const { execFile } = require("node:child_process");

const VIEW = "vibecodeWorkspace.settings";
const PREVIEW_MODES = { full: "Vollbild", split: "50/50 neben den Agenten" };

// install.zsh schreibt den Ort der App in das Paket; die installierte Erweiterung liegt nicht mehr im Repository.
function appFile() {
    try {
        const file = fs.readFileSync(path.join(__dirname, "app-path"), "utf8").trim();
        if (fs.statSync(file).isFile()) return file;
    } catch {
        // unten gemeldet
    }
    throw new Error("Die VibeCode-App wurde nicht gefunden. Starte einmal einen Workspace über VibeCode.");
}

function run(file, args) {
    // Die Umgebung von VS Code gehört nicht in die App: sie würde Programme, die sie startet, als Teil von VS Code laufen lassen.
    const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^(ELECTRON_|VSCODE_)/.test(key)));
    return new Promise((resolve, reject) => execFile(file, args, { env, timeout: 60000 }, (error, stdout, stderr) => {
        if (!error) return resolve(stdout);
        reject(new Error(String(stderr).trim().split("\n").pop() || error.message));
    }));
}

const app = async (...args) => run("/bin/zsh", [appFile(), ...args]);

function macSettings(state) {
    const { wake, autoContinue, codexAutoResume: codex } = state;
    return [
        wake && { name: "keep-awake", label: "Mac wach halten", enabled: wake.enabled, error: wake.text },
        autoContinue && { name: "auto-continue", label: "Claude Code: nach dem Limit weitermachen", enabled: autoContinue.enabled, error: autoContinue.error,
            tooltip: "Wartet bei einem Nutzungslimit und macht nach dem Reset weiter. Das Fenster muss offen bleiben." },
        { name: "codex-auto-resume", label: "Codex: nach dem 5-Stunden-Limit weitermachen", enabled: codex.enabled,
            tooltip: "Gilt für danach gestartete Codex-Terminals." },
        codex.enabled && { name: "codex-auto-resume-weekly", label: "Codex: auch nach dem Wochenlimit", enabled: codex.weekly,
            tooltip: "Wartet bis zum Wochen-Reset, auch über Tage." },
        typeof state.shareAll === "boolean" && { name: "share-all", label: "Alle Workspaces für andere Macs freigeben", enabled: state.shareAll,
            tooltip: "Gilt für danach geöffnete Fenster. Sichtbar sind sie nur, solange sie offen sind." },
    ].filter(Boolean);
}

function registerSettings(context, { layouts, preview }) {
    const changed = new vscode.EventEmitter();
    let state;                                    // erst gelesen, wenn der Bereich zum ersten Mal zu sehen ist
    const refresh = () => {
        state = undefined;
        changed.fire();
    };
    const row = (label, options = {}) => Object.assign(new vscode.TreeItem(label), options);
    const link = (label, description, command) => row(label, { description, command: { command, title: label } });
    const warning = (label, text) => row(label, { description: text, tooltip: text, iconPath: new vscode.ThemeIcon("warning") });

    const mac = async () => {
        let rows;
        try {
            rows = macSettings(await (state ??= app("settings", "show").then(JSON.parse))).map((setting) => typeof setting.enabled !== "boolean"
                ? warning(setting.label, setting.error || "Nicht lesbar")
                : row(setting.label, { setting: setting.name, tooltip: setting.tooltip,
                    checkboxState: vscode.TreeItemCheckboxState[setting.enabled ? "Checked" : "Unchecked"] }));
        } catch (error) {
            rows = [warning("Nicht lesbar", error.message)];
        }
        return [...rows, link("Alle Einstellungen in der VibeCode-App…", "", "vibecodeWorkspace.openApp")];
    };
    const editor = () => {
        const settings = vscode.workspace.getConfiguration("vibecodeWorkspace");
        return [
            link("Terminal-Layout", layouts.find((item) => item.value === settings.get("terminalLayout", "panel"))?.label, "vibecodeWorkspace.chooseTerminalLayout"),
            link("Öffnungsort einzelner Terminals…", "", "vibecodeWorkspace.chooseTerminalLocations"),
            ...(preview ? [link("Browser-Vorschau", PREVIEW_MODES[settings.get("previewMode", "full")], "vibecodeWorkspace.togglePreviewMode")] : []),
        ];
    };
    const group = (label, children) => Object.assign(new vscode.TreeItem(label, vscode.TreeItemCollapsibleState.Expanded), { children });
    const groups = [group("Dieser Mac", mac), group("VS Code", editor)];

    const view = vscode.window.createTreeView(VIEW, { treeDataProvider: {
        onDidChangeTreeData: changed.event,
        getTreeItem: (item) => item,
        getChildren: (item) => item ? item.children?.() ?? [] : groups,
    } });
    let pending = Promise.resolve();
    const change = (items) => {
        pending = pending.then(() => vscode.window.withProgress({ location: { viewId: VIEW } }, async () => {
            try {
                for (const [item, checked] of items) {
                    await app("settings", item.setting, checked === vscode.TreeItemCheckboxState.Checked ? "on" : "off");
                }
            } catch (error) {
                vscode.window.showErrorMessage(`VibeCode: ${error.message}`);
            }
            refresh();                            // zeigt den wirklichen Stand, auch nach einem Fehler
        }));
        return pending;
    };
    // Die App ändert dieselben Schalter: neu lesen, sobald man wieder hinsieht.
    const look = () => { if (view.visible) refresh(); };
    context.subscriptions.push(view, changed,
        view.onDidChangeCheckboxState(({ items }) => change(items)),
        view.onDidChangeVisibility(look),
        vscode.window.onDidChangeWindowState(({ focused }) => { if (focused) look(); }),
        vscode.workspace.onDidChangeConfiguration((event) => { if (event.affectsConfiguration("vibecodeWorkspace")) changed.fire(); }),
        vscode.commands.registerCommand("vibecodeWorkspace.refreshSettings", refresh),
        vscode.commands.registerCommand("vibecodeWorkspace.openApp", async () => {
            try {
                await run("/usr/bin/open", [appFile()]);
            } catch (error) {
                vscode.window.showErrorMessage(`VibeCode: ${error.message}`);
            }
        }));
}

module.exports = { registerSettings };
