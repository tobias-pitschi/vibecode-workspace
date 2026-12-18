const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');

const source = fs.readFileSync(path.join(__dirname,
    '../workspaces/vscode-extension/auto-open-tabs/extension.js'), 'utf8');

async function preview({ remote = true, urls, forwardError, responseDelay = 0, dispose = false }) {
    const panels = [], forwarded = [], requested = [];
    const vscode = {
        commands: { registerCommand: () => ({ dispose() {} }) },
        Uri: { parse: value => ({ toString: () => value }) },
        ViewColumn: { Active: 1 },
        env: { remoteName: remote ? 'ssh-remote' : undefined, asExternalUri: async uri => {
            forwarded.push(uri.toString());
            if (forwardError) throw new Error('Connection failed');
            return { toString: () => uri.toString().replace('localhost:5173', '127.0.0.1:55173') };
        } },
        workspace: {
            isTrusted: true,
            getConfiguration: () => ({ get: key => key === 'autoOpenUrls' ? urls : [] }),
        },
        window: {
            tabGroups: { all: [], onDidChangeTabGroups: () => ({ dispose() {} }) },
            createWebviewPanel: (_id, _title, _column, options) => {
                const listeners = [];
                const panel = { webview: { html: '' }, options, onDidDispose: listener => listeners.push(listener),
                    dispose: () => listeners.forEach(listener => listener()) };
                panels.push(panel);
                return panel;
            },
            showErrorMessage: message => assert.fail(message),
        },
        tasks: { fetchTasks: async () => [] },
    };
    const client = { get: (url, _options, callback) => {
        requested.push(url);
        setTimeout(() => callback({ resume() {} }), responseDelay);
        return new EventEmitter();
    } };
    const sandbox = { module: { exports: {} }, URL, setTimeout, clearTimeout,
        require: name => name === 'vscode' ? vscode : client };
    vm.runInNewContext(source, sandbox);
    await sandbox.module.exports.activate({ subscriptions: [] });
    if (dispose) panels.forEach(panel => panel.dispose());
    await new Promise(resolve => setTimeout(resolve, responseDelay + 10));
    return { panels, forwarded, requested };
}

test('remote preview probes and embeds the forwarded URL with its complete path and query', async () => {
    const url = 'http://localhost:5173/path?view=story&mode=dev';
    const app = await preview({ urls: [url] });
    assert.deepEqual(app.forwarded, [url]);
    assert.deepEqual(app.requested, ['http://127.0.0.1:55173/path?view=story&mode=dev']);
    assert.match(app.panels[0].webview.html, /src="http:\/\/127\.0\.0\.1:55173\/path\?view=story&amp;mode=dev"/);
    assert.match(app.panels[0].webview.html, /frame-src http:\/\/127\.0\.0\.1:55173/);
    assert.match(app.panels[0].webview.html, /sandbox="allow-scripts allow-forms allow-same-origin allow-downloads"/);
});

test('local previews and public URLs keep their original address and one tab per URL', async () => {
    const urls = ['http://localhost:5173', 'https://example.com/docs'];
    const local = await preview({ remote: false, urls });
    assert.deepEqual(local.forwarded, []);
    assert.deepEqual(local.requested, urls);
    assert.equal(local.panels.length, 2);
    const remote = await preview({ urls: ['https://example.com/docs'] });
    assert.deepEqual(remote.forwarded, []);
});

test('forwarding failures show a useful status and disposed tabs stop updating', async () => {
    const failed = await preview({ urls: ['http://localhost:5173'], forwardError: true });
    assert.deepEqual(failed.requested, []);
    assert.match(failed.panels[0].webview.html, /Connection failed/);
    const closed = await preview({ urls: ['http://localhost:5173'], dispose: true, responseDelay: 15 });
    assert.doesNotMatch(closed.panels[0].webview.html, /<iframe/);
});

function previewSwitch({ grid = true, presetUrl } = {}) {
    const handlers = new Map(), actions = [], panels = [], buttons = [], answers = [], forwarded = [];
    class TabInputTerminal {}
    const terminal = { name: 'Example · Claude', show: () => actions.push('agent') };
    const groups = [{ viewColumn: 1, tabs: grid ? [{ label: terminal.name, input: new TabInputTerminal() }] : [] }];
    if (grid) groups.push({ viewColumn: 2, tabs: [] });
    const vscode = {
        TabInputTerminal,
        StatusBarAlignment: { Right: 2 }, ViewColumn: { Active: 1 },
        Uri: { parse: value => ({ toString: () => value }) },
        env: { remoteName: 'ssh-remote', asExternalUri: async uri => {
            forwarded.push(uri.toString());
            return { toString: () => uri.toString().replace('localhost:5173', '127.0.0.1:55173') };
        } },
        commands: {
            registerCommand: (id, handler) => { handlers.set(id, handler); return { dispose() {} }; },
            executeCommand: async id => actions.push(id),
        },
        window: {
            tabGroups: { all: groups }, terminals: [terminal], activeTerminal: terminal,
            createStatusBarItem: () => {
                const button = { show() { this.visible = true; }, hide() { this.visible = false; }, dispose() {} };
                buttons.push(button);
                return button;
            },
            showInputBox: async options => {
                assert.ok(options.validateInput('file:///etc/passwd'));
                assert.equal(options.validateInput('5173'), undefined);
                return answers.shift();
            },
            createWebviewPanel: () => {
                const listeners = [];
                const panel = { webview: { html: '' }, viewColumn: 1,
                    onDidDispose: listener => listeners.push(listener),
                    dispose: () => listeners.forEach(listener => listener()),
                    reveal: () => { panel.active = true; actions.push('preview'); },
                };
                panels.push(panel);
                return panel;
            },
            showErrorMessage: message => assert.fail(message),
        },
    };
    const client = { get: (_url, _options, callback) => {
        callback({ resume() {} });
        return new EventEmitter();
    } };
    const sandbox = { module: { exports: {} }, URL, setTimeout, clearTimeout,
        require: name => name === 'vscode' ? vscode : client };
    vm.runInNewContext(`${source}\nmodule.exports = { rememberTab, registerPreviewSwitcher };`, sandbox);
    const existing = new Map();
    if (presetUrl) sandbox.module.exports.rememberTab(existing, presetUrl);
    sandbox.module.exports.registerPreviewSwitcher({ subscriptions: [] }, existing, async () => {});
    actions.length = 0;
    return { actions, panels, buttons, answers, forwarded,
        toggle: () => handlers.get('vibecodeWorkspace.togglePreview')(),
        change: () => handlers.get('vibecodeWorkspace.changePreviewAddress')() };
}

test('preview switch opens a large forwarded browser and restores live editor terminals without rebuilding the grid', async () => {
    const app = previewSwitch({ presetUrl: 'http://localhost:5173' });
    assert.match(app.buttons[0].text, /Vorschau/);
    app.answers.push('5173');
    await app.toggle();
    assert.deepEqual(app.actions, ['workbench.action.evenEditorWidths', 'preview', 'workbench.action.closePanel', 'workbench.action.toggleMaximizeEditorGroup']);
    assert.equal(app.panels.length, 1, 'reuse the already configured preview');
    assert.deepEqual(app.forwarded, ['http://localhost:5173']);
    assert.match(app.buttons[0].text, /Agenten/);
    assert.equal(app.buttons[1].visible, true);
    app.actions.length = 0;
    await app.toggle();
    assert.deepEqual(app.actions, ['workbench.action.evenEditorWidths', 'agent']);
    assert.equal(app.buttons[1].visible, false);
    await app.toggle();
    assert.equal(app.panels.length, 1, 'the browser stays alive while agents are visible');
    app.actions.length = 0;
    app.panels[0].dispose();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(app.actions, ['workbench.action.evenEditorWidths', 'agent']);
    assert.match(app.buttons[0].text, /Vorschau/);
});

test('panel terminals return after preview, address can change and a cancelled prompt changes nothing', async () => {
    const app = previewSwitch({ grid: false });
    await app.toggle();
    assert.deepEqual(app.actions, []);
    app.answers.push('5173');
    await app.toggle();
    assert.deepEqual(app.actions, ['preview', 'workbench.action.closePanel']);
    assert.equal(app.panels.length, 1);
    app.answers.push('3000');
    await app.change();
    assert.equal(app.panels.length, 2);
    assert.deepEqual(app.forwarded, ['http://localhost:5173/', 'http://localhost:3000/']);
    app.actions.length = 0;
    await app.toggle();
    assert.deepEqual(app.actions, ['agent']);
    await app.toggle();
    assert.equal(app.panels.length, 2);
});
