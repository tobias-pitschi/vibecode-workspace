// „Local Dev in einem offenen Fenster“: Fenster-Meldung und Auftragsannahme der Erweiterung (nur synthetische Pfade, ein Wegwerf-Ordner).
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname,
    '../workspaces/vscode-extension/auto-open-tabs/extension.js'), 'utf8');

const vibe = { scheme: 'file', fsPath: '/Users/example/.vibe-workspaces/Vibe-Session.code-workspace', path: '/Users/example/.vibe-workspaces/Vibe-Session.code-workspace' };

async function openWindow({ workspaceFile = vibe, remote = false, trusted = true, existing = [] } = {}) {
    const base = fs.mkdtempSync(path.join(os.tmpdir(), 'vibecode-window-'));
    const windows = path.join(base, 'windows');
    const repository = path.join(base, 'example-api');
    const script = path.join(base, 'local-dev', 'launcher.zsh');
    fs.mkdirSync(repository);
    fs.mkdirSync(path.dirname(script));
    fs.writeFileSync(script, '#!/bin/zsh\n');
    const timers = [];
    const created = [];
    const shown = [];
    const terminals = existing.map((name) => ({ name, show: () => shown.push(name) }));
    const vscode = {
        commands: { registerCommand: () => ({ dispose() {} }), executeCommand: async () => {} },
        TerminalLocation: { Panel: 1 },
        ThemeColor: class { constructor(id) { this.id = id; } },
        ThemeIcon: class { constructor(id, color) { this.id = id; this.color = color; } },
        StatusBarAlignment: { Right: 2 },
        Uri: { parse: (value) => ({ toString: () => value }) },
        ViewColumn: { Active: 1 },
        env: { remoteName: remote ? 'ssh-remote' : undefined, appRoot: '/Applications/Example Code.app/Contents/Resources/app' },
        workspace: {
            isTrusted: trusted, workspaceFile, name: 'Vibe-Session (Workspace)',
            workspaceFolders: [{ uri: { fsPath: repository } }, { uri: { fsPath: '/Users/example/other' } }],
            getConfiguration: () => ({ get: (_key, fallback) => fallback }),
            onDidGrantWorkspaceTrust: () => ({ dispose() {} }),
        },
        window: {
            createStatusBarItem: () => ({ show() {}, hide() {}, dispose() {} }),
            tabGroups: { all: [], onDidChangeTabGroups: () => ({ dispose() {} }) },
            terminals,
            createTerminal: (options) => {
                created.push(options);
                const terminal = { name: options.name, processId: Promise.resolve(123), show: () => shown.push(options.name) };
                terminals.push(terminal);
                return terminal;
            },
            showWarningMessage() {}, showErrorMessage() {},
        },
        tasks: { fetchTasks: async () => [] },
    };
    const modules = { vscode, 'node:fs': fs, 'node:os': os, 'node:path': path, 'node:http': {}, 'node:https': {} };
    const sandbox = {
        module: { exports: {} }, URL, setTimeout, clearTimeout,
        setInterval: (callback, ms) => { timers.push({ callback, ms, cleared: false }); return timers.length - 1; },
        clearInterval: (id) => { if (timers[id]) timers[id].cleared = true; },
        process: { pid: 4343, env: { VIBECODE_WINDOWS_DIR: windows, VIBECODE_REMOTE_DIR: path.join(base, 'remote') } },
        require: (name) => modules[name],
    };
    vm.runInNewContext(source, sandbox);
    const context = { subscriptions: [] };
    await sandbox.module.exports.activate(context);
    const registry = timers.find((timer) => timer.ms === 1000);
    return {
        base, windows, repository, script, created, shown, timers, registry, context, exports: sandbox.module.exports,
        entry: path.join(windows, '4343.json'), request: path.join(windows, '4343.request.json'), result: path.join(windows, '4343.result.json'),
        send: (extra = {}) => fs.writeFileSync(path.join(windows, '4343.request.json'), JSON.stringify({
            id: 'r1', at: Date.now(), provider: 'ollama', model: 'example-model', framework: 'opencode', repository, script, ...extra })),
        answer: async () => {
            registry.callback();
            await new Promise((resolve) => setImmediate(resolve));
            await new Promise((resolve) => setImmediate(resolve));
        },
        read: () => JSON.parse(fs.readFileSync(path.join(windows, '4343.result.json'), 'utf8')),
    };
}

test('ein lokales VibeCode-Fenster meldet Name, Ordner, Workspace-Datei und App und zieht beim Schließen zurück', async () => {
    const window = await openWindow();
    const entry = JSON.parse(fs.readFileSync(window.entry, 'utf8'));
    assert.equal(entry.pid, 4343);
    assert.deepEqual(entry.folders, [window.repository, '/Users/example/other']);
    assert.equal(entry.workspaceFile, vibe.fsPath);
    assert.equal(entry.app, '/Applications/Example Code.app');
    assert.equal(fs.statSync(window.windows).mode & 0o077, 0, 'der Ordner ist nur für den Benutzer');
    assert.equal(fs.statSync(window.entry).mode & 0o077, 0);
    window.context.subscriptions.forEach((subscription) => subscription.dispose());
    assert.equal(fs.existsSync(window.entry), false);
    window.exports.deactivate();                                            // zweimal ist harmlos
});

test('SSH-Fenster und fremde Fenster melden sich nicht für Local Dev', async () => {
    for (const options of [{ remote: true }, { workspaceFile: null },
        { workspaceFile: { scheme: 'file', path: '/Users/example/app.code-workspace', fsPath: '/Users/example/app.code-workspace' } }]) {
        const window = await openWindow(options);
        assert.equal(fs.existsSync(window.entry), false, JSON.stringify(options));
        assert.equal(window.registry, undefined);
    }
});

test('ein gültiger Auftrag legt genau ein Terminal an und wird beantwortet', async () => {
    const window = await openWindow();
    window.send();
    await window.answer();
    assert.deepEqual(window.read(), { id: 'r1', outcome: 'started', message: '' });
    assert.equal(window.created.length, 1);
    const [terminal] = window.created;
    assert.equal(terminal.name, 'example-api · Local Dev');
    assert.equal(terminal.cwd, window.repository);
    assert.deepEqual(JSON.parse(JSON.stringify(terminal.env)), {
        LOCAL_DEV_PROVIDER: 'ollama', LOCAL_DEV_MODEL: 'example-model', LOCAL_DEV_FRAMEWORK: 'opencode', LOCAL_DEV_REPOSITORY_PATH: window.repository });
    assert.ok(terminal.shellArgs.join(' ').includes(`'/bin/zsh' '${window.script}' 'start'`), terminal.shellArgs.join(' '));
    assert.equal(fs.existsSync(window.request), false, 'der Auftrag ist verbraucht');
    assert.equal(fs.readdirSync(window.windows).some((name) => name.includes('.taken')), false);
    await window.answer();                                                  // ohne neuen Auftrag passiert nichts mehr
    assert.equal(window.created.length, 1);
});

test('läuft Local Dev im Fenster schon, wird nur das Terminal gezeigt', async () => {
    const window = await openWindow({ existing: ['example-api · Local Dev (2)'] });
    window.send();
    await window.answer();
    assert.equal(window.read().outcome, 'running');
    assert.equal(window.created.length, 0);
    assert.deepEqual(window.shown, ['example-api · Local Dev (2)']);
});

test('unvollständige, alte und manipulierte Aufträge starten nichts und werden mit einem Fehler beantwortet', async () => {
    const bad = (outside) => path.join(outside, 'local-dev', 'other.zsh');
    const cases = {
        'ohne Modell': { model: '' },
        'Steuerzeichen': { framework: 'opencode\nrm -rf' },
        'zu alt': { at: Date.now() - 60000 },
        'ohne Zeit': { at: undefined },
        'relatives Repository': { repository: 'example-api' },
        'fehlender Ordner': { repository: '/nonexistent/example-api' },
        'fremdes Skript': { script: '/bin/ls' },
        'falscher Skriptname': { script: 'OUTSIDE' },
    };
    for (const [label, extra] of Object.entries(cases)) {
        const window = await openWindow();
        if (extra.script === 'OUTSIDE') {
            fs.writeFileSync(bad(window.base), '#!/bin/zsh\n');
            extra.script = bad(window.base);
        }
        window.send(extra);
        await window.answer();
        assert.equal(window.created.length, 0, label);
        assert.equal(window.read().outcome, 'error', label);
    }
});

test('ein unlesbarer Auftrag wird verworfen und ein nicht vertrauenswürdiges Fenster startet nichts', async () => {
    const window = await openWindow();
    fs.writeFileSync(window.request, 'kein json');
    await window.answer();
    assert.equal(window.created.length, 0);
    assert.equal(window.read().outcome, 'error');
    assert.equal(fs.existsSync(window.request), false);
    const untrusted = await openWindow({ trusted: false });
    untrusted.send();
    await untrusted.answer();
    assert.equal(untrusted.read().outcome, 'untrusted');
    assert.equal(untrusted.created.length, 0);
});

test('hat der Absender den Auftrag schon zurückgezogen, startet das Fenster nichts', async () => {
    const window = await openWindow();
    window.send();
    fs.renameSync(window.request, path.join(window.windows, '4343.request.json.cancelled'));
    await window.answer();
    assert.equal(window.created.length, 0);
    assert.equal(fs.existsSync(window.result), false);
});
