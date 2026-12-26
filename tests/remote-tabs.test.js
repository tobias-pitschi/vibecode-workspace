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
        require: name => name === 'vscode' ? vscode : ['./sidebar-settings', './dictation'].includes(name) ? { registerSettings() {}, registerDictation() {} } : client };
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

// agents: so viele Terminals nebeneinander in gesperrten Gruppen. Wie in VS Code öffnet eine neue Vorschau dann daneben eine eigene Gruppe.
function previewSwitch({ grid = true, presetUrl, remote = true, trusted = true, mobile, agents, mode = 'full', saved, narrow, servers } = {}) {
    const handlers = new Map(), actions = [], panels = [], buttons = [], answers = [], forwarded = [];
    class TabInputTerminal {}
    const terminal = { name: 'Example · Claude', show: () => actions.push('agent') };
    const groups = [{ viewColumn: 1, tabs: grid ? [{ label: terminal.name, input: new TabInputTerminal() }] : [] }];
    if (grid) groups.push({ viewColumn: 2, tabs: [] });
    if (agents) {
        groups.length = 0;
        for (let column = 1; column <= agents; column++) {
            const tab = { label: `Example · Agent ${column}`, input: new TabInputTerminal() };
            groups.push({ viewColumn: column, tabs: [tab], activeTab: tab, isActive: column === agents });
        }
    }
    const row = { orientation: 0, groups: groups.map(() => ({ size: 400 })) };
    const editor = { layout: row, layouts: [], width: 1200, mode, saved };
    const renumber = () => {
        for (let index = groups.length - 1; index >= 0; index--) if (agents && !groups[index].tabs.length) groups.splice(index, 1);
        groups.forEach((group, index) => { group.viewColumn = index + 1; });
    };
    const removeTab = tab => {
        for (const group of groups) {
            group.tabs = group.tabs.filter(entry => entry !== tab);
            if (group.activeTab === tab) group.activeTab = group.tabs[0];
        }
    };
    const focus = target => groups.forEach(group => { group.isActive = group === target; });
    const command = (id, value) => {
        const column = ['First', 'Second', 'Third'].findIndex(name => id === `workbench.action.focus${name}EditorGroup`);
        if (column >= 0) focus(groups[column]);
        if (id === 'workbench.action.positionPanelBottom') editor.width = 1200;
        if (id === 'workbench.action.positionPanelLeft') editor.width = 900;
        if (id === 'workbench.action.decreaseViewWidth') editor.width -= 60;
        if (id === 'workbench.action.increaseViewWidth') editor.width += 60;
        // VS Code macht keine Gruppe schmaler als 220 Pixel.
        if (id === 'vscode.getEditorLayout' && narrow && editor.layout.groups.length === 4) {
            return { orientation: 0, groups: [220, 220, 220, 422].map(size => ({ size })) };
        }
        // VS Code nimmt Anteile an, liefert aber immer Pixel.
        if (id === 'vscode.getEditorLayout') return grid
            ? { ...editor.layout, groups: editor.layout.groups.map(group => group.size <= 1 ? { ...group, size: group.size * 1200 } : group) }
            : { orientation: 0, groups: [{ size: editor.width }] };
        if (id === 'vscode.setEditorLayout') { editor.layout = value; editor.layouts.push(value); }
    };
    const vscode = {
        TabInputTerminal,
        StatusBarAlignment: { Right: 2 }, ViewColumn: { Active: 1 },
        Uri: { parse: value => ({ toString: () => value }) },
        ConfigurationTarget: { Global: 1 },
        workspace: {
            isTrusted: trusted,
            workspaceFolders: servers && [{ uri: { scheme: 'file', fsPath: __dirname } }],
            getConfiguration: () => ({ get: () => editor.mode, update: async (_key, value) => { editor.mode = value; } }),
            onDidChangeConfiguration: () => ({ dispose() {} }),
            onDidGrantWorkspaceTrust: listener => { handlers.set('grant', listener); return { dispose() {} }; },
        },
        env: {
            remoteName: remote ? 'ssh-remote' : undefined,
            clipboard: { writeText: value => actions.push(value) },
            asExternalUri: async uri => {
                forwarded.push(uri.toString());
                return { toString: () => uri.toString().replace('localhost:5173', '127.0.0.1:55173') };
            },
        },
        commands: {
            registerCommand: (id, handler) => { handlers.set(id, handler); return { dispose() {} }; },
            executeCommand: async (id, value) => { actions.push(id); return command(id, value); },
        },
        window: {
            tabGroups: { all: groups }, activeTerminal: terminal,
            // Wie in VS Code zeigt show() ein Editor-Terminal, ohne dessen Gruppe zu aktivieren.
            terminals: agents ? groups.map(({ tabs: [tab] }) => ({ name: tab.label, show: () => {
                actions.push(tab.label);
                groups.find(entry => entry.tabs.includes(tab)).activeTab = tab;
            } })) : [terminal],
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
            showQuickPick: async (choices, options) => {
                assert.match(options.placeHolder, /Tailscale/);
                assert.match(choices[0].description, /Mobilgerät · Online/);
                return choices[0];
            },
            showWarningMessage: async (message, options) => {
                assert.equal(options.modal, true);
                assert.match(message, /5173.*phone/);
                return answers.shift();
            },
            showInformationMessage: async message => {
                assert.doesNotMatch(message, /view=demo/);
                return answers.shift();
            },
            createWebviewPanel: (viewType, label, { viewColumn }) => {
                const listeners = [], viewListeners = [];
                const tab = { label, input: { viewType: `mainThreadWebview-${viewType}` } };
                let disposed = false;
                const beside = agents && groups.slice(1).find(group => group.viewColumn === viewColumn);
                if (beside) { beside.tabs.push(tab); beside.activeTab = tab; }
                else if (agents) groups.push({ viewColumn: groups.length + 1, tabs: [tab], activeTab: tab });
                else groups[0].tabs.push(tab);
                const panel = { webview: { html: '' },
                    get viewColumn() {
                        if (disposed) throw new Error('Webview is disposed');
                        return groups.find(group => group.tabs.includes(tab)).viewColumn;
                    },
                    onDidChangeViewState: listener => viewListeners.push(listener),
                    click: () => {
                        panels.forEach(entry => { entry.active = entry === panel; });
                        viewListeners.forEach(listener => listener());
                    },
                    onDidDispose: listener => listeners.push(listener),
                    dispose: () => { disposed = true; removeTab(tab); renumber(); listeners.forEach(listener => listener()); },
                    reveal: (column, preserveFocus) => {
                        const target = groups[column - 1] || { tabs: [] };
                        if (!groups.includes(target)) groups.push(target);
                        if (!target.tabs.includes(tab)) { removeTab(tab); target.tabs.push(tab); }
                        target.activeTab = tab;
                        renumber();
                        panel.visible = true;
                        if (!preserveFocus) panels.forEach(entry => { entry.active = false; });
                        panel.active = !preserveFocus;
                        if (!preserveFocus) focus(target);
                        actions.push('preview');
                    },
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
    const sandbox = { module: { exports: {} }, URL, clearTimeout,
        setTimeout: (callback, ms) => setTimeout(callback, Math.min(ms, 5)),
        require: name => name === 'vscode' ? vscode : name === './mobile-preview' ? mobile : name === 'node:fs' ? fs :
            name === './mobile-projects' ? { discover: async roots => { assert.deepEqual([...roots], [fs.realpathSync(__dirname)]); return servers.map(port => ({ port })); } } : ['./sidebar-settings', './dictation'].includes(name) ? { registerSettings() {}, registerDictation() {} } : client };
    vm.runInNewContext(`${source}\nmodule.exports = { rememberTab, registerPreviewSwitcher, deactivate };`, sandbox);
    const existing = new Map();
    if (presetUrl) sandbox.module.exports.rememberTab(existing, presetUrl);
    const workspaceState = { get: () => editor.saved, update: async (_key, value) => { editor.saved = value; } };
    const switcher = sandbox.module.exports.registerPreviewSwitcher({ subscriptions: [], workspaceState }, existing, async () => {});
    actions.length = 0;
    return { actions, panels, buttons, answers, forwarded, editor, groups, row,
        restoreLayout: switcher.restoreLayout, keepSplit: switcher.keepSplit, uncoverTerminals: switcher.uncoverTerminals,
        tabs: () => groups.map(group => group.tabs.map(tab => tab.label.replace('Example · ', ''))),
        focused: () => groups.find(group => group.isActive)?.activeTab.label,
        mode: () => handlers.get('vibecodeWorkspace.togglePreviewMode')(),
        phone: () => handlers.get('vibecodeWorkspace.mobilePreview')(),
        grant: () => { vscode.workspace.isTrusted = true; handlers.get('grant')(); },
        deactivate: sandbox.module.exports.deactivate,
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

const plain = value => JSON.parse(JSON.stringify(value));
const stacked = layout => ({ orientation: 0, groups: [{ groups: layout.groups, size: 0.5 }, { size: 0.5 }] });
const half = layout => ({ orientation: 0, groups: [...layout.groups.map(() => ({ size: 0.5 / layout.groups.length })), { size: 0.5 }] });

test('split preview keeps every agent on the left and gives the right half to one live browser', async () => {
    const app = previewSwitch({ agents: 3 });
    assert.match(app.buttons[3].text, /Vollbild/);
    await app.mode();
    assert.equal(app.editor.mode, 'split');
    assert.match(app.buttons[3].text, /50\/50/);
    assert.deepEqual(app.actions, [], 'choosing the view does not open a preview');
    app.answers.push('5173');
    await app.toggle();
    assert.deepEqual(plain(app.editor.layouts), [half(app.row)]);
    assert.deepEqual(app.tabs(), [['Agent 1'], ['Agent 2'], ['Agent 3'], ['localhost:5173']]);
    assert.ok(!app.actions.includes('workbench.action.toggleMaximizeEditorGroup'));
    assert.ok(app.actions.includes('workbench.action.keepEditor'), 'opening a file must not replace the moved browser');
    assert.equal(app.focused(), 'Example · Agent 3', 'typing continues in the same agent');
    assert.match(app.buttons[0].text, /Agenten/);
    await app.toggle();
    assert.deepEqual(plain(app.editor.layout), app.row);
    assert.deepEqual(app.tabs(), [['Agent 1', 'localhost:5173'], ['Agent 2'], ['Agent 3']]);
    assert.equal(app.actions.at(-1), 'Example · Agent 1', 'the returning browser must not cover an agent');
    assert.equal(app.focused(), 'Example · Agent 3');
    assert.equal(app.editor.saved, undefined);
    await app.toggle();
    assert.equal(app.panels.length, 1, 'the browser stays alive between the views');
});

test('dictation uncovers agents behind a full-size preview and leaves the split view alone', async () => {
    const app = previewSwitch({ agents: 2 });
    await app.uncoverTerminals();
    assert.deepEqual(app.actions, [], 'nothing is covered yet');
    app.answers.push('5173');
    await app.toggle();
    await app.uncoverTerminals();
    assert.match(app.buttons[0].text, /Vorschau/);
    await app.mode();
    await app.toggle();
    app.actions.length = 0;
    await app.uncoverTerminals();
    assert.deepEqual(app.actions, []);
    assert.match(app.buttons[0].text, /Agenten/);
});

test('agents are stacked only where VS Code cannot fit them side by side into the left half', async () => {
    const app = previewSwitch({ agents: 3, mode: 'split', narrow: true });
    app.answers.push('5173');
    await app.toggle();
    assert.deepEqual(plain(app.editor.layouts), [half(app.row), stacked(app.row)]);
    assert.ok(app.actions.includes('workbench.action.evenEditorWidths'));
    assert.deepEqual(app.tabs(), [['Agent 1'], ['Agent 2'], ['Agent 3'], ['localhost:5173']]);
    await app.toggle();
    assert.deepEqual(plain(app.editor.layout), app.row);
});

test('a pane VS Code expands on focus returns to 50/50, widths dragged by hand stay', async () => {
    const app = previewSwitch({ agents: 3, mode: 'split' });
    const focusWith = async groups => {
        app.editor.layout = { orientation: 0, groups };
        app.editor.layouts.length = app.actions.length = 0;
        await app.keepSplit();
        return plain(app.editor.layouts).map(layout => layout.groups.map(group => group.size));
    };
    const sizes = (...values) => values.map(size => ({ size }));
    assert.deepEqual(await focusWith(sizes(610, 220, 220)), [], 'without a preview the grid is balanced elsewhere');
    app.editor.layout = app.row;
    app.answers.push('5173');
    await app.toggle();
    assert.deepEqual(await focusWith(sizes(220, 610, 220, 220)), [[220, 220, 220, 610]]);
    assert.deepEqual(await focusWith(sizes(1240, 220, 220, 220)), [[316, 316, 316, 952]]);
    assert.deepEqual(await focusWith(sizes(220, 220, 220, 610)), []);
    assert.deepEqual(await focusWith(sizes(400, 300, 220, 350)), []);
    const stack = [{ size: 980, groups: sizes(691, 70, 70) }, { size: 220 }];
    assert.deepEqual(await focusWith(stack), []);
    assert.deepEqual(app.actions, ['vscode.getEditorLayout', 'workbench.action.evenEditorWidths'], 'one column of agents needs no new layout');
});

test('several projects keep their rows beside the preview', async () => {
    const app = previewSwitch({ agents: 2, mode: 'split' });
    const rows = app.editor.layout = { orientation: 1, groups: [{ size: 300 }, { size: 300 }] };
    app.answers.push('5173');
    await app.toggle();
    assert.deepEqual(plain(app.editor.layouts), [stacked(rows)]);
});

test('an open preview changes its view immediately and survives address changes and closing its tab', async () => {
    const app = previewSwitch({ agents: 2, mode: 'split' });
    app.answers.push('5173', '3000');
    await app.toggle();
    await app.mode();
    assert.deepEqual(plain(app.editor.layout), app.row);
    assert.equal(app.actions.at(-1), 'workbench.action.toggleMaximizeEditorGroup');
    assert.match(app.buttons[0].text, /Agenten/);
    await app.mode();
    assert.deepEqual(plain(app.editor.layout), half(app.row));
    await app.change();
    assert.deepEqual(plain(app.editor.layout), half(app.row), 'the split layout is never stored as the agent layout');
    assert.deepEqual(app.tabs(), [['Agent 1'], ['Agent 2'], ['localhost:3000']]);
    app.panels[1].dispose();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(plain(app.editor.layout), app.row);
    assert.match(app.buttons[0].text, /Vorschau/);
});

test('closing an agent beside the preview never merges the remaining agents', async () => {
    const app = previewSwitch({ agents: 3, mode: 'split' });
    app.answers.push('5173');
    await app.toggle();
    app.groups.splice(1, 1);
    app.groups.forEach((group, index) => { group.viewColumn = index + 1; });
    app.editor.layouts.length = 0;
    await app.toggle();
    assert.deepEqual(app.editor.layouts, []);
    assert.deepEqual(app.tabs(), [['Agent 1', 'localhost:5173'], ['Agent 3']]);
});

test('a file opened beside the preview keeps its own column and the agents return to their row', async () => {
    const app = previewSwitch({ agents: 3, mode: 'split' });
    app.answers.push('5173');
    await app.toggle();
    app.groups[3].tabs.push({ label: 'notes.txt', input: {} });
    await app.toggle();
    assert.deepEqual(plain(app.editor.layout), { orientation: 0, groups: [...app.row.groups, {}] });
    assert.deepEqual(app.tabs(), [['Agent 1', 'localhost:5173'], ['Agent 2'], ['Agent 3'], ['notes.txt']]);
});

test('agents in the terminal panel move to the left half and return to the bottom', async () => {
    const app = previewSwitch({ grid: false, mode: 'split' });
    app.answers.push('5173');
    await app.toggle();
    assert.ok(app.actions.includes('workbench.action.positionPanelLeft'));
    assert.ok(!app.actions.includes('workbench.action.closePanel'));
    assert.equal(app.editor.width, 600);
    app.actions.length = 0;
    await app.toggle();
    assert.deepEqual(app.actions, ['workbench.action.positionPanelBottom', 'agent']);
});

test('a window closed in the split view gets its agent layout back on the next start', async () => {
    const row = { orientation: 0, groups: [{}, {}] };
    const app = previewSwitch({ agents: 2, saved: { layout: row } });
    await app.restoreLayout();
    assert.deepEqual(plain(app.editor.layouts), [row]);
    assert.equal(app.editor.saved, undefined);
    app.answers.push('5173');
    app.editor.mode = 'split';
    await app.toggle();
    app.editor.layouts.length = 0;
    await app.restoreLayout();
    assert.deepEqual(app.editor.layouts, [], 'restarting terminals keeps a visible preview');
});

function phonePreview(options = {}) {
    const device = { name: 'phone', mobile: true, online: true };
    const calls = [];
    const mobile = {
        localTarget: require('../workspaces/vscode-extension/auto-open-tabs/mobile-preview').localTarget,
        network: async () => ({ devices: [device] }),
        start: async (url, selected, stop) => {
            assert.equal(selected, device);
            calls.push(url);
            return {
                link: url.replace('localhost:5173', '192.0.2.5:55000'),
                dispose() { calls.push('stop'); stop(); },
            };
        },
    };
    return { ...previewSwitch({ mobile, remote: false, ...options }), calls, mobile };
}

test('phone sharing needs consent, survives switching to agents, and can be stopped there', async () => {
    const app = phonePreview();
    const url = 'http://localhost:5173/path?view=demo#new';
    app.answers.push(url);
    await app.toggle();
    assert.equal(app.buttons[2].visible, true);
    await app.phone();
    assert.deepEqual(app.calls, [], 'dismissal never shares a port');
    app.answers.push('Freigeben', 'Link kopieren');
    await app.phone();
    assert.deepEqual(app.calls, [url]);
    assert.equal(app.actions.at(-1), 'http://192.0.2.5:55000/path?view=demo#new');
    await app.toggle();
    assert.match(app.buttons[2].text, /Handy aktiv/);
    assert.equal(app.buttons[2].visible, true);
    app.answers.push('Freigabe beenden');
    await app.phone();
    assert.deepEqual(app.calls, [url, 'stop']);
    assert.equal(app.buttons[2].visible, false);
});

test('phone sharing ends on port change, panel disposal or extension shutdown', async () => {
    for (const action of ['change', 'close', 'deactivate']) {
        const app = phonePreview();
        app.answers.push('5173', 'Freigeben');
        await app.toggle();
        await app.phone();
        if (action === 'change') {
            app.answers.push('3000');
            await app.change();
        } else if (action === 'close') app.panels[0].dispose();
        if (action !== 'deactivate') assert.equal(app.calls.at(-1), 'stop');
        app.deactivate();
        assert.deepEqual(app.calls, ['http://localhost:5173/', 'stop'], action);
    }
});

test('closing a tab while starting a phone preview immediately closes the late listener', async () => {
    const app = phonePreview();
    app.answers.push('5173', 'Freigeben');
    await app.toggle();
    const start = app.mobile.start;
    app.mobile.start = async (...args) => {
        app.panels[0].dispose();
        return start(...args);
    };
    await app.phone();
    assert.deepEqual(app.calls, ['http://localhost:5173/', 'stop']);
    assert.equal(app.buttons[2].visible, false);
});

test('remote, untrusted or public previews never offer a local phone share', async () => {
    for (const options of [{ remote: true }, { trusted: false }, { url: 'https://example.com' }]) {
        const app = phonePreview(options);
        app.mobile.network = () => assert.fail('unexpected Tailscale access');
        app.answers.push(options.url || '5173');
        await app.toggle();
        assert.equal(app.buttons[2].visible, false);
        await app.phone();
        assert.deepEqual(app.calls, []);
        if (options.trusted === false) {
            app.grant();
            assert.equal(app.buttons[2].visible, true);
        }
    }
});

const settle = () => new Promise(resolve => setTimeout(resolve, 60));

test('the preview opens every running dev server, also those that start later', async () => {
    const servers = [5175, 5176];
    const app = phonePreview({ agents: 2, mode: 'split', servers });
    await app.toggle();                                      // keine Eingabe nötig
    await settle();
    assert.deepEqual(app.tabs(), [['Agent 1'], ['Agent 2'], ['localhost:5175', 'localhost:5176']]);
    assert.equal(app.groups[2].activeTab.label, 'localhost:5175', 'new tabs stay in the background');
    servers.push(6006);
    await settle();
    assert.equal(app.panels.length, 3);
    app.panels[2].dispose();
    await settle();
    assert.equal(app.panels.length, 3, 'a closed tab does not come back by itself');
    await app.toggle();
    assert.deepEqual(plain(app.editor.layout), app.row);
    assert.deepEqual(app.tabs(), [['Agent 1', 'localhost:5175', 'localhost:5176'], ['Agent 2']]);
    await app.toggle();
    assert.deepEqual(plain(app.editor.layout), half(app.row));
    assert.deepEqual(app.tabs(), [['Agent 1'], ['Agent 2'], ['localhost:5175', 'localhost:5176']]);
    app.panels[0].dispose();
    assert.match(app.buttons[0].text, /Agenten/, 'the other server stays open');
    app.panels[1].dispose();
    await settle();
    assert.match(app.buttons[0].text, /Vorschau/);
    await app.toggle();
    await settle();
    assert.equal(app.tabs()[2].length, 3, 'after closing all tabs the next preview opens all servers again');
    app.deactivate();
});

test('phone sharing follows the clicked server and ends only with its own tab', async () => {
    const app = phonePreview({ agents: 2, mode: 'split', servers: [3000, 5173] });
    await app.toggle();
    await settle();
    app.panels[1].click();
    app.answers.push('Freigeben');
    await app.phone();
    assert.deepEqual(app.calls, ['http://localhost:5173/']);
    app.panels[0].click();
    assert.deepEqual(app.calls, ['http://localhost:5173/']);
    app.panels[1].dispose();
    assert.deepEqual(app.calls, ['http://localhost:5173/', 'stop']);
    app.deactivate();
});

test('without a detected dev server the preview still asks for an address', async () => {
    const app = phonePreview({ agents: 2, servers: [] });
    app.answers.push('5173');
    await app.toggle();
    assert.equal(app.panels.length, 1);
    app.deactivate();
});
