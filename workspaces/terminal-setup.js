// macOS JXA: Dialoge und JSON-Speicherung der Terminals pro Repository.
ObjC.import("Foundation");

const TERMINAL_PLACEMENTS = ["panel", "tabs", "grid"];

function readText(path) {
    const value = $.NSString.stringWithContentsOfFileEncodingError(
        $(path), $.NSUTF8StringEncoding, null
    );
    if (!value) throw new Error(`Datei konnte nicht gelesen werden: ${path}`);
    return ObjC.unwrap(value);
}

function shellQuote(value) {
    return "'" + value.replace(/'/g, "'\\''") + "'";
}

// Local Dev: der Prompt ist „Anbieter Modell CLI“, drei Wörter ohne Leerzeichen und ohne Anführungszeichen. Der Befehl enthält keinen
// Pfad dieses Macs: der Starter ersetzt @LOCAL_DEV_SCRIPT@ und @REPOSITORY@ erst beim Start durch die echten Pfade.
const LOCAL_DEV_PART = /^[A-Za-z0-9][A-Za-z0-9._:\/@+-]{0,150}$/;
function localDevParts(prompt) {
    const parts = typeof prompt === "string" ? prompt.split(" ") : [];
    return parts.length === 3 && parts.every((part) => LOCAL_DEV_PART.test(part)) ? parts : null;
}

function terminalCommand(type, prompt, remote = false) {
    const shell = remote ? "bash" : "zsh";
    if (type === "Shell") return `exec ${shell} -l`;
    if (type === "Local Dev") {
        const parts = localDevParts(prompt);
        if (!parts) throw new Error("Local Dev braucht Anbieter, Modell und CLI.");
        return `LOCAL_DEV_PROVIDER=${shellQuote(parts[0])} LOCAL_DEV_MODEL=${shellQuote(parts[1])} ` +
            `LOCAL_DEV_FRAMEWORK=${shellQuote(parts[2])} LOCAL_DEV_REPOSITORY_PATH=@REPOSITORY@ exec /bin/zsh @LOCAL_DEV_SCRIPT@ start`;
    }
    if (type === "Eigener Befehl") return prompt;
    if (type === "Antigravity") {
        const argument = prompt ? ` --prompt-interactive ${shellQuote(prompt)}` : "";
        return `if command -v agy >/dev/null 2>&1; then exec agy --dangerously-skip-permissions${argument}; else echo 'Antigravity (agy) ist nicht installiert.'; exec ${shell} -l; fi`;
    }
    const executable = type === "Claude Code" ? "claude" : "codex";
    const flag = type === "Claude Code"
        ? "--dangerously-skip-permissions"
        : "--dangerously-bypass-approvals-and-sandbox";
    const account = type === "Codex 2" ? 'CODEX_HOME="$HOME/.codex-account2" '
        : type === "Codex" ? 'CODEX_HOME="$HOME/.codex" ' : "";
    const argument = prompt ? ` -- ${shellQuote(prompt)}` : "";
    return `if command -v ${executable} >/dev/null 2>&1; then ${account}exec ${executable} ${flag}${argument}; else echo '${type} ist nicht installiert.'; exec ${shell} -l; fi`;
}

function defaultTerminals(remote = false) {
    return [
        { name: "Frontend", type: "Eigener Befehl", prompt: "npm run dev", cwd: "frontend" },
        // --no-open verhindert, dass Storybook zusätzlich den Systembrowser öffnet.
        { name: "Storybook", type: "Eigener Befehl", prompt: "npm run storybook -- --no-open", cwd: "frontend" },
        { name: "Claude", type: "Claude Code", prompt: "", cwd: "" },
        { name: "Codex 1", type: "Codex", prompt: "", cwd: "" },
        { name: "Codex 2", type: "Codex 2", prompt: "", cwd: "" },
    ].map((terminal) => ({
        ...terminal, command: terminalCommand(terminal.type, terminal.prompt, remote),
    }));
}

function ask(app, text, defaultAnswer, title) {
    return app.displayDialog(text, {
        withTitle: title,
        defaultAnswer,
        buttons: ["Abbrechen", "Weiter"],
        defaultButton: "Weiter",
        cancelButton: "Abbrechen",
    }).textReturned;
}

function configureUrls(app, project, existing) {
    const title = `Browser-Tabs · ${project.name}`;
    const answer = ask(app,
        `Welche Browser-Tabs sollen beim Start von „${project.name}“ automatisch geöffnet werden?\n\nURLs mit Komma trennen (z. B. http://localhost:5173, http://localhost:6006). Leer lassen = keine Browser-Tabs.`,
        existing.join(", "), title);
    if (answer === undefined) return null;
    return answer.split(",")
        .map((url) => url.trim())
        .filter(Boolean);
}

// Version 1 speicherte pro Projekt direkt eine Terminal-Liste ohne Browser-Tabs.
// Ungültige Rohdaten werden unverändert durchgereicht, damit die anschließende
// Validierung sie erkennt, statt sie stillschweigend als leer zu behandeln.
function normalizeEntry(raw) {
    if (raw && typeof raw === "object" && !Array.isArray(raw)) {
        return { terminals: raw.terminals, urls: raw.urls === undefined ? [] : raw.urls };
    }
    return { terminals: raw, urls: [] };
}

function validateTerminals(terminals, projectName) {
    if (!Array.isArray(terminals) || terminals.some((entry) => !entry ||
        !["Shell", "Claude Code", "Codex", "Codex 2", "Antigravity", "Eigener Befehl", "Local Dev"].includes(entry.type) ||
        [entry.name, entry.prompt, entry.command, entry.cwd].some((value) => typeof value !== "string") ||
        (entry.type === "Local Dev" && !localDevParts(entry.prompt)) ||
        (entry.placement !== undefined && !TERMINAL_PLACEMENTS.includes(entry.placement)))) {
        throw new Error(`Ungültige Terminals für ${projectName}.`);
    }
}

function validateUrls(urls, projectName) {
    if (!Array.isArray(urls) || urls.some((url) => typeof url !== "string" || !url.trim())) {
        throw new Error(`Ungültige Browser-Tabs für ${projectName}.`);
    }
}

function normalizeHostDefaults(raw) {
    if (raw === undefined) return Object.create(null);
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Ungültige SSH-Host-Standards.");
    const hosts = Object.create(null);
    for (const [host, entry] of Object.entries(raw)) {
        if (!/^[a-zA-Z0-9_][a-zA-Z0-9_.@-]*$/.test(host) || !entry || typeof entry !== "object" || Array.isArray(entry)) {
            throw new Error("Ungültiger SSH-Host-Standard.");
        }
        const { terminals, urls } = normalizeEntry(entry);
        validateTerminals(terminals, host);
        validateUrls(urls, host);
        hosts[host] = { terminals, urls };
    }
    return hosts;
}

function configureProject(app, project, existing) {
    const title = `Terminals · ${project.name}`;
    const remoteHint = project.path.startsWith("vscode-remote://")
        ? "\n\nDiese Terminals starten auf dem SSH-Host. Agenten müssen dort installiert und angemeldet sein; Arbeitsverzeichnisse beziehen sich auf das Remote-Repository." : "";
    let count;
    while (true) {
        const answer = ask(app,
            `Wie viele Terminals sollen für „${project.name}“ geöffnet werden?\n\n0 = keine Terminals. Claude Code und Antigravity starten ohne Sicherheitsabfragen. Beide Codex-Profile starten mit vollem Zugriff ohne Sandbox und ohne Bestätigungsabfragen.${remoteHint}`,
            String(existing.length), title).trim();
        if (/^\d+$/.test(answer) && Number.isSafeInteger(Number(answer))) {
            count = Number(answer);
            break;
        }
        app.displayAlert("Bitte eine ganze Zahl ab 0 eingeben.");
    }

    const terminals = [];
    const types = ["Shell", "Claude Code", "Codex", "Codex 2", "Antigravity", "Eigener Befehl"];
    for (let index = 0; index < count; index += 1) {
        const previous = existing[index];
        const terminalTitle = `${project.name} · Terminal ${index + 1} von ${count}`;
        const chosen = app.chooseFromList(types, {
            withTitle: terminalTitle,
            withPrompt: "Was soll in diesem Terminal starten?",
            // Ein Local-Dev-Terminal aus dem Preset-Editor gibt es hier nicht zur Auswahl: dann beginnt der Assistent bei „Shell“.
            defaultItems: [previous && types.includes(previous.type) ? previous.type : "Shell"],
        });
        if (chosen === false) return null;
        const type = chosen[0];
        let prompt = previous && previous.type === type ? previous.prompt : "";
        if (type !== "Shell") {
            do {
                prompt = ask(app, type === "Eigener Befehl"
                    ? "Welcher Shell-Befehl soll ausgeführt werden? (z. B. npm run dev)"
                    : "Optionaler Startprompt / Aufgabe für den Agenten (leer = ohne vorgegebene Aufgabe starten):",
                prompt, terminalTitle);
            } while (type === "Eigener Befehl" && !prompt.trim());
        } else {
            prompt = "";
        }
        const defaultName = previous && previous.type === type ? previous.name : type;
        const name = ask(app, "Name dieses Terminals:", defaultName, terminalTitle).trim() || type;
        let cwd;
        do {
            cwd = ask(app,
                "Arbeitsverzeichnis relativ zum Repository (leer = Repository-Ordner):",
                previous ? previous.cwd : "", terminalTitle).trim();
            if (cwd.startsWith("/") || cwd.startsWith("~") || cwd.split("/").includes("..")) {
                app.displayAlert("Bitte einen relativen Unterordner ohne '..' angeben.");
                cwd = null;
            }
        } while (cwd === null);
        terminals.push({ name, type, prompt, command: terminalCommand(type, prompt, project.path.startsWith("vscode-remote://")),
            cwd, placement: previous?.placement });
    }
    return terminals;
}

function run(argv) {
    const [projectsFile, savedFile, outputFile] = argv;
    const app = Application.currentApplication();
    app.includeStandardAdditions = true;
    const projects = readText(projectsFile).split(/\r?\n/).filter(Boolean).map((line) => {
        const separator = line.indexOf("\t");
        return { name: line.slice(0, separator), path: line.slice(separator + 1) };
    });
    let saved = { version: 2, projects: {} };
    if ($.NSFileManager.defaultManager.fileExistsAtPath($(savedFile))) {
        saved = JSON.parse(readText(savedFile));
        if (!saved || ![1, 2].includes(saved.version) || !saved.projects || typeof saved.projects !== "object" || Array.isArray(saved.projects)) {
            throw new Error("Ungültige Terminal-Konfiguration. Die vorhandene Datei wurde nicht verändert.");
        }
    }
    // Der allgemeine Standard (Fenster: Presets pro Repository) bleibt beim Neuschreiben erhalten
    // und ist der Ausgangspunkt für Repositories ohne eigene Auswahl.
    let general = null;
    if (saved.default !== undefined) {
        if (!saved.default || typeof saved.default !== "object" || Array.isArray(saved.default)) {
            throw new Error("Ungültiger allgemeiner Standard. Die vorhandene Datei wurde nicht verändert.");
        }
        const { terminals, urls } = normalizeEntry(saved.default);
        validateTerminals(terminals, "den allgemeinen Standard");
        validateUrls(urls, "den allgemeinen Standard");
        general = { terminals, urls };
    }
    const hostDefaults = normalizeHostDefaults(saved.hostDefaults);
    const result = { version: 2, ...(general ? { default: general } : {}),
        ...(Object.keys(hostDefaults).length ? { hostDefaults } : {}), projects: {} };
    for (const project of projects) {
        if (Object.prototype.hasOwnProperty.call(saved.projects, project.path)) {
            const { terminals, urls } = normalizeEntry(saved.projects[project.path]);
            validateTerminals(terminals, project.name);
            validateUrls(urls, project.name);
            result.projects[project.path] = { terminals, urls };
        }
    }

    try {
        const selected = app.chooseFromList(projects.map((project) => project.name), {
            withTitle: "VibeCode Workspace Setup",
            withPrompt: "Für welche Repositories möchtest du Anzahl und Inhalt der Terminals sowie die automatisch geöffneten Browser-Tabs festlegen? Mehrfachauswahl mit ⌘. Nicht ausgewählte Ordner behalten ihre bisherige Konfiguration, den SSH-Host-Standard oder den allgemeinen Standard (sonst die fünf Standard-Terminals). Bei USE_PROJECT_TERMINALS=false in config.local.zsh gelten die globalen Terminals; die Browser-Tabs bleiben projektspezifisch.",
            defaultItems: [],
            multipleSelectionsAllowed: true,
        });
        if (selected === false) return "cancelled";
        for (const project of projects) {
            if (!selected.includes(project.name)) continue;
            const host = /^vscode-remote:\/\/ssh-remote\+([^/]+)\//.exec(project.path)?.[1];
            const existing = result.projects[project.path] || (host && hostDefaults[host]) || general || { terminals: defaultTerminals(project.path.startsWith("vscode-remote://")), urls: [] };
            const terminals = configureProject(app, project, existing.terminals);
            if (terminals === null) return "cancelled";
            const urls = configureUrls(app, project, existing.urls);
            if (urls === null) return "cancelled";
            result.projects[project.path] = { terminals, urls };
        }
    } catch (error) {
        if (error.errorNumber === -128) return "cancelled";
        throw error;
    }

    const written = $(JSON.stringify(result, null, 2) + "\n").writeToFileAtomicallyEncodingError(
        $(outputFile), true, $.NSUTF8StringEncoding, null
    );
    if (!written) throw new Error(`Terminal-Konfiguration konnte nicht geschrieben werden: ${outputFile}`);
    return "saved";
}
