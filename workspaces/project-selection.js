ObjC.import("AppKit");

function readLines(path) {
    const value = $.NSString.stringWithContentsOfFileEncodingError(
        $(path), $.NSUTF8StringEncoding, null
    );
    if (!value) throw new Error(`Datei konnte nicht gelesen werden: ${path}`);
    return ObjC.unwrap(value).split(/\r?\n/).filter(Boolean);
}

// Fenster, die ein anderer eigener Mac gerade offen hat: eine Zeile "Bezeichnung<TAB>Projektname" je Projekt,
// gleiche Bezeichnungen gehören zu einem Fenster. Die Projekte müssen nicht in der Repository-Liste stehen (beim Quick-Öffnen
// eines Ordners zeigt sie nur dessen lokale Repositories); wer die Datei schreibt, nennt nur Projekte, die der Launcher kennt.
function readWindows(path) {
    const windows = new Map();
    for (const line of readLines(path)) {
        const [label, project] = line.split("\t");
        if (!label || !project) continue;
        if (!windows.has(label)) windows.set(label, []);
        windows.get(label).push(project);
    }
    return [...windows].map(([label, projects]) => ({ label, projects }));
}

function createProjectDialog(names, defaults, windows = []) {
    const width = 460;
    const rowHeight = 28;
    const headingHeight = 26;
    const headings = windows.length ? 2 : 0;
    const height = (names.length + windows.length) * rowHeight + headings * headingHeight;
    const list = $.NSView.alloc.initWithFrame($.NSMakeRect(0, 0, width, height));
    let top = height;                                     // Oberkante der nächsten Zeile (AppKit zählt von unten)
    const heading = (text) => {
        top -= headingHeight;
        const field = $.NSTextField.alloc.initWithFrame($.NSMakeRect(8, top + 2, width - 16, 20));
        field.stringValue = $(text);
        field.bezeled = false;
        field.drawsBackground = false;
        field.editable = false;
        field.selectable = false;
        field.font = $.NSFont.boldSystemFontOfSize(12);
        list.addSubview(field);
    };
    const box = (title, on, tip) => {
        top -= rowHeight;
        const checkbox = $.NSButton.alloc.initWithFrame($.NSMakeRect(8, top, width - 16, rowHeight));
        checkbox.setButtonType($.NSSwitchButton);
        checkbox.title = $(title);
        if (tip) checkbox.toolTip = $(tip);
        checkbox.state = on ? $.NSControlStateValueOn : $.NSControlStateValueOff;
        list.addSubview(checkbox);
        return checkbox;
    };
    if (windows.length) heading("Offen auf anderen Macs");
    const windowBoxes = windows.map((window) => box(window.label, false, window.projects.join(", ")));
    if (windows.length) heading("Repositories");
    const checkboxes = names.map((name) => box(name, defaults.includes(name)));

    const scroll = $.NSScrollView.alloc.initWithFrame(
        $.NSMakeRect(0, 0, width, Math.min(height, 336))
    );
    scroll.hasVerticalScroller = true;
    scroll.documentView = list;
    scroll.contentView.scrollToPoint($.NSMakePoint(0, Math.max(0, height - 336)));

    const alert = $.NSAlert.alloc.init;
    alert.messageText = $("Vibe Workspace");
    alert.informativeText = $("Welche Repositories sollen geöffnet werden? Klicke die gewünschten Projekte an. Mehrere Häkchen sind möglich. Lokale Repositories und Repositories auf eingerichteten SSH-Hosts werden bei jedem Start ergänzt. Weitere Ordner und Remote-Hosts kannst du im Workspace-Setup hinzufügen."
        + (windows.length ? " Oben stehen Fenster, die ein anderer deiner Macs gerade offen hat; ein Häkchen öffnet deren Repositories dort." : ""));
    alert.accessoryView = scroll;
    alert.addButtonWithTitle($("Öffnen"));
    alert.addButtonWithTitle($("Abbrechen"));
    return { alert, checkboxes, windowBoxes };
}

function run(argv) {
    const [namesFile, defaultsFile, windowsFile] = argv;
    const names = readLines(namesFile);
    const windows = windowsFile ? readWindows(windowsFile) : [];
    if (!names.length && !windows.length) return "";

    const { alert, checkboxes, windowBoxes } = createProjectDialog(names, readLines(defaultsFile), windows);
    const app = $.NSApplication.sharedApplication;
    app.setActivationPolicy($.NSApplicationActivationPolicyAccessory);
    app.activateIgnoringOtherApps(true);
    while (alert.runModal === $.NSAlertFirstButtonReturn) {
        // Erst die angekreuzten Repositories, dann die Projekte angekreuzter Fenster; jedes Projekt nur einmal.
        const selected = new Set(names.filter((_, index) => checkboxes[index].state === $.NSControlStateValueOn));
        windowBoxes.forEach((checkbox, index) => {
            if (checkbox.state === $.NSControlStateValueOn) windows[index].projects.forEach((project) => selected.add(project));
        });
        if (selected.size) return [...selected].join("\n");
        alert.informativeText = $("Wähle mindestens ein Projekt aus oder klicke auf Abbrechen.");
    }
    return "";
}
