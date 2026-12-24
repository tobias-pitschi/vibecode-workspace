// Run: node --test tests/sidebar-settings.test.js   (mocked `vscode`, a fake app instead of the real one)
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const file = path.join(__dirname, '../workspaces/vscode-extension/auto-open-tabs/sidebar-settings.js');
const ON = { wake: { enabled: true, text: 'Wachhalten AN' }, autoContinue: { enabled: false }, codexAutoResume: { enabled: true, weekly: false }, shareAll: false };

function sidebar({ state = ON, preview = true, settings = {}, installed = true, fail = {} } = {}) {
    const calls = [], errors = [], commands = {}, on = {};
    const listen = (name) => (listener) => { on[name] = listener; return { dispose() {} }; };
    let provider, redraws = 0;
    const view = { visible: true, onDidChangeCheckboxState: listen('checkbox'), onDidChangeVisibility: listen('visibility'), dispose() {} };
    const vscode = {
        EventEmitter: class { constructor() { this.event = () => {}; } fire() { redraws += 1; } dispose() {} },
        TreeItem: class { constructor(label, collapsibleState) { Object.assign(this, { label, collapsibleState }); } },
        TreeItemCollapsibleState: { Expanded: 2 }, TreeItemCheckboxState: { Unchecked: 0, Checked: 1 },
        ThemeIcon: class { constructor(id) { this.id = id; } },
        commands: { registerCommand: (id, handler) => { commands[id] = handler; return { dispose() {} }; } },
        workspace: { getConfiguration: () => ({ get: (key, fallback) => settings[key] ?? fallback }), onDidChangeConfiguration: listen('configuration') },
        window: {
            createTreeView: (id, options) => { assert.equal(id, 'vibecodeWorkspace.settings'); provider = options.treeDataProvider; return view; },
            withProgress: (_options, task) => task(), showErrorMessage: (text) => errors.push(text), onDidChangeWindowState: listen('focus'),
        },
    };
    const modules = {
        vscode, 'node:path': path,
        'node:fs': { readFileSync: () => { if (!installed) throw new Error('ENOENT'); return '/repo/App.command\n'; }, statSync: () => ({ isFile: () => true }) },
        'node:child_process': { execFile: (program, args, options, done) => {
            calls.push([program, ...args]);
            assert.deepEqual(Object.keys(options.env), ['HOME']);
            const reason = fail[args[2]];
            done(reason ? new Error('exit 1') : null, args[2] === 'show' ? JSON.stringify(state) : '', reason ? `Hinweis\n${reason}\n` : '');
        } },
    };
    const sandbox = { module: { exports: {} }, __dirname: '/ext', require: (name) => modules[name],
        process: { env: { HOME: '/h', ELECTRON_RUN_AS_NODE: '1', VSCODE_PID: '2' } } };
    vm.runInNewContext(fs.readFileSync(file, 'utf8'), sandbox);
    const layouts = [{ value: 'panel', label: 'Splits' }, { value: 'grid', label: 'Raster' }];
    sandbox.module.exports.registerSettings({ subscriptions: [] }, { layouts, preview });
    const rows = async (index) => [...await provider.getChildren((await provider.getChildren())[index])];
    return { calls, errors, commands, on, view, rows, redraws: () => redraws, state: (next) => { state = next; } };
}
const boxes = (rows) => rows.filter((row) => row.checkboxState !== undefined).map((row) => [row.setting, row.checkboxState]);

test('Dieser Mac: jeder Schalter der App als Kästchen, gelesen erst wenn der Bereich zu sehen ist', async () => {
    const bar = sidebar();
    assert.deepEqual(bar.calls, []);
    const rows = await bar.rows(0);
    assert.deepEqual(bar.calls, [['/bin/zsh', '/repo/App.command', 'settings', 'show']]);
    assert.deepEqual(boxes(rows), [['keep-awake', 1], ['auto-continue', 0], ['codex-auto-resume', 1], ['codex-auto-resume-weekly', 0], ['share-all', 0]]);
    assert.equal(rows.at(-1).command.command, 'vibecodeWorkspace.openApp');
});

test('was es auf dem Mac nicht gibt, fehlt; was nicht lesbar ist, ist kein Kästchen', async () => {
    const bar = sidebar({ state: { wake: null, autoContinue: { enabled: null, error: 'Claude Code: kaputt' }, codexAutoResume: { enabled: false, weekly: false }, shareAll: null } });
    const rows = await bar.rows(0);
    assert.deepEqual(boxes(rows), [['codex-auto-resume', 0]]);
    assert.deepEqual([rows[0].description, rows[0].iconPath.id], ['Claude Code: kaputt', 'warning']);
});

test('ein Klick ändert genau diesen Schalter und liest den wirklichen Stand neu, auch nach einem Fehler', async () => {
    const bar = sidebar({ fail: { 'auto-continue': 'settings.json ist ungültig' } });
    const [wake, claude] = await bar.rows(0);
    await bar.on.checkbox({ items: [[wake, 0]] });
    assert.deepEqual(bar.calls.at(-1), ['/bin/zsh', '/repo/App.command', 'settings', 'keep-awake', 'off']);
    await bar.on.checkbox({ items: [[claude, 1]] });
    assert.deepEqual([bar.calls.at(-1).slice(-2), bar.errors], [['auto-continue', 'on'], ['VibeCode: settings.json ist ungültig']]);
    assert.equal(bar.redraws(), 2);
    bar.state({ ...ON, shareAll: true });
    assert.deepEqual(boxes(await bar.rows(0)).at(-1), ['share-all', 1]);
});

test('zurück im Fenster wird neu gelesen, aber nur solange der Bereich zu sehen ist', async () => {
    const bar = sidebar();
    bar.on.focus({ focused: false });
    bar.view.visible = false;
    bar.on.focus({ focused: true });
    assert.equal(bar.redraws(), 0);
    bar.view.visible = true;
    bar.on.focus({ focused: true });
    assert.equal(bar.redraws(), 1);
});

test('VS Code: Layout und Vorschau zeigen den gewählten Wert; ohne Vorschau fehlt ihre Zeile', async () => {
    const rows = await sidebar({ settings: { terminalLayout: 'grid', previewMode: 'split' } }).rows(1);
    assert.deepEqual(rows.map((row) => [row.description, row.command.command.split('.')[1]]), [['Raster', 'chooseTerminalLayout'],
        ['', 'chooseTerminalLocations'], ['50/50 neben den Agenten', 'togglePreviewMode']]);
    assert.equal((await sidebar({ preview: false }).rows(1)).length, 2);
});

test('ohne gefundene App steht der Grund in der Liste, und Öffnen meldet ihn', async () => {
    const bar = sidebar({ installed: false });
    assert.match((await bar.rows(0))[0].description, /Starte einmal einen Workspace/);
    await bar.commands['vibecodeWorkspace.openApp']();
    assert.match(bar.errors[0], /nicht gefunden/);
    const found = sidebar();
    await found.commands['vibecodeWorkspace.openApp']();
    assert.deepEqual(found.calls, [['/usr/bin/open', '/repo/App.command']]);
});
