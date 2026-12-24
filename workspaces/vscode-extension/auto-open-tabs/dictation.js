// „Diktat“: ein Knopf und ein Kürzel (⌘⌥A) für jede CLI. Zuhören und eintippen kann VS Code selbst (Diktat im Terminal). Hier wird nur
// entschieden, in welches Terminal der Text gehört, und dass VS Code in der Sprache des Macs zuhört.
const vscode = require("vscode");
const { execFile } = require("node:child_process");

const COMMAND = "vibecodeWorkspace.dictate";
const CLIS = "claude|codex|agy|antigravity|gemini|opencode|copilot|cursor-agent|aider|goose|crush|qwen|kimi|droid|amp";
// Der Programmname, auch hinter einem Interpreter: „claude --flag“, „/pfad/bin/codex“, „node /pfad/gemini.js“.
const CLI_PROCESS = new RegExp(`^(?:\\S+ )?(?:\\S*/)?(?:${CLIS})(?:\\.\\w+)?(?: |$)`);
const CLI_NAME = new RegExp(`\\b(?:${CLIS}|local dev)\\b`, "i");

const run = (file, ...args) => new Promise((resolve, reject) => execFile(file, args, { maxBuffer: 2 ** 24 },
    (error, stdout) => error ? reject(error) : resolve(stdout)));

async function runningClis(terminals) {
    // Bei SSH laufen die Programme auf dem anderen Rechner. Dort zählt der Name nach dem Projekt: „projekt · Codex 2“.
    if (vscode.env.remoteName) return terminals.filter((terminal) => CLI_NAME.test(terminal.name.split(" · ").pop()));
    const parents = new Map();
    const found = [];
    for (const row of (await run("/bin/ps", "-xwwo", "pid=,ppid=,command=")).split("\n")) {
        const [, pid, parent, command] = row.match(/^\s*(\d+)\s+(\d+)\s+(.*)$/) || [];
        if (!pid) continue;
        parents.set(pid, parent);
        if (CLI_PROCESS.test(command)) found.push(pid);
    }
    const running = new Set();
    for (let pid of found) {
        for (; pid && !running.has(pid); pid = parents.get(pid)) running.add(pid);
    }
    // Ein Terminal, das nie startet, liefert auch nie eine Prozessnummer.
    const pids = await Promise.all(terminals.map((terminal) => Promise.race([terminal.processId,
        new Promise((resolve) => setTimeout(resolve, 500))])));
    return terminals.filter((_terminal, index) => running.has(String(pids[index])));
}

// „auto“ heißt in VS Code: die Sprache der Oberfläche. Wer sie auf Englisch hat und deutsch diktiert, bekäme englischen Unsinn.
async function listenInMacLanguage() {
    const settings = vscode.workspace.getConfiguration("agents.voice");
    const setting = settings.inspect("language");
    // Ältere VS-Code-Versionen kennen die Einstellung nicht, eine eigene Wahl bleibt.
    if (!setting?.defaultValue || setting.globalValue) return;
    const language = (await run("/usr/bin/defaults", "read", "-g", "AppleLanguages")).match(/[a-z]{2,3}/)?.[0];
    if (!language || language === vscode.env.language.split("-")[0]) return;
    await settings.update("language", language, vscode.ConfigurationTarget.Global);
    const name = new Intl.DisplayNames(["de"], { type: "language" }).of(language);
    vscode.window.showInformationMessage(`VibeCode: Diktiert wird in der Sprache des Macs (${name}). Ändern: Einstellung „agents.voice.language“.`);
}

function registerDictation(context, uncoverTerminals) {
    let recent = [];                              // zuletzt benutzte Terminals zuerst
    const chosen = new WeakSet();                 // hier wurde schon bewusst hineindiktiert, auch wenn die CLI unbekannt ist
    const remember = (terminal) => {
        if (terminal) recent = [terminal, ...recent.filter((other) => other !== terminal)];
    };
    remember(vscode.window.activeTerminal);

    async function findCli() {
        const open = vscode.window.terminals;
        const terminals = [...new Set([...recent, ...open])].filter((terminal) => open.includes(terminal));
        const running = await runningClis(terminals);
        return terminals.find((terminal) => chosen.has(terminal) || running.includes(terminal));
    }

    // inTerminal kommt vom Kürzel: Wer schon in einem Terminal tippt, meint genau dieses.
    async function dictate(inTerminal) {
        try {
            const terminal = inTerminal === true && vscode.window.activeTerminal || await findCli();
            if (!terminal) {
                vscode.window.showInformationMessage("VibeCode: In diesem Fenster läuft keine CLI wie Claude Code oder Codex.");
                return;
            }
            if (inTerminal) chosen.add(terminal);
            await listenInMacLanguage().catch((error) => console.warn("VibeCode: Die Diktatsprache blieb unverändert.", error));
            await uncoverTerminals();
            terminal.show();
            await vscode.commands.executeCommand("workbench.action.terminal.focus");
            // Läuft in diesem Terminal schon ein Diktat, beendet derselbe Befehl es und tippt den Text ein.
            await vscode.commands.executeCommand("workbench.action.terminal.startVoice");
        } catch (error) {
            vscode.window.showErrorMessage(`VibeCode: Das Diktat konnte nicht gestartet werden: ${error.message}`);
        }
    }

    const button = vscode.window.createStatusBarItem(COMMAND, vscode.StatusBarAlignment.Right, 91);
    button.name = "VibeCode Diktat";
    button.command = COMMAND;
    button.text = "$(mic) Diktat";
    button.tooltip = "In die zuletzt benutzte CLI diktieren, erneut drücken beendet die Aufnahme (⌘⌥A)";
    button.show();
    context.subscriptions.push(button, vscode.window.onDidChangeActiveTerminal(remember),
        vscode.commands.registerCommand(COMMAND, dictate));
}

module.exports = { registerDictation };
