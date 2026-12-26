const vscode = require("vscode");
const http = require("node:http");
const https = require("node:https");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { registerSettings } = require("./sidebar-settings");
const { registerDictation } = require("./dictation");

// Dev-Server wie Storybook brauchen deutlich länger als Vite. Der Tab zeigt
// solange einen Hinweis und lädt die Seite, sobald der Server antwortet.
const PROBE_TIMEOUT_MS = 2000;
const RETRY_INTERVAL_MS = 1000;
const MAX_WAIT_MS = 300000;
const SERVER_SCAN_MS = 3000;
const PREVIEW_TYPE = "vibecodeWorkspace.autoOpenTab";
// VS Code hat Fokusbefehle nur für die ersten acht Editorgruppen.
const GROUP_NAMES = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth"];
const TERMINAL_LAYOUTS = [
    { value: "panel", label: "Splits im Terminalpanel", detail: "Bisherige Ansicht unten im Fenster" },
    { value: "tabs", label: "Terminal-Tabs pro Projekt", detail: "Eine Editorzeile mit einer Tableiste je Projekt" },
    { value: "grid", label: "Terminal-Raster pro Projekt", detail: "Terminals nebeneinander, Projekte untereinander" },
];

function escapeHtml(value) {
    return value
        .replace(/&/g, "&amp;")
        .replace(/"/g, "&quot;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");
}

function tabTitle(url) {
    try {
        return new URL(url).host;
    } catch {
        return url;
    }
}

function frameOrigin(url) {
    try {
        return new URL(url).origin;
    } catch {
        return url;
    }
}

function delay(milliseconds) {
    return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function isReachable(url) {
    return new Promise((resolve) => {
        let settled = false;
        const finish = (value) => {
            if (settled) return;
            settled = true;
            resolve(value);
        };
        try {
            const client = url.startsWith("https:") ? https : http;
            const request = client.get(url, { timeout: PROBE_TIMEOUT_MS }, (response) => {
                response.resume();
                finish(true);
            });
            request.on("error", () => finish(false));
            request.on("timeout", () => {
                request.destroy();
                finish(false);
            });
        } catch {
            finish(false);
        }
    });
}

function page(csp, body) {
    return `<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<style>
html, body { margin: 0; padding: 0; width: 100%; height: 100%; }
iframe { width: 100%; height: 100%; border: 0; display: block; }
.status {
    display: flex; align-items: center; justify-content: center; height: 100%;
    font-family: var(--vscode-font-family); font-size: 13px;
    color: var(--vscode-descriptionForeground); background: var(--vscode-editor-background);
}
</style>
</head>
<body>${body}</body>
</html>`;
}

function statusHtml(message) {
    return page("default-src 'none'; style-src 'unsafe-inline';",
        `<div class="status">${escapeHtml(message)}</div>`);
}

function frameHtml(url) {
    return page(`default-src 'none'; frame-src ${frameOrigin(url)}; style-src 'unsafe-inline';`,
        `<iframe src="${escapeHtml(url)}" sandbox="allow-scripts allow-forms allow-same-origin allow-downloads"></iframe>`);
}

function openTab(url, viewColumn = vscode.ViewColumn.Active) {
    const panel = vscode.window.createWebviewPanel(
        PREVIEW_TYPE,
        tabTitle(url),
        { viewColumn, preserveFocus: true },
        { enableScripts: true, retainContextWhenHidden: true }
    );

    let disposed = false;
    panel.onDidDispose(() => {
        disposed = true;
    });
    panel.webview.html = statusHtml(`Warte auf ${url} …`);

    (async () => {
        // Die UI-Erweiterung läuft auf dem Mac. VS Code leitet localhost-URLs
        // zum SSH-Host weiter, auch wenn der lokale Port bereits belegt ist.
        let target = url;
        try {
            const parsed = new URL(url);
            if (vscode.env?.remoteName && ["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname)) {
                target = (await vscode.env.asExternalUri(vscode.Uri.parse(url))).toString();
            }
        } catch (error) {
            if (!disposed) panel.webview.html = statusHtml(`${url} konnte nicht weitergeleitet werden: ${error.message}`);
            return;
        }
        const deadline = Date.now() + MAX_WAIT_MS;
        while (!disposed) {
            if (await isReachable(target)) {
                if (!disposed) panel.webview.html = frameHtml(target);
                return;
            }
            if (Date.now() >= deadline) {
                if (!disposed) panel.webview.html = statusHtml(`${url} antwortet nicht. Tab schließen und Workspace neu starten.`);
                return;
            }
            await delay(RETRY_INTERVAL_MS);
        }
    })();
    return panel;
}

function isSameTask(candidate, task) {
    return candidate.name === task.name && candidate.scope === task.scope;
}

// executeTask liefert die Ausführung bereits vor dem tatsächlichen Start zurück.
// Erst das Prozessstart-Ereignis bestätigt, dass das Terminal angelegt wurde.
function startTask(task) {
    return new Promise((resolve, reject) => {
        const subscriptions = [];
        let timeout;
        const finish = (error) => {
            clearTimeout(timeout);
            subscriptions.forEach((subscription) => subscription.dispose());
            if (error) reject(error);
            else resolve();
        };
        subscriptions.push(vscode.tasks.onDidStartTaskProcess((event) => {
            if (isSameTask(event.execution.task, task)) finish();
        }));
        // Auch ein sofort beendeter/fehlgeschlagener Task darf die restlichen
        // Terminals nicht blockieren. Auf das Ende laufender Server warten wir nicht.
        subscriptions.push(vscode.tasks.onDidEndTask((event) => {
            if (isSameTask(event.execution.task, task)) finish();
        }));
        timeout = setTimeout(() => finish(new Error("Terminal-Start dauert zu lange.")), 30000);
        try {
            Promise.resolve(vscode.tasks.executeTask(task)).catch(finish);
        } catch (error) {
            finish(error);
        }
    });
}

async function startOrderedTasks() {
    const labels = vscode.workspace.getConfiguration("vibecodeWorkspace").get("autoStartTasks", []);
    if (!Array.isArray(labels) || !labels.length) return;
    const tasks = (await vscode.tasks.fetchTasks()).filter((task) => task.scope === vscode.TaskScope.Workspace);
    for (const label of new Set(labels)) {
        if (typeof label !== "string" || !label.trim()) continue;
        const task = tasks.find((candidate) => candidate.name === label);
        if (task && vscode.tasks.taskExecutions.some((execution) => isSameTask(execution.task, task))) continue;
        try {
            if (!task) throw new Error("Workspace-Task wurde nicht gefunden.");
            await startTask(task);
        } catch (error) {
            vscode.window.showWarningMessage(`VibeCode: ${label} konnte nicht gestartet werden: ${error.message}`);
        }
    }
}

function shellQuote(value) {
    return "'" + value.replace(/'/g, "'\\''") + "'";
}

function uniqueTerminals(definitions) {
    const seen = new Set();
    return definitions.filter((definition) => {
        if (!definition || typeof definition.name !== "string" || !definition.name.trim() ||
            typeof definition.command !== "string" || !definition.command.trim() || seen.has(definition.name)) return false;
        seen.add(definition.name);
        return true;
    });
}

function findTerminal(name) {
    return vscode.window.terminals.find((terminal) =>
        terminal.name === name || terminal.name.startsWith(name + " ("));
}

// Wird nur das Fenster geschlossen und nicht VS Code beendet, sterben die Terminals, ihre Editor-Tabs bleiben aber gespeichert. Beim nächsten
// Öffnen macht VS Code aus jedem eine leere Shell. Geschlossen wird nur, was mit dem Fenster neu entstanden ist und in dem nichts läuft.
async function closeLeftoverShells(restored) {
    const shells = new Map();
    for (const terminal of restored) {
        if (terminal.name === path.basename(vscode.env.shell)) shells.set(String(await terminal.processId), terminal);
    }
    const { execFile } = require("node:child_process");
    // Solange eine Shell ihre Startdateien lädt, hat sie Unterprozesse. Darum mehrmals nachsehen.
    for (let attempt = 0; shells.size && attempt < 10; attempt++) {
        await delay(1000);
        const output = await new Promise((resolve, reject) => execFile("/bin/ps", ["-axo", "pid=,ppid=,etime="],
            (error, stdout) => error ? reject(error) : resolve(stdout)));
        const processes = output.trim().split("\n").map((line) => line.trim().split(/\s+/));
        const parents = new Set(processes.map(([, parent]) => parent));
        for (const [pid, , elapsed] of processes) {
            const [seconds, minutes, hours = 0, days = 0] = elapsed.split(/[-:]/).reverse().map(Number);
            const age = seconds + 60 * (minutes + 60 * (hours + 24 * days));
            if (!shells.has(pid) || parents.has(pid)) continue;
            if (age <= process.uptime() + 10) shells.get(pid).dispose();
            shells.delete(pid);
        }
    }
}

function terminalLocationKey(definition) {
    return JSON.stringify([definition.cwd ?? "", definition.name]);
}

function terminalLayout(definition, layout, overrides) {
    if (!definition.group) return "panel";
    return definition.placement ?? overrides[terminalLocationKey(definition)] ?? layout;
}

async function editorTerminalLocations(definitions, layout, overrides) {
    const locations = new Map();
    const projects = new Map();
    for (const definition of definitions) {
        const destination = terminalLayout(definition, layout, overrides);
        if (destination !== "tabs" && destination !== "grid") continue;
        if (!projects.has(definition.group)) projects.set(definition.group, { panes: [] });
        const project = projects.get(definition.group);
        if (destination === "tabs") {
            if (!project.tabs) {
                project.tabs = [];
                project.panes.push(project.tabs);
            }
            project.tabs.push(definition);
        } else {
            project.panes.push([definition]);
        }
    }
    const groups = [];
    let column = 1;
    for (const { panes } of projects.values()) {
        for (const pane of panes) {
            for (const terminal of pane) {
                locations.set(terminal.name, { viewColumn: column, preserveFocus: true });
            }
            column++;
        }
        groups.push(panes.length > 1 ? { groups: panes.map(() => ({})) } : {});
    }
    if (![...locations.keys()].some((name) => !findTerminal(name))) return locations;

    // VS Code alternates orientation at each level. The root stacks projects,
    // and every nested group places that project's terminals side by side.
    const singleRow = groups.length === 1 && groups[0].groups;
    try {
        await vscode.commands.executeCommand("vscode.setEditorLayout", singleRow
            ? { orientation: 0, groups: singleRow }
            : { orientation: 1, groups });
    } catch (error) {
        vscode.window.showWarningMessage(`VibeCode: Das Editorlayout konnte nicht geöffnet werden. Die Terminals starten im Panel. ${error.message}`);
        locations.clear();
    }
    return locations;
}

async function showStartedTerminal(definition, terminal) {
    let timeout;
    try {
        await Promise.race([
            terminal.processId,
            new Promise((_, reject) => {
                timeout = setTimeout(() => reject(new Error("Terminal-Start dauert zu lange.")), 30000);
            }),
        ]);
        terminal.show(true);
    } catch (error) {
        terminal.dispose();
        vscode.window.showWarningMessage(`VibeCode: ${definition.name} konnte nicht gestartet werden: ${error.message}`);
    } finally {
        clearTimeout(timeout);
    }
}

async function startTerminals(definitions, layout, overrides) {
    const editorLocations = await editorTerminalLocations(definitions, layout, overrides);
    const panelProject = (definition) => definition.group && !editorLocations.has(definition.name);
    // Queue all project panel splits before waiting for any editor terminal.
    const startupOrder = editorLocations.size
        ? [...definitions.filter(panelProject), ...definitions.filter((definition) => !panelProject(definition))]
        : definitions;
    const parents = new Map();
    const created = [];
    for (const definition of startupOrder) {
        const editorLocation = editorLocations.get(definition.name);
        // Beim Neuladen keine laufenden Agenten/Server ein zweites Mal starten.
        const existing = findTerminal(definition.name);
        if (existing) {
            if (definition.group && !editorLocation) parents.set(definition.group, existing);
            continue;
        }
        let terminal;
        try {
            const parent = parents.get(definition.group);
            const command = definition.type === "process"
                ? [definition.command, ...(definition.args || [])].map(shellQuote).join(" ")
                : definition.command;
            const shellPath = definition.shellPath || "/bin/zsh";
            terminal = vscode.window.createTerminal({
                name: definition.name,
                // Ein URI erhält die SSH-Authority; ein fsPath würde diese verlieren.
                cwd: definition.cwd?.startsWith("vscode-remote://")
                    ? vscode.Uri.parse(definition.cwd) : definition.cwd,
                env: definition.env,
                shellPath,
                // Ein direkter Start wie bei Shell-Tasks verhindert, dass andere
                // Erweiterungen Aktivierungsbefehle in laufende Agenten schicken.
                // Ctrl+C beendet nur den gestarteten Befehl. Auch ein exec im
                // Befehl darf die Shell, die danach den Prompt öffnet, nicht ersetzen.
                shellArgs: ["-l", "-c", definition.close ? command
                    : `trap ':' INT\n(\ntrap - INT\n${command}\n)\nexec ${shellQuote(shellPath)} -l`],
                iconPath: new vscode.ThemeIcon("terminal",
                    definition.color ? new vscode.ThemeColor(definition.color) : undefined),
                color: definition.color ? new vscode.ThemeColor(definition.color) : undefined,
                location: editorLocation ?? (parent ? { parentTerminal: parent } : vscode.TerminalLocation.Panel),
            });
        } catch (error) {
            vscode.window.showWarningMessage(`VibeCode: ${definition.name} konnte nicht gestartet werden: ${error.message}`);
            continue;
        }
        if (editorLocation) {
            // Editor-Tabs nacheinander öffnen, damit ihre Reihenfolge stabil bleibt.
            await showStartedTerminal(definition, terminal);
        } else {
            // Panel-Splits synchron anlegen. VS Code kann einen neu angelegten
            // parentTerminal nach seinem Open-Ereignis nicht mehr auflösen.
            if (definition.group) parents.set(definition.group, terminal);
            created.push({ definition, terminal });
        }
    }
    for (const { definition, terminal } of created) await showStartedTerminal(definition, terminal);
}

async function chooseTerminalLocations(settings, projects) {
    const overrides = { ...settings.get("terminalLocations", {}) };
    const layout = settings.get("terminalLayout", "panel");
    const selected = await vscode.window.showQuickPick(projects.map((definition) => ({
        label: definition.name,
        description: TERMINAL_LAYOUTS.find((item) => item.value === terminalLayout(definition, layout, overrides))?.label,
        definition,
    })), { canPickMany: true, placeHolder: "Terminals ohne festen Öffnungsort im Preset auswählen" });
    if (!selected?.length) return;
    const choice = await vscode.window.showQuickPick([
        ...TERMINAL_LAYOUTS,
        { value: "default", label: "Standard-Layout verwenden" },
    ], { placeHolder: "Öffnungsort für die gewählten Terminals" });
    if (!choice) return;
    for (const { definition } of selected) {
        const key = terminalLocationKey(definition);
        if (choice.value === "default") delete overrides[key];
        else overrides[key] = choice.value;
    }
    await settings.update("terminalLocations", overrides, vscode.ConfigurationTarget.Global);
    return choice;
}

// „Tailscale mit VibeCode starten und beenden“: Solange ein von VibeCode geöffnetes Fenster lebt, berührt es alle 15 Sekunden eine
// Datei im Ordner tailscale-sessions des Remote-Moduls. Der Wächter dort trennt Tailscale erst, wenn keine Datei mehr frisch ist.
// Gemeldet wird nur, wenn dieser Ordner existiert (die Funktion ist an) und das Fenster einen VibeCode-Workspace zeigt
// (~/.vibe-workspaces/…). Fehlt die Meldung aus irgendeinem Grund, bleibt Tailscale an: im Zweifel wird nie getrennt.
const HEARTBEAT_INTERVAL_MS = 15000;
let stopHeartbeat = () => {};

function sessionsFolder() {
    const base = process.env.VIBECODE_REMOTE_DIR || path.join(os.homedir(), ".config", "vibecode-workspace", "remote");
    return path.join(base, "tailscale-sessions");
}

function isVibeCodeWindow() {
    // Auch ein SSH-Fenster: der Launcher öffnet dafür eine lokale …-SSH-….code-workspace-Datei mit remoteAuthority, VS Code kann ihre
    // Adresse aber mit dem Remote-Schema liefern. Darum zählt nur der Ordner im Pfad, nicht das Schema.
    const file = vscode.workspace.workspaceFile;
    const where = file && (file.path || file.fsPath);
    return typeof where === "string" && where.split(/[\\/]/).includes(".vibe-workspaces");
}

function startHeartbeat(context) {
    stopHeartbeat();
    if (!isVibeCodeWindow()) return;
    const folder = sessionsFolder();
    const file = path.join(folder, `${process.pid}.json`);
    const beat = () => {
        try {
            if (fs.existsSync(folder)) fs.writeFileSync(file, JSON.stringify({ pid: process.pid, at: Date.now() }));
        } catch {
            // Eine fehlende Meldung heißt nur: Tailscale bleibt an.
        }
    };
    beat();
    const timer = setInterval(beat, HEARTBEAT_INTERVAL_MS);
    stopHeartbeat = () => {
        clearInterval(timer);
        try {
            fs.unlinkSync(file);
        } catch {
            // schon weg
        }
        stopHeartbeat = () => {};
    };
    context.subscriptions.push({ dispose: () => stopHeartbeat() });
}

// „Local Dev in einem offenen Fenster“: Jedes lokale VibeCode-Fenster meldet sich im Ordner windows (<pid>.json: Name, Ordner,
// Workspace-Datei, App) und nimmt dort einen Auftrag <pid>.request.json an. Der Absender (local-dev/launcher.zsh) schreibt nur Daten,
// nie einen Befehl: das Terminal baut die Erweiterung selbst. Angenommen wird per rename (wer zuerst umbenennt, gewinnt: das Fenster
// nach .taken, der Absender nach Zeitüberschreitung nach .cancelled), die Antwort steht in <pid>.result.json. SSH-Fenster melden
// sich nicht: Local Dev läuft nur auf diesem Mac, und createTerminal würde dort auf dem Host starten.
const WINDOW_TICK_MS = 1000;
const WINDOW_REFRESH_TICKS = 10;
const REQUEST_MAX_AGE_MS = 30000;
let stopWindowRegistry = () => {};

function windowsFolder() {
    return process.env.VIBECODE_WINDOWS_DIR || path.join(os.homedir(), ".config", "vibecode-workspace", "windows");
}

function windowInfo() {
    const file = vscode.workspace.workspaceFile;
    const appRoot = (vscode.env && vscode.env.appRoot) || "";
    return {
        pid: process.pid, at: Date.now(), name: vscode.workspace.name || "", trusted: vscode.workspace.isTrusted,
        folders: (vscode.workspace.workspaceFolders || []).map((folder) => folder.uri.fsPath),
        workspaceFile: (file && file.fsPath) || "",
        app: appRoot.includes(".app/") ? `${appRoot.split(".app/")[0]}.app` : "",
    };
}

function requestText(value) {
    return typeof value === "string" && value.length > 0 && value.length < 300 && !/[\u0000-\u001f\u007f]/.test(value) ? value : "";
}

// Alles prüfen, nichts übernehmen: Repository ein vorhandener absoluter Ordner, Skript genau local-dev/launcher.zsh.
function localDevDefinition(request) {
    const { provider, model, framework, repository, script } = Object.fromEntries(
        ["provider", "model", "framework", "repository", "script"].map((key) => [key, requestText(request[key])]));
    if (!provider || !model || !framework || !repository || !script) throw new Error("Der Auftrag ist unvollständig.");
    if (!(Number(request.at) > Date.now() - REQUEST_MAX_AGE_MS)) throw new Error("Der Auftrag ist zu alt.");
    if (!path.isAbsolute(repository) || !fs.statSync(repository).isDirectory()) throw new Error("Das Repository fehlt.");
    if (path.basename(script) !== "launcher.zsh" || path.basename(path.dirname(script)) !== "local-dev" || !fs.statSync(script).isFile()) {
        throw new Error("Das Local-Dev-Skript fehlt.");
    }
    return {
        // Derselbe Name wie im Workspace-Start: läuft es dort schon, startet es nicht noch einmal.
        name: `${path.basename(repository)} · Local Dev`, type: "process", command: "/bin/zsh", args: [script, "start"], cwd: repository,
        env: { LOCAL_DEV_PROVIDER: provider, LOCAL_DEV_MODEL: model, LOCAL_DEV_FRAMEWORK: framework, LOCAL_DEV_REPOSITORY_PATH: repository },
    };
}

async function answerWindowRequest(folder) {
    const file = path.join(folder, `${process.pid}.request.json`);
    const taken = path.join(folder, `${process.pid}.taken.json`);
    try {
        fs.renameSync(file, taken);
    } catch {
        return;                                   // kein Auftrag, oder der Absender hat ihn zurückgezogen
    }
    let id = "";
    const answer = (outcome, message = "") => {
        const result = path.join(folder, `${process.pid}.result.json`);
        try {
            fs.writeFileSync(`${result}.tmp`, JSON.stringify({ id, outcome, message }), { mode: 0o600 });
            fs.renameSync(`${result}.tmp`, result);
        } catch {
            // Ohne Antwort fällt der Absender nach der Wartezeit auf das Terminal zurück.
        }
    };
    try {
        const request = JSON.parse(fs.readFileSync(taken, "utf8"));
        fs.unlinkSync(taken);
        id = typeof request.id === "string" ? request.id : "";
        if (!vscode.workspace.isTrusted) return answer("untrusted", "Das Fenster ist nicht vertrauenswürdig.");
        const definition = localDevDefinition(request);
        const existing = findTerminal(definition.name);
        if (existing) {
            existing.show();
            return answer("running");
        }
        await startTerminals([definition], "panel", {});
        if (findTerminal(definition.name)) answer("started");
        else answer("error", "Das Terminal wurde nicht angelegt.");
    } catch (error) {
        try {
            fs.unlinkSync(taken);
        } catch {
            // schon weg
        }
        answer("error", error.message);
    }
}

function pickMobileDevice(devices, title) {
    if (!devices.length) throw new Error("Das Handy mit demselben Tailscale-Konto wie den Mac verbinden.");
    return vscode.window.showQuickPick(devices.map((device) => ({
        label: device.name,
        description: (device.mobile ? "Mobilgerät" : "Anderes Gerät") + (device.online ? " · Online" : " · Offline"),
        device,
    })), { title, placeHolder: "Eigenes Gerät wählen. Fehlt das Handy? Dort Tailscale mit demselben Konto verbinden." });
}

function registerDashboard(context, folder, report) {
    const file = path.join(path.dirname(sessionsFolder()), "mobile-dashboard.json");
    const command = "vibecodeWorkspace.mobileDashboard";
    const button = vscode.window.createStatusBarItem(command, vscode.StatusBarAlignment.Right, 87);
    button.name = "VibeCode Handy-Übersicht";
    button.command = command;
    let active, config, state, disposed = false, choosing = false;

    function show(next) {
        state = next;
        if (disposed || !vscode.workspace.isTrusted) return;
        button.text = next?.link ? "$(broadcast) Handy-Übersicht" : "$(list-unordered) Handy-Übersicht";
        button.tooltip = next?.link ? `Freigegeben für ${next.name} · Link kopieren oder beenden` :
            next?.busy ? "Port der Handy-Übersicht belegt" :
            next ? "Warte auf Tailscale und das gewählte Gerät" : "Laufende Webprojekte auf dem Handy öffnen";
        button.show();
        report(next ? { pair: JSON.parse(config), link: next.link, busy: next.busy } : null);
    }

    // Alle lokalen Fenster beachten dieselbe Freigabe. Der feste Port gehört nur einem Fenster.
    function sync() {
        if (disposed || !vscode.workspace.isTrusted) return;
        let saved;
        try {
            const value = JSON.parse(fs.readFileSync(file, "utf8"));
            if (value.machine && value.device && ["workspaces", "all"].includes(value.scope)) saved = value;
        } catch { /* Ohne lokale Zustimmung bleibt die Übersicht aus. */ }
        const key = JSON.stringify(saved);
        if (config !== key) {
            active?.dispose();
            active = undefined;
            config = key;
            show(undefined);
            if (saved) {
                const { discover, workspaceFolders } = require("./mobile-projects");
                const scan = () => discover(saved.scope === "workspaces" ? workspaceFolders(folder) : undefined);
                active = require("./mobile-dashboard").controller(saved, scan, show);
            }
        }
        return active?.refresh();
    }

    async function manage() {
        if (disposed || choosing || !vscode.workspace.isTrusted) return;
        choosing = true;
        try {
            await sync();
            if (!active) {
                const network = await require("./mobile-preview").network();
                if (disposed) return;
                const choice = await pickMobileDevice(network.devices, "Gerät für die feste Handy-Übersicht");
                if (!choice || disposed) return;
                const scope = await vscode.window.showWarningMessage(
                    `Webprojekte für „${choice.label}“ freigeben?`,
                    { modal: true, detail: "Das Gerät kann erkannte Dev-Server samt Quellcode und APIs öffnen. Wähle offene, vertrauenswürdige VibeCode-Projekte oder alle erkannten Webprojekte auf diesem Mac. Die Auswahl gilt auch für neue Server, nach Tailscale-Reconnects und beim nächsten VibeCode-Start." },
                    "Nur VibeCode", "Alle Webprojekte");
                if (disposed || !["Nur VibeCode", "Alle Webprojekte"].includes(scope)) return;
                const pair = require("./mobile-dashboard").pairing(network, choice.device, scope === "Nur VibeCode" ? "workspaces" : "all");
                fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
                fs.writeFileSync(file, JSON.stringify(pair), { mode: 0o600, flag: "wx" });
                await sync();
            }
        } catch (error) {
            vscode.window.showErrorMessage("Handy-Übersicht: " + error.message);
            return;
        } finally {
            choosing = false;
        }
        if (disposed || !active) return;
        const current = config;
        const link = state?.link;
        const scope = JSON.parse(config).scope === "workspaces" ? "Nur VibeCode" : "Alle Webprojekte";
        const message = link ? `Handy-Übersicht für ${state.name} · ${scope} · ${link}` :
            state?.busy ? "Port 47831 ist belegt. Falls die Übersicht in einem anderen Fenster läuft, kopiere dort den Link." :
            "Handy-Übersicht eingerichtet. Warte auf Tailscale und das gewählte Gerät.";
        const action = await vscode.window.showInformationMessage(message, ...(link ? ["Link kopieren"] : []), "Übersicht deaktivieren");
        if (!action || disposed || current !== config) return;
        try {
            if (action === "Link kopieren" && link === state?.link) await vscode.env.clipboard.writeText(link);
            // Das App-Menü schreibt dieselbe Auswahl als eingerücktes JSON.
            if (action === "Übersicht deaktivieren" && JSON.stringify(JSON.parse(fs.readFileSync(file, "utf8"))) === current) {
                fs.unlinkSync(file);
                sync();
            }
        } catch (error) {
            vscode.window.showErrorMessage("Handy-Übersicht: " + error.message);
        }
    }

    context.subscriptions.push(button, vscode.commands.registerCommand(command, manage));
    if (vscode.workspace.isTrusted) show();
    else context.subscriptions.push(vscode.workspace.onDidGrantWorkspaceTrust(() => { show(); sync(); }));
    return { sync, dispose() { disposed = true; active?.dispose(); } };
}

function startWindowRegistry(context) {
    stopWindowRegistry();
    if (!isVibeCodeWindow() || vscode.env.remoteName) return;
    const folder = windowsFolder();
    const file = path.join(folder, `${process.pid}.json`);
    let mobileDashboard = null;
    const report = (status = mobileDashboard) => {
        mobileDashboard = status;
        try {
            fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
            fs.writeFileSync(file, JSON.stringify({ ...windowInfo(), mobileDashboard }), { mode: 0o600 });
        } catch {
            // Ohne Meldung fehlt das Fenster nur in der Auswahl.
        }
    };
    const dashboard = registerDashboard(context, folder, report);
    const refresh = () => { report(); dashboard.sync(); };
    let ticks = 0;
    refresh();
    const timer = setInterval(() => {
        if (++ticks % WINDOW_REFRESH_TICKS === 0) refresh();
        answerWindowRequest(folder).catch(() => {});
    }, WINDOW_TICK_MS);
    stopWindowRegistry = () => {
        clearInterval(timer);
        dashboard.dispose();
        try {
            fs.unlinkSync(file);
        } catch {
            // schon weg
        }
        stopWindowRegistry = () => {};
    };
    context.subscriptions.push({ dispose: () => stopWindowRegistry() });
}

// So schmal macht VS Code eine Editorgruppe höchstens.
const MIN_GROUP_WIDTH = 220;

function countGroups(entries) {
    return entries.reduce((sum, entry) => sum + (entry.groups ? countGroups(entry.groups) : 1), 0);
}

function rememberTab(panels, url, viewColumn) {
    const panel = openTab(url, viewColumn);
    const key = previewAddress(url) || url;
    panels.set(key, panel);
    panel.onDidDispose(() => { if (panels.get(key) === panel) panels.delete(key); });
    return panel;
}

function previewAddress(value) {
    try {
        const address = value.trim();
        const url = new URL(/^\d+$/.test(address) ? `http://localhost:${address}` : address);
        if (["http:", "https:"].includes(url.protocol) && url.hostname) return url.toString();
    } catch { /* Eingabe bleibt im Dialog, bis eine gültige Adresse gewählt ist. */ }
    return null;
}

let stopMobilePreview = () => {};

function registerPreviewSwitcher(context, panels, waitForTerminals) {
    const commands = vscode.commands;
    const groups = vscode.window.tabGroups;
    const toggle = "vibecodeWorkspace.togglePreview";
    const changeAddress = "vibecodeWorkspace.changePreviewAddress";
    const changeMode = "vibecodeWorkspace.togglePreviewMode";
    const button = vscode.window.createStatusBarItem("vibecodeWorkspace.preview", vscode.StatusBarAlignment.Right, 90);
    button.name = "VibeCode Agenten und Vorschau";
    button.command = toggle;
    const addressButton = vscode.window.createStatusBarItem("vibecodeWorkspace.previewAddress", vscode.StatusBarAlignment.Right, 89);
    addressButton.name = "VibeCode Vorschau-Adresse";
    addressButton.command = changeAddress;
    addressButton.text = "$(link) URL";
    addressButton.tooltip = "Vorschau-Adresse ändern oder neu laden";
    const phone = vscode.window.createStatusBarItem("vibecodeWorkspace.mobilePreview", vscode.StatusBarAlignment.Right, 88);
    phone.name = "VibeCode Handy-Vorschau";
    phone.command = "vibecodeWorkspace.mobilePreview";
    const modeButton = vscode.window.createStatusBarItem("vibecodeWorkspace.previewMode", vscode.StatusBarAlignment.Right, 89.5);
    modeButton.name = "VibeCode Vorschau-Ansicht";
    modeButton.command = changeMode;
    const configuredUrls = new Set(panels.keys());
    let selectedUrl;
    let selectedPanel;
    let showing = false;
    let switching = false;
    let mobile;
    let mobilePanel;
    let startingMobile = false;
    let disposed = false;
    // Automatisch geöffnete Dev-Server. Ein davon geschlossener Tab kommt nicht von selbst wieder.
    const offeredUrls = new Set();
    const tracked = new WeakSet();
    let watching = false;
    let watchUntil = 0;
    // Solange die Vorschau neben den Agenten steht: deren vorheriges Editorlayout, bei Agenten im Panel ein leeres Objekt.
    // VS Code stellt die Teilung nach einem Neustart ohne die Vorschau wieder her, darum überlebt der Wert das Fenster.
    let split = context.workspaceState.get("previewSplit");
    const setSplit = (value) => {
        split = value;
        void context.workspaceState.update("previewSplit", value);
    };

    const settings = () => vscode.workspace.getConfiguration("vibecodeWorkspace");
    const splitMode = () => settings().get("previewMode", "full") === "split";

    function mobileTarget() {
        if (selectedUrl && !vscode.env?.remoteName && vscode.workspace.isTrusted) {
            return require("./mobile-preview").localTarget(selectedUrl);
        }
    }

    function updateButtons() {
        button.text = showing ? "$(terminal) Agenten" : "$(preview) Vorschau";
        button.tooltip = showing ? "Vorschau ausblenden, nur Agenten zeigen (⌘⌥V)" : "Browser-Vorschau öffnen (⌘⌥V)";
        button.show();
        modeButton.text = splitMode() ? "$(split-horizontal) 50/50" : "$(screen-full) Vollbild";
        modeButton.tooltip = splitMode() ? "Vorschau rechts neben den Agenten. Klicken für Vollbild" :
            "Vorschau im Vollbild. Klicken für 50/50 mit den Agenten links";
        modeButton.show();
        if (showing) addressButton.show();
        else addressButton.hide();
        phone.text = mobile ? "$(broadcast) Handy aktiv" : "$(device-mobile) Handy";
        phone.tooltip = mobile ? "Link kopieren oder Handy-Vorschau beenden" : "Diesen Dev-Server über Tailscale am Handy testen";
        if (mobile || (showing && mobileTarget())) phone.show();
        else phone.hide();
    }

    async function beginMobile(panel, url) {
        const preview = require("./mobile-preview");
        const { devices } = await preview.network();
        if (disposed || panel !== selectedPanel) return;
        const choice = await pickMobileDevice(devices, `Handy-Vorschau für Port ${url.port}`);
        if (!choice || disposed || panel !== selectedPanel) return;
        const confirm = await vscode.window.showWarningMessage(
            `Dev-Server auf Port ${url.port} für „${choice.label}“ freigeben?`,
            { modal: true, detail: "Alle Pfade des Ports inklusive Quellcode und APIs sind erreichbar. Die Freigabe endet beim Schließen des Vorschau-Tabs oder nach acht Stunden." },
            "Freigeben");
        if (confirm !== "Freigeben" || disposed || panel !== selectedPanel) return;
        mobilePanel = panel;
        mobile = await preview.start(url.href, choice.device, (reason) => {
            mobile = undefined;
            if (!disposed) updateButtons();
            if (reason) vscode.window.showWarningMessage("Handy-Vorschau beendet. " + reason);
        });
        if (disposed || panel !== selectedPanel) return mobile.dispose();
        updateButtons();
    }

    async function manageMobile() {
        if (disposed || startingMobile || vscode.env?.remoteName || !vscode.workspace.isTrusted) return;
        try {
            if (!mobile) {
                const url = mobileTarget();
                if (!selectedPanel || !url) {
                    vscode.window.showInformationMessage("Zuerst mit ⌘⌥V einen lokalen HTTP-Dev-Server mit Port ab 1024 öffnen.");
                    return;
                }
                startingMobile = true;
                try {
                    await beginMobile(selectedPanel, url);
                } finally {
                    startingMobile = false;
                }
                if (!mobile) return;
            }
            const active = mobile;
            const action = await vscode.window.showInformationMessage(
                `Handy-Vorschau über Tailscale: ${new URL(active.link).origin}`, "Link kopieren", "Freigabe beenden");
            if (mobile !== active) return;
            if (action === "Link kopieren") await vscode.env.clipboard.writeText(active.link);
            if (action === "Freigabe beenden") active.dispose();
        } catch (error) {
            vscode.window.showErrorMessage("Handy-Vorschau: " + error.message);
        }
    }

    // Editorgruppen, die außer Vorschauen noch etwas zeigen.
    const agentGroups = () => groups.all.filter((group) => group.tabs.some((tab) => !tab.input?.viewType?.endsWith(PREVIEW_TYPE)));

    // Laufende Dev-Server aller Projekte dieses Fensters. Bei SSH laufen sie auf dem anderen Rechner.
    function serverRoots() {
        if (vscode.env?.remoteName || !vscode.workspace.isTrusted) return [];
        return (vscode.workspace.workspaceFolders || []).filter((folder) => folder.uri.scheme === "file").flatMap((folder) => {
            try { return [fs.realpathSync(folder.uri.fsPath)]; } catch { return []; }
        });
    }

    async function findServers() {
        const roots = serverRoots();
        if (!roots.length) return [];
        try {
            const found = await require("./mobile-projects").discover(roots);
            return [...new Set(found.map(({ port }) => `http://localhost:${port}/`))];
        } catch {
            return [];        // Ohne Erkennung bleibt die Eingabe von Hand.
        }
    }

    const sameServer = (url) => [...panels.keys()].find((key) => frameOrigin(key) === frameOrigin(url));

    // Der zuletzt angeklickte Vorschau-Tab ist der, auf den sich URL, Handy und der nächste Wechsel beziehen.
    function track(url, panel) {
        if (tracked.has(panel)) return;
        tracked.add(panel);
        const select = (nextUrl, next) => {
            selectedUrl = nextUrl;
            selectedPanel = next;
            updateButtons();
        };
        panel.onDidChangeViewState(() => {
            if (panel.active && showing && !switching) select(url, panel);
        });
        panel.onDidDispose(() => {
            if (mobilePanel === panel) mobile?.dispose();
            if (selectedPanel !== panel) return;
            selectedPanel = undefined;
            if (!showing) return;
            const next = [...panels].at(-1);
            if (next) select(...next);
            else void showAgents().catch(reportError);
        });
    }

    // Dev-Server sind unterschiedlich schnell bereit, darum kommen spätere Tabs neben der offenen Vorschau dazu.
    async function watchServers() {
        watchUntil = Date.now() + MAX_WAIT_MS;
        if (watching || !serverRoots().length) return;
        watching = true;
        while (showing && !disposed && Date.now() < watchUntil) {
            const found = await findServers();
            if (showing && !disposed && !switching && selectedPanel) {
                const current = selectedPanel;
                const added = found.filter((url) => !offeredUrls.has(url) && !sameServer(url));
                found.forEach((url) => offeredUrls.add(url));
                for (const url of added) track(url, rememberTab(panels, url, current.viewColumn));
                if (added.length) current.reveal(current.viewColumn, true);
            }
            await delay(SERVER_SCAN_MS);
        }
        watching = false;
    }

    // WebviewPanel.reveal() is asynchronous on the workbench side; wait until the tab is where the next command needs it.
    async function reveal(panel, column, preserveFocus, ready) {
        panel.reveal(column, preserveFocus);
        const deadline = Date.now() + 3000;
        const open = () => [...panels.values()].includes(panel);
        while (open() && !ready() && Date.now() < deadline) await delay(50);
        if (open() && !ready()) throw new Error("Der Vorschau-Tab konnte nicht aktiviert werden.");
    }

    // Alle Vorschauen gemeinsam verschieben, die gewählte liegt am Ende vorn.
    async function revealAll(selected, move) {
        const all = [...panels.values()];
        for (const panel of all) if ([...panels.values()].includes(panel)) await move(panel);
        if (all.at(-1) !== selected && selectedPanel === selected) await move(selected);
    }

    const terminalGroups = () => groups.all.filter((group) => group.tabs.some((tab) => tab.input instanceof vscode.TabInputTerminal));
    const terminalIn = (tabs) => tabs.map((tab) => tab?.input instanceof vscode.TabInputTerminal ? findTerminal(tab.label) : undefined).find(Boolean);
    const besideTerminal = (panel) => terminalGroups().some((group) => group.viewColumn === panel.viewColumn);

    // Bekommt eine Gruppe auf ihrer Mindestgröße den Fokus, zieht VS Code sie groß und drückt alle anderen auf ihr Minimum, auch die Vorschau.
    // Nur dann wird wieder halbiert, sonst bleiben von Hand gezogene Breiten.
    async function keepSplit() {
        if (!split?.layout) return;
        const { orientation, groups: columns } = await commands.executeCommand("vscode.getEditorLayout");
        const agents = columns.slice(0, -1);
        if (orientation !== 0 || !agents.length || columns.at(-1).size > MIN_GROUP_WIDTH) return;
        // Gestapelte Agenten sind eine einzige Spalte, gleich breit heißt dort 50/50.
        if (agents.length === 1) return commands.executeCommand("workbench.action.evenEditorWidths");
        // Echte Pixel statt Anteile: Anteile unter dem Minimum gibt VS Code als Rest wieder der aktiven Gruppe.
        const total = columns.reduce((sum, group) => sum + group.size, 0);
        const size = Math.max(MIN_GROUP_WIDTH, Math.floor(total / 2 / agents.length));
        await commands.executeCommand("vscode.setEditorLayout", { orientation: 0,
            groups: [...agents.map((group) => ({ ...group, size })), { size: total - size * agents.length }] });
    }

    async function splitEditor(panel) {
        const focused = groups.all.find((group) => group.isActive)?.activeTab?.label;
        // Terminalgruppen sind gesperrt, eine neue Vorschau öffnet daneben eine eigene Gruppe. Die darf nicht als Agentengruppe zählen.
        await revealAll(panel, (entry) => reveal(entry, terminalGroups()[0].viewColumn, true, () => besideTerminal(entry)));
        const layout = await commands.executeCommand("vscode.getEditorLayout");
        setSplit({ layout });
        const arrange = (agents) => commands.executeCommand("vscode.setEditorLayout", { orientation: 0, groups: [...agents, { size: 0.5 }] });
        const nested = [{ groups: layout.groups, size: 0.5 }];
        if (layout.orientation === 0) {
            // Agenten nebeneinander bleiben nebeneinander. Eine eigene Ebene dafür würde VS Code wechselnd ausrichten, also stapeln.
            await arrange(layout.groups.map((group) => ({ ...group, size: 0.5 / layout.groups.length })));
            const sizes = (await commands.executeCommand("vscode.getEditorLayout")).groups.map((group) => group.size);
            // VS Code macht keine Gruppe schmaler als ihr Minimum. Bliebe der Vorschau deutlich weniger als die Hälfte, stehen sie untereinander.
            if (sizes.at(-1) < 0.45 * sizes.reduce((sum, size) => sum + size, 0)) {
                await arrange(nested);
                // Nach zwei Layouts hintereinander bleiben die Gruppen sonst an ihrer Mindestgröße hängen.
                await commands.executeCommand("workbench.action.evenEditorWidths");
            }
        } else {
            await arrange(nested);
        }
        await revealAll(panel, async (entry) => {
            await reveal(entry, countGroups(layout.groups) + 1, false, () => entry.active && !besideTerminal(entry));
            // Verschobene Webviews sind nicht mehr angeheftet, die nächste geöffnete Datei würde die Vorschau ersetzen.
            await commands.executeCommand("workbench.action.keepEditor");
        });
        if (selectedPanel !== panel) return;
        // Weitertippen im selben Agenten, aus dem Vollbild heraus im ersten. Terminal.show() aktiviert die Editorgruppe nicht.
        const agent = terminalGroups().find((group) => group.activeTab?.label === focused) || terminalGroups()[0];
        const name = GROUP_NAMES[agent?.viewColumn - 1];
        if (name) await commands.executeCommand(`workbench.action.focus${name}EditorGroup`);
        await keepSplit();
    }

    async function splitPanel() {
        setSplit({});
        // shortcut: bei mehreren Editorgruppen gilt die zuletzt genutzte Panelbreite, VS Code ändert dort nur die Breite der aktiven Gruppe.
        if (groups.all.length > 1) return commands.executeCommand("workbench.action.positionPanelLeft");
        const width = async () => (await commands.executeCommand("vscode.getEditorLayout")).groups[0].size;
        await commands.executeCommand("workbench.action.positionPanelBottom");
        await commands.executeCommand("vscode.setEditorLayout", { orientation: 0, groups: [{}] });
        const half = await width() / 2;
        await commands.executeCommand("workbench.action.positionPanelLeft");
        // VS Code kennt nur Schritte von 60 Pixeln.
        const steps = Math.round((await width() - half) / 60);
        for (let step = 0; step < Math.abs(steps); step++) {
            await commands.executeCommand(steps > 0 ? "workbench.action.decreaseViewWidth" : "workbench.action.increaseViewWidth");
        }
    }

    // Liefert den Tab, den die zurückkehrende Vorschau in der ersten Agentengruppe verdeckt.
    async function leaveSplit() {
        const previous = split;
        setSplit(undefined);
        if (previous && !previous.layout) await commands.executeCommand("workbench.action.positionPanelBottom");
        if (!previous?.layout) return;
        const home = terminalGroups()[0];
        const covered = home?.activeTab;
        const panel = selectedPanel;
        if (panel && home) await revealAll(panel, (entry) => reveal(entry, home.viewColumn, true, () => besideTerminal(entry)));
        const { orientation, groups: saved } = previous.layout;
        // Eine inzwischen geöffnete Datei liegt rechts, weil Terminalgruppen gesperrt sind, und bleibt als weitere Spalte.
        const extra = agentGroups().length - countGroups(saved);
        // Bei weniger Gruppen würde VS Code leere anlegen.
        if (extra === 0 || (extra > 0 && orientation === 0)) {
            await commands.executeCommand("vscode.setEditorLayout", { orientation, groups: [...saved, ...Array(extra).fill({})] });
        }
        return covered;
    }

    async function showAgents() {
        showing = false;
        updateButtons();
        const covered = await leaveSplit();
        const group = groups.all.find((entry) => entry.viewColumn === selectedPanel?.viewColumn);
        // Im Vorschau-Editor zuerst wieder das dort laufende Terminal anzeigen.
        const hidden = terminalIn([covered]);
        const terminal = hidden || terminalIn(group?.tabs || []) || terminalIn(groups.all.flatMap((entry) => entry.tabs)) ||
            vscode.window.activeTerminal || vscode.window.terminals[0];
        if (groups.all.length > 1) await commands.executeCommand("workbench.action.evenEditorWidths");
        if (terminal) terminal.show(Boolean(hidden));
        else if (selectedPanel?.active) await commands.executeCommand("workbench.action.openPreviousRecentlyUsedEditorInGroup");
    }

    async function showPreview(editAddress) {
        if (!panels.size) offeredUrls.clear();
        let url = selectedUrl;
        if (!editAddress && !url) {
            const [first] = await findServers();
            if (first) {
                url = sameServer(first) || first;
                offeredUrls.add(first);
            }
        }
        if (editAddress || !url) {
            const input = await vscode.window.showInputBox({
                prompt: "HTTP(S)-Adresse oder Localhost-Port der Vorschau",
                value: selectedUrl || configuredUrls.values().next().value || "http://localhost:5173",
                validateInput: (value) => previewAddress(value) ? undefined : "Bitte eine HTTP(S)-URL oder Portnummer angeben.",
            });
            if (input === undefined) return;
            url = previewAddress(input);
            if (!url) return;
        }
        await leaveSplit();
        if (selectedUrl !== url) mobile?.dispose();
        if (editAddress && selectedPanel && (url === selectedUrl || !(configuredUrls.has(selectedUrl) || offeredUrls.has(selectedUrl)))) {
            // Eine eigene Vorschau ersetzen; dieselbe Adresse erneut bestätigen lädt sie neu.
            const old = selectedPanel;
            selectedPanel = undefined;
            // Beim Neuladen derselben Adresse läuft die Handy-Freigabe weiter.
            if (url === selectedUrl && mobilePanel === old) mobilePanel = undefined;
            old.dispose();
        }
        selectedUrl = url;
        showing = true;
        updateButtons();
        const panel = panels.get(selectedUrl) || rememberTab(panels, selectedUrl, selectedPanel?.viewColumn);
        selectedPanel = panel;
        mobilePanel ??= panel;
        panels.forEach((entry, key) => track(key, entry));
        // Reset stellt auch eine manuell maximierte Gruppe wieder her. Maximiere erst nach dem Reveal.
        if (groups.all.length > 1) await commands.executeCommand("workbench.action.evenEditorWidths");
        if (splitMode() && terminalGroups().length) {
            await commands.executeCommand("workbench.action.closePanel");
            return splitEditor(panel);
        }
        await reveal(panel, panel.viewColumn, false, () => panel.active);
        if (selectedPanel !== panel) return;
        if (splitMode()) await splitPanel();
        else await commands.executeCommand("workbench.action.closePanel");
        if (groups.all.length > 1) {
            try {
                await commands.executeCommand("workbench.action.toggleMaximizeEditorGroup");
            } catch {
                // VS Code vor 1.84 kennt nur die erweiterte Editorgruppe.
                await commands.executeCommand("workbench.action.minimizeOtherEditors");
            }
        }
    }

    function reportError(error) {
        showing = false;
        updateButtons();
        vscode.window.showErrorMessage(`VibeCode: Vorschau konnte nicht umgeschaltet werden: ${error.message}`);
    }

    const run = async (action) => {
        if (switching) return;
        switching = true;
        try {
            await waitForTerminals();
            await action();
        } catch (error) {
            if (showing) await showAgents().catch(() => {});
            reportError(error);
        } finally {
            switching = false;
        }
        if (showing) void watchServers();
    };
    updateButtons();
    stopMobilePreview = () => {
        disposed = true;
        mobile?.dispose();
    };
    context.subscriptions.push(button, addressButton, phone, modeButton, { dispose: stopMobilePreview },
        commands.registerCommand(phone.command, manageMobile),
        commands.registerCommand(toggle, () => run(() => showing ? showAgents() : showPreview())),
        commands.registerCommand(changeAddress, () => run(() => showPreview(true))),
        commands.registerCommand(changeMode, () => run(async () => {
            await settings().update("previewMode", splitMode() ? "full" : "split", vscode.ConfigurationTarget.Global);
            updateButtons();
            if (showing) await showPreview();
        })),
        vscode.workspace.onDidChangeConfiguration(updateButtons));
    if (!vscode.workspace.isTrusted) context.subscriptions.push(vscode.workspace.onDidGrantWorkspaceTrust(updateButtons));
    void commands.executeCommand("setContext", "vibecodeWorkspace.previewAvailable", true);
    return { isShowing: () => showing, keepSplit: async () => switching ? undefined : keepSplit(), restoreLayout: () => showing ? undefined : leaveSplit(),
        uncoverTerminals: () => showing && !splitMode() ? run(showAgents) : undefined };
}

async function activate(context) {
    const restored = [...(vscode.window.terminals || [])];
    startWindowRegistry(context);
    startHeartbeat(context);                      // vor allem Warten (Vertrauensfrage, Terminals): jedes Fenster meldet sich sofort
    const urls = vscode.workspace.getConfiguration("vibecodeWorkspace").get("autoOpenUrls", []);
    const panels = new Map();
    for (const url of Array.isArray(urls) ? urls : []) {
        if (typeof url !== "string" || !url.trim()) continue;
        rememberTab(panels, url.trim());
    }
    const tabGroups = vscode.window.tabGroups;
    let activeGroup = tabGroups.all.find((group) => group.isActive);
    let gridTerminalNames = new Set();
    let starting;
    const preview = isVibeCodeWindow() ? registerPreviewSwitcher(context, panels, () => starting) : undefined;
    registerSettings(context, { layouts: TERMINAL_LAYOUTS, preview: Boolean(preview) });
    registerDictation(context, () => preview?.uncoverTerminals());
    const balanceGrid = async () => {
        if (preview?.isShowing()) {
            return preview.keepSplit().catch((error) => console.warn("VibeCode: Die 50/50-Ansicht konnte nicht wiederhergestellt werden.", error));
        }
        if (!gridTerminalNames.size || tabGroups.all.length < 2) return;
        const hasGridTerminal = tabGroups.all.some((group) => group.tabs.some((tab) =>
            tab.input instanceof vscode.TabInputTerminal &&
            (gridTerminalNames.has(tab.label) || gridTerminalNames.has(tab.label.replace(/ \(\d+\)$/, "")))));
        if (!hasGridTerminal) return;
        try {
            await vscode.commands.executeCommand("workbench.action.evenEditorWidths");
        } catch (error) {
            console.warn("VibeCode: Die Kachelgrößen konnten nicht ausgeglichen werden.", error);
        }
    };
    const startConfigured = async () => {
        try {
            const settings = vscode.workspace.getConfiguration("vibecodeWorkspace");
            const terminals = settings.get("autoStartTerminals", []);
            if (Array.isArray(terminals) && terminals.length) {
                const definitions = uniqueTerminals(terminals);
                const layout = settings.get("terminalLayout", "panel");
                const overrides = settings.get("terminalLocations", {});
                gridTerminalNames = new Set(definitions
                    .filter((definition) => terminalLayout(definition, layout, overrides) === "grid")
                    .map((definition) => definition.name));
                await vscode.commands.executeCommand("setContext", "vibecodeWorkspace.terminalGrid", gridTerminalNames.size > 0);
                await startTerminals(definitions, layout, overrides);
                await preview?.restoreLayout();
                await balanceGrid();
            } else {
                await startOrderedTasks();
            }
        } catch (error) {
            vscode.window.showErrorMessage(`VibeCode: Terminals konnten nicht gestartet werden: ${error.message}`);
        }
    };
    const start = () => starting ??= startConfigured().finally(() => { starting = undefined; });
    context.subscriptions.push(tabGroups.onDidChangeTabGroups(() => {
        const focused = tabGroups.all.find((group) => group.isActive);
        if (focused === activeGroup) return;
        activeGroup = focused;
        // VS Code expands a group when focus moves to it at its minimum size.
        // Restore the equal sizes without rebuilding groups or switching focus.
        if (!starting) return balanceGrid();
    }));
    context.subscriptions.push(vscode.commands.registerCommand("vibecodeWorkspace.togglePanel", async () => {
        await vscode.commands.executeCommand("workbench.action.togglePanel");
        await balanceGrid();
    }));
    const projectTerminals = (settings) => {
        const configured = settings.get("autoStartTerminals", []);
        return Array.isArray(configured) ? uniqueTerminals(configured).filter((definition) => definition.group) : [];
    };
    const applyOnNextStart = async (projects, message) => {
        await starting;
        if (vscode.workspace.isTrusted && projects.length && !projects.some((definition) => findTerminal(definition.name))) {
            await start();
        } else {
            vscode.window.showInformationMessage(message);
        }
    };
    context.subscriptions.push(vscode.commands.registerCommand("vibecodeWorkspace.chooseTerminalLayout", async () => {
        const settings = vscode.workspace.getConfiguration("vibecodeWorkspace");
        const current = settings.get("terminalLayout", "panel");
        const choice = await vscode.window.showQuickPick(TERMINAL_LAYOUTS.map((item) => ({
            ...item, description: item.value === current ? "Ausgewählt" : undefined,
        })), { placeHolder: "Layout für die VibeCode-Projektterminals wählen" });
        if (!choice) return;
        await settings.update("terminalLayout", choice.value, vscode.ConfigurationTarget.Global);
        await applyOnNextStart(projectTerminals(settings), `VibeCode: „${choice.label}“ gilt beim nächsten Start der Projektterminals.`);
    }));
    context.subscriptions.push(vscode.commands.registerCommand("vibecodeWorkspace.chooseTerminalLocations", async () => {
        const settings = vscode.workspace.getConfiguration("vibecodeWorkspace");
        const projects = projectTerminals(settings);
        if (!projects.length) {
            vscode.window.showInformationMessage("VibeCode: In diesem Workspace sind keine Projektterminals konfiguriert.");
            return;
        }
        const configurable = projects.filter((definition) => definition.placement === undefined);
        if (!configurable.length) {
            vscode.window.showInformationMessage("VibeCode: Die Öffnungsorte sind in den Projekt-Presets festgelegt.");
            return;
        }
        if (await chooseTerminalLocations(settings, configurable)) {
            await applyOnNextStart(projects, "VibeCode: Die Öffnungsorte gelten beim nächsten Start der Projektterminals.");
        }
    }));
    const startOnLoad = async () => {
        const configured = vscode.workspace.getConfiguration("vibecodeWorkspace").get("autoStartTerminals", []);
        // Nach Neuladen oder ⌘Q sind die Agenten schon da, dann gehören auch die übrigen Tabs zur laufenden Sitzung.
        const fresh = Array.isArray(configured) && configured.length && !uniqueTerminals(configured).some(({ name }) => findTerminal(name));
        await start();
        // Bei SSH laufen die Shells auf dem anderen Rechner, ps sieht sie hier nicht.
        if (!fresh || vscode.env?.remoteName) return;
        await closeLeftoverShells(restored).catch((error) => console.warn("VibeCode: Leere Terminal-Tabs blieben offen.", error));
    };
    if (vscode.workspace.isTrusted) await startOnLoad();
    else context.subscriptions.push(vscode.workspace.onDidGrantWorkspaceTrust(startOnLoad));
}

function deactivate() {
    stopMobilePreview();
    stopHeartbeat();
    stopWindowRegistry();
}

module.exports = { activate, deactivate };
