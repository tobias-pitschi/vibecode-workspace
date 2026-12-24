// Merkt sich, auf welchem Schreibtisch und wo die Fenster einer App liegen, und öffnet sie dort wieder.
//   osascript -l JavaScript app-windows.js snapshot APP                      JSON der Fenster
//   osascript -l JavaScript app-windows.js open APP JSON OPEN-BEFEHL ARG…    führt den Befehl auf dem gemerkten Schreibtisch aus
// macOS lässt fremde Fenster nicht auf andere Schreibtische schieben. Ein eigenes Fenster schon: es zu aktivieren wechselt den
// Schreibtisch, und eine App öffnet ihre Fenster auf dem gerade aktiven. Danach geht es zurück.
ObjC.import("Cocoa");
ObjC.import("CoreGraphics");
ObjC.import("ApplicationServices");
ObjC.bindFunction("SLSMainConnectionID", ["int", []]);
ObjC.bindFunction("SLSGetActiveSpace", ["unsigned long", ["int"]]);
ObjC.bindFunction("SLSMoveWindowsToManagedSpace", ["void", ["int", "id", "unsigned long"]]);
ObjC.bindFunction("SLSCopySpacesForWindows", ["id", ["int", "int", "id"]]);
ObjC.bindFunction("SLSCopyManagedDisplaySpaces", ["id", ["int"]]);

const pause = (seconds) => $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(seconds));
const spacesOf = (number) => ObjC.deepUnwrap($.SLSCopySpacesForWindows($.SLSMainConnectionID(), 7, $([number]))) || [];
const activeSpace = () => Number($.SLSGetActiveSpace($.SLSMainConnectionID()));

// Nur normale Schreibtische (type 0): in einem Vollbild lässt sich keine andere App öffnen.
function desktops() {
    return [].concat(...ObjC.deepUnwrap($.SLSCopyManagedDisplaySpaces($.SLSMainConnectionID())).map((display) => display.Spaces))
        .filter((space) => space.type === 0).map((space) => ({ id: space.id64, uuid: space.uuid || "" }));
}

function processIds(name) {
    const apps = $.NSWorkspace.sharedWorkspace.runningApplications, found = [];
    for (let i = 0; i < Number(apps.count); i++) {
        const app = apps.objectAtIndex(i);
        if (ObjC.unwrap(app.bundleURL.lastPathComponent) === `${name}.app`) found.push(Number(app.processIdentifier));
    }
    return found;
}

// Die größten zuerst. `desktop` fehlt bei Vollbild und bei Fenstern, die auf allen Schreibtischen liegen.
function windowsOf(name) {
    const pids = processIds(name), known = desktops();
    return ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionAll, 0)))
        .filter((win) => pids.includes(win.kCGWindowOwnerPID) && win.kCGWindowLayer === 0 && win.kCGWindowBounds.Width > 100 && win.kCGWindowBounds.Height > 100)
        .map((win) => {
            const spaces = spacesOf(win.kCGWindowNumber), box = win.kCGWindowBounds;
            const desktop = spaces.length === 1 && known.find((space) => space.id === spaces[0]);
            return { onScreen: spaces.length > 0, desktop: desktop ? desktop.uuid : null, bounds: [box.X, box.Y, box.Width, box.Height] };
        })
        .filter((win) => win.onScreen)
        .sort((a, b) => b.bounds[2] * b.bounds[3] - a.bounds[2] * a.bounds[3])
        .map(({ desktop, bounds }) => ({ desktop, bounds }));
}

function helperWindow(space) {
    const win = $.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer($.NSMakeRect(0, 0, 1, 1), 0, 2, false);
    win.releasedWhenClosed = false;
    win.orderFrontRegardless;
    pause(0.2);
    $.SLSMoveWindowsToManagedSpace($.SLSMainConnectionID(), $([Number(win.windowNumber)]), space);
    return win;
}

function switchTo(win, space) {
    $.NSApplication.sharedApplication.activateIgnoringOtherApps(true);
    win.makeKeyAndOrderFront(null);
    for (let i = 0; i < 15 && activeSpace() !== space; i++) pause(0.2);
    pause(0.5);                                             // die Animation
    return activeSpace() === space;
}

const samePlace = (a, b) => a.every((value, index) => Math.abs(value - b[index]) <= 4);

// true, wenn alle Fenster dieses Schreibtischs wieder liegen wie vorher.
function place(name, wanted) {
    const wrong = () => {
        const now = windowsOf(name);
        return wanted.some((win) => !now.some((other) => samePlace(win.bounds, other.bounds)));
    };
    if (!wrong()) return true;
    if (!$.AXIsProcessTrusted()) return false;              // ohne Freigabe „Bedienungshilfen“ darf niemand fremde Fenster bewegen
    const area = (win) => win.size()[0] * win.size()[1];
    const open = Application("System Events").processes.whose({ unixId: processIds(name)[0] })[0].windows().sort((a, b) => area(b) - area(a));
    wanted.slice(0, open.length).forEach((win, index) => {
        open[index].position = win.bounds.slice(0, 2);
        open[index].size = win.bounds.slice(2);
    });
    pause(0.3);
    return !wrong();
}

function launch(command) {
    const task = $.NSTask.alloc.init;
    task.launchPath = command[0];
    task.arguments = $(command.slice(1));
    task.launch;
    task.waitUntilExit;
    return Number(task.terminationStatus) === 0;
}

function open(name, windows, command) {
    const first = windows.find((win) => win.desktop !== null);
    const target = first && desktops().find((space) => space.uuid === first.desktop);
    if (!target) return launch(command) ? "opened" : "failed";
    $.NSApplication.sharedApplication.setActivationPolicy($.NSApplicationActivationPolicyAccessory);
    const home = activeSpace(), front = $.NSWorkspace.sharedWorkspace.frontmostApplication, away = home !== target.id;
    const back = away && helperWindow(home), there = away && helperWindow(target.id);
    try {
        const arrived = !away || switchTo(there, target.id);
        if (!launch(command)) return "failed";
        for (let i = 0; i < 40 && !windowsOf(name).length; i++) pause(0.5);
        pause(1);                                           // manche Apps setzen ihre Fenstergröße erst nach dem Erscheinen
        const wanted = windows.filter((win) => win.desktop === first.desktop);
        let placed = false;
        try { placed = place(name, wanted); } catch (error) { /* geöffnet ist sie trotzdem */ }
        return !arrived ? "wrong-desktop" : placed ? "opened" : "wrong-position";
    } finally {
        if (away) {
            switchTo(back, home);
            front.activateWithOptions($.NSApplicationActivateIgnoringOtherApps);
            pause(0.3);
        }
    }
}

function run([command, name, windows, ...rest]) {
    return command === "open" ? open(name, JSON.parse(windows), rest) : JSON.stringify(windowsOf(name));
}
