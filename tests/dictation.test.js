// Run: node --test tests/dictation.test.js   (mocked `vscode`, synthetic process lists, no microphone)
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const folder = path.join(__dirname, '../workspaces/vscode-extension/auto-open-tabs');
const source = fs.readFileSync(path.join(folder, 'dictation.js'), 'utf8');
const START = 'workbench.action.terminal.startVoice';
const PROCESSES = `  10     1 /Applications/Editor.app/Contents/MacOS/Editor
  20    10 /bin/zsh -l -c npm run dev
  21    20 node /Users/example/claude-tools/node_modules/.bin/vite
  30    10 /bin/zsh -l -c if command -v claude; then exec claude; fi
  31    30 claude --dangerously-skip-permissions
  40    10 /bin/zsh -l
  41    40 node /opt/homebrew/bin/gemini
  50    10 /bin/zsh -l
  60     1 /Users/example/.codex/bin/codex app-server
`;

function dictation({ names, active, processes = PROCESSES, remoteName, ui = 'en', mac = '(\n    "de-DE",\n    "en-DE"\n)\n',
    language = { defaultValue: 'auto' }, fail } = {}) {
    const actions = [], messages = [], errors = [], updates = [], programs = [];
    let activate, dictate;
    // Ein Terminal ohne Prozessnummer hängt beim Start und darf die Suche nicht aufhalten.
    const terminals = Object.entries(names).map(([name, pid]) => ({ name, processId: pid ? Promise.resolve(pid) : new Promise(() => {}),
        show: () => { actions.push(name); window.activeTerminal = terminals.find((entry) => entry.name === name); } }));
    const window = {
        terminals, activeTerminal: terminals.find(({ name }) => name === active),
        createStatusBarItem: () => ({ show() {}, dispose() {} }),
        onDidChangeActiveTerminal: (listener) => { activate = listener; return { dispose() {} }; },
        showInformationMessage: (text) => messages.push(text), showErrorMessage: (text) => errors.push(text),
    };
    const vscode = {
        window, env: { remoteName, language: ui }, StatusBarAlignment: { Right: 2 }, ConfigurationTarget: { Global: 1 },
        workspace: { getConfiguration: (section) => ({
            inspect: (key) => { assert.equal(`${section}.${key}`, 'agents.voice.language'); return language; },
            update: async (_key, value, target) => { assert.equal(target, 1); language = { ...language, globalValue: value }; updates.push(value); },
        }) },
        commands: {
            registerCommand: (id, handler) => { assert.equal(id, 'vibecodeWorkspace.dictate'); dictate = handler; return { dispose() {} }; },
            executeCommand: async (id) => { if (id === fail) throw new Error('command not found'); actions.push(id); },
        },
    };
    const sandbox = { module: { exports: {} }, console, Intl, setTimeout: (callback) => setTimeout(callback, 0),
        require: (name) => name === 'vscode' ? vscode : { execFile: (file, _args, _options, done) => {
            programs.push(path.basename(file));
            done(null, file === '/bin/ps' ? processes : mac);
        } } };
    vm.runInNewContext(source, sandbox);
    sandbox.module.exports.registerDictation({ subscriptions: [] }, async () => { actions.push('uncover'); });
    return { actions, messages, errors, updates, programs, terminals, window,
        use: (name) => activate(window.activeTerminal = terminals.find((entry) => entry.name === name)),
        press: async (inTerminal) => { actions.length = 0; await dictate(inTerminal); return actions; } };
}
const LOCAL = { 'app · Frontend': 20, 'app · Agent': 30, 'zsh': 40, 'leer': 50 };
const into = (name) => ['uncover', name, 'workbench.action.terminal.focus', START];

test('von überall: die zuletzt benutzte CLI wird am laufenden Programm erkannt, nie Dev-Server oder leere Shell', async () => {
    const app = dictation({ names: { ...LOCAL, 'startet noch': undefined }, active: 'app · Frontend' });
    assert.deepEqual(await app.press(), into('app · Agent'));
    app.use('zsh');
    app.use('leer');
    assert.deepEqual(await app.press(), into('zsh'), 'gemini runs behind node in a hand-opened terminal');
    app.window.terminals = app.terminals.filter(({ name }) => name !== 'zsh');
    assert.deepEqual(await app.press(), into('app · Agent'), 'a closed terminal is never chosen');
});

test('im Terminal gilt genau dieses, auch eine unbekannte CLI, und von außen beendet der Knopf dasselbe Diktat', async () => {
    const app = dictation({ names: LOCAL, active: 'leer' });
    assert.deepEqual(await app.press(true), into('leer'));
    assert.deepEqual(app.programs, ['defaults'], 'no process search while a terminal has the focus');
    assert.deepEqual(await app.press(), into('leer'));
});

test('SSH-Fenster: die Programme laufen woanders, der Terminalname nach dem Projekt entscheidet', async () => {
    const app = dictation({ names: { 'claude-tools · Frontend': 1, 'claude-tools · Codex 2': 2 }, remoteName: 'ssh-remote', active: 'claude-tools · Frontend' });
    assert.deepEqual(await app.press(), into('claude-tools · Codex 2'));
    assert.ok(!app.programs.includes('ps'));
});

test('ohne CLI bleibt alles, wie es ist, und ein fehlender Diktatbefehl wird gemeldet', async () => {
    const none = dictation({ names: { 'app · Frontend': 20 }, active: 'app · Frontend' });
    assert.deepEqual(await none.press(), []);
    assert.match(none.messages[0], /keine CLI/);
    const old = dictation({ names: LOCAL, fail: START });
    await old.press();
    assert.match(old.errors[0], /command not found/);
});

test('Diktatsprache: einmal vom Mac übernommen, eine eigene Wahl und gleiche Sprachen bleiben unberührt', async () => {
    const app = dictation({ names: LOCAL });
    await app.press();
    await app.press();
    assert.deepEqual(app.updates, ['de']);
    assert.equal(app.messages.length, 1);
    assert.match(app.messages[0], /Deutsch/);
    // Zuletzt ein älteres VS Code, das die Einstellung nicht kennt.
    for (const options of [{ language: { defaultValue: 'auto', globalValue: 'auto' } }, { ui: 'de' }, { language: {} }]) {
        const kept = dictation({ names: LOCAL, ...options });
        assert.deepEqual(await kept.press(), into('app · Agent'));
        assert.deepEqual([kept.updates, kept.messages], [[], []]);
    }
});

test('ein Kürzel überall: im Terminal mit Hinweis auf den Fokus, sonst ohne', () => {
    const { keybindings } = JSON.parse(fs.readFileSync(path.join(folder, 'package.json'), 'utf8')).contributes;
    const keys = keybindings.filter(({ mac }) => mac === 'cmd+alt+a');
    assert.deepEqual(keys.map(({ when }) => when).sort(), ['!terminalFocus', 'terminalFocus']);
    const inside = keys.find(({ when }) => when === 'terminalFocus');
    assert.deepEqual([inside.command, inside.args.commands], ['runCommands', [{ command: 'vibecodeWorkspace.dictate', args: true }]]);
});
