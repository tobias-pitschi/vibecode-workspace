// Run on macOS: node --test tests/presets.test.js
// Real presets.js against the real terminal-setup.js; temp config only, never ~/.config.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync, spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const workspaces = path.join(root, 'workspaces');
const wizardSource = fs.readFileSync(path.join(workspaces, 'terminal-setup.js'), 'utf8');

function fixture(t) {
    const dir = fs.mkdtempSync('/private/tmp/vibecode-test-');
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    return { dir, file: path.join(dir, 'terminals.json'), preset: path.join(dir, 'preset.json') };
}

function presets(...args) {
    const result = spawnSync('/usr/bin/osascript', ['-l', 'JavaScript', path.join(workspaces, 'presets.js'), workspaces, ...args],
        { encoding: 'utf8' });
    return { status: result.status, out: result.stdout.trim(), err: result.stderr.trim() };
}

const save = (files, repo, preset) => {
    fs.writeFileSync(files.preset, JSON.stringify(preset));
    return presets('save', files.dir, repo, files.preset);
};
const stored = (files) => JSON.parse(fs.readFileSync(files.file, 'utf8'));

// Der Wizard selbst, direkt ausgewertet: so entsteht der erwartete Befehl, ohne ihn nachzubauen.
function wizard(expression) {
    return JSON.parse(execFileSync('/usr/bin/osascript', ['-l', 'JavaScript', '-'], {
        input: `${wizardSource}\nfunction run() { return JSON.stringify(${expression}); }`, encoding: 'utf8' }).trim());
}

const TERMINALS = [
    { name: 'Frontend', type: 'Eigener Befehl', prompt: 'npm run dev', cwd: 'frontend' },
    { name: 'Claude', type: 'Claude Code', prompt: 'Räum auf: it\'s "wichtig" $(rm -rf ~) `x`', cwd: '' },
    { name: 'Codex 1', type: 'Codex', prompt: '', cwd: '' },
    { name: 'Shell', type: 'Shell', prompt: 'wird ignoriert', cwd: 'tools' },
];

test('Standard-Terminals kommen aus dem Wizard, lokal und remote', () => {
    const result = presets('defaults');
    assert.equal(result.status, 0, result.err);
    const defaults = JSON.parse(result.out);
    const strip = (list) => list.map(({ name, type, prompt, cwd }) => ({ name, type, prompt, cwd }));
    assert.deepEqual(defaults.local, strip(wizard('defaultTerminals(false)')));
    assert.deepEqual(defaults.remote, strip(wizard('defaultTerminals(true)')));
    assert.deepEqual(defaults.local.map((t) => t.name), ['Frontend', 'Storybook', 'Claude', 'Codex 1', 'Codex 2']);
});

test('Speichern schreibt genau die Befehle, die der Wizard selbst bauen würde (auch mit bösen Prompts)', (t) => {
    const files = fixture(t);
    const terminals = [{ ...TERMINALS[0], placement: 'panel' }, ...TERMINALS.slice(1)];
    const result = save(files, '/repo/a', { terminals, urls: ['http://localhost:5173', ' https://x.test/a '] });
    assert.equal(result.status, 0, result.err);
    const entry = stored(files).projects['/repo/a'];
    assert.equal(stored(files).version, 2);
    assert.deepEqual(entry.urls, ['http://localhost:5173', 'https://x.test/a']);
    const expected = terminals.map((terminal) => ({
        name: terminal.name, type: terminal.type, cwd: terminal.cwd,
        ...(terminal.placement ? { placement: terminal.placement } : {}),
        prompt: terminal.type === 'Shell' ? '' : terminal.prompt,
        command: wizard(`terminalCommand(${JSON.stringify(terminal.type)}, ${JSON.stringify(terminal.type === 'Shell' ? '' : terminal.prompt)}, false)`),
    }));
    assert.deepEqual(entry.terminals, expected);
    assert.ok(entry.terminals[1].command.includes("'Räum auf: it'\\''s \"wichtig\" $(rm -rf ~) `x`'"));   // sicher gequotet
    assert.deepEqual(JSON.parse(result.out).terminals.map((x) => x.name), ['Frontend', 'Claude', 'Codex 1', 'Shell']);
    const reloaded = JSON.parse(presets('list', files.dir).out)[0].terminals;
    assert.deepEqual(reloaded.map((terminal) => terminal.placement), ['panel', undefined, undefined, undefined]);
    assert.ok(!('command' in JSON.parse(result.out).terminals[0]));                  // der Befehl bleibt abgeleitet
});

test('Remote-Repositories bekommen bash statt zsh', (t) => {
    const files = fixture(t);
    const remote = 'vscode-remote://ssh-remote+spark/home/example/repo';
    assert.equal(save(files, remote, { terminals: [{ name: 'Shell', type: 'Shell', prompt: '', cwd: '' },
        { name: 'Codex', type: 'Codex', prompt: '', cwd: '' }], urls: [] }).status, 0);
    const [shell, codex] = stored(files).projects[remote].terminals;
    assert.equal(shell.command, wizard('terminalCommand("Shell", "", true)'));
    assert.equal(shell.command, 'exec bash -l');
    assert.equal(codex.command, wizard('terminalCommand("Codex", "", true)'));
    assert.ok(codex.command.includes('exec bash -l'));
});

test('Namen werden ergänzt, andere Repositories und Version-1-Einträge bleiben erhalten', (t) => {
    const files = fixture(t);
    const legacy = [{ name: 'Alt', type: 'Shell', prompt: '', command: 'exec zsh -l', cwd: '' }];
    fs.writeFileSync(files.file, JSON.stringify({ version: 1, projects: { '/repo/legacy': legacy,
        '/repo/v2': { terminals: legacy, urls: ['http://a.test'] } } }));
    assert.equal(save(files, '/repo/neu', { terminals: [{ name: '  ', type: 'Codex 2', prompt: '', cwd: '' }], urls: [] }).status, 0);
    const data = stored(files);
    assert.equal(data.version, 2);
    assert.deepEqual(data.projects['/repo/legacy'], { terminals: legacy, urls: [] });         // v1 -> v2, Inhalt unverändert
    assert.deepEqual(data.projects['/repo/v2'], { terminals: legacy, urls: ['http://a.test'] });
    assert.equal(data.projects['/repo/neu'].terminals[0].name, 'Codex 2');                    // leer = Typ
    assert.deepEqual(JSON.parse(presets('list', files.dir).out).map((p) => p.path), ['/repo/legacy', '/repo/v2', '/repo/neu']);
});

test('Zurücksetzen entfernt nur dieses Preset und ist wiederholbar', (t) => {
    const files = fixture(t);
    save(files, '/repo/a', { terminals: TERMINALS.slice(0, 1), urls: [] });
    save(files, '/repo/b', { terminals: TERMINALS.slice(0, 1), urls: [] });
    assert.equal(presets('reset', files.dir, '/repo/a').out, 'ok');
    assert.deepEqual(Object.keys(stored(files).projects), ['/repo/b']);
    const before = fs.readFileSync(files.file, 'utf8');
    assert.equal(presets('reset', files.dir, '/repo/a').status, 0);                         // gibt es nicht mehr: kein Fehler
    assert.equal(fs.readFileSync(files.file, 'utf8'), before);                              // und nichts geschrieben
    assert.equal(presets('list', fixture(t).dir).out, '[]');                                // ohne Datei: leere Liste
});

test('ungültige Eingaben werden mit klarem Grund abgelehnt und schreiben nichts', (t) => {
    const files = fixture(t);
    const one = (overrides) => ({ terminals: [Object.assign({ name: 'T', type: 'Shell', prompt: '', cwd: '' }, overrides)], urls: [] });
    const cases = [
        [one({ type: 'Hacker' }), /unbekannter Typ/],
        [one({ type: 'Eigener Befehl', prompt: '   ' }), /Shell-Befehl/],
        [one({ cwd: '../draussen' }), /relativen Unterordner/],
        [one({ cwd: 'a/../b' }), /relativen Unterordner/],
        [one({ cwd: '/etc' }), /relativen Unterordner/],
        [one({ cwd: '~/x' }), /relativen Unterordner/],
        [one({ cwd: 'a\u0007b' }), /relativen Unterordner/],
        [one({ name: 'x'.repeat(61) }), /Name zu lang/],
        [one({ name: 5 }), /ungültige Angaben/],
        [one({ placement: 'sidebar' }), /Öffnungsort/],
        [{ terminals: [one({ name: 'Gleich' }).terminals[0], one({ name: 'Gleich' }).terminals[0]], urls: [] }, /heißen „Gleich“/],
        [{ terminals: Array.from({ length: 13 }, (_, i) => ({ name: `T${i}`, type: 'Shell', prompt: '', cwd: '' })), urls: [] }, /Höchstens 12/],
        [{ terminals: [], urls: ['localhost:5173'] }, /http:\/\/ oder https:\/\//],
        [{ terminals: [], urls: ['javascript:alert(1)'] }, /http:\/\/ oder https:\/\//],
        [{ terminals: [], urls: [5] }, /Ungültiger Browser-Tab/],
        [{ terminals: 'nein', urls: [] }, /braucht terminals und urls/],
        [null, /braucht terminals und urls/],
    ];
    for (const [preset, expected] of cases) {
        const result = save(files, '/repo/a', preset);
        assert.notEqual(result.status, 0, JSON.stringify(preset));
        assert.match(result.err, expected, JSON.stringify(preset));
    }
    assert.ok(!fs.existsSync(files.file));                                                  // nie etwas geschrieben
    for (const bad of ['', '  ', 'a\nb']) assert.notEqual(save(files, bad, one({})).status, 0, JSON.stringify(bad));
});

test('eine beschädigte terminals.json wird nie ersetzt', (t) => {
    const files = fixture(t);
    const valid = { terminals: TERMINALS.slice(0, 1), urls: [] };
    for (const bad of ['{kaputt', '[]', '{"version": 9, "projects": {}}', '{"version": 2, "projects": []}',
        JSON.stringify({ version: 2, projects: { '/r': { terminals: [{ name: 'x', type: 'Nix', prompt: '', command: '', cwd: '' }], urls: [] } } }),
        JSON.stringify({ version: 2, projects: { '/r': { terminals: [], urls: [''] } } })]) {
        fs.writeFileSync(files.file, bad);
        for (const attempt of [() => save(files, '/repo/a', valid), () => presets('reset', files.dir, '/r'), () => presets('list', files.dir)]) {
            assert.notEqual(attempt().status, 0, bad);
        }
        assert.equal(fs.readFileSync(files.file, 'utf8'), bad);
    }
});

test('auf einem frischen Mac wird der Konfigurationsordner beim ersten Speichern angelegt', (t) => {
    const files = fixture(t);
    const fresh = path.join(files.dir, 'noch', 'nicht', 'da');
    fs.writeFileSync(files.preset, JSON.stringify({ terminals: TERMINALS.slice(0, 1), urls: [] }));
    const result = presets('save', fresh, '/repo/a', files.preset);
    assert.equal(result.status, 0, result.err);
    assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(path.join(fresh, 'terminals.json'), 'utf8')).projects), ['/repo/a']);
});

// ------------------------------------------------------------------ Allgemeiner Standard

const saveGeneral = (files, preset) => {
    fs.writeFileSync(files.preset, JSON.stringify(preset));
    return presets('save-general', files.dir, files.preset);
};

test('allgemeiner Standard: ohne Datei und ohne Eintrag ist es null, gespeichert gilt er mit abgeleiteten Befehlen', (t) => {
    const files = fixture(t);
    assert.equal(presets('general', files.dir).out, 'null');
    assert.ok(!fs.existsSync(files.file));                                                  // Lesen schreibt nie
    const result = saveGeneral(files, { terminals: TERMINALS, urls: [' http://localhost:3000 '] });
    assert.equal(result.status, 0, result.err);
    const data = stored(files);
    assert.deepEqual(Object.keys(data), ['version', 'default', 'projects']);
    assert.deepEqual(data.projects, {});
    assert.deepEqual(data.default.urls, ['http://localhost:3000']);
    // Lokal (zsh) gespeichert: der Launcher ersetzt es auf SSH-Hosts durch bash.
    assert.equal(data.default.terminals[3].command, wizard('terminalCommand("Shell", "", false)'));
    assert.equal(data.default.terminals[1].command,
        wizard(`terminalCommand("Claude Code", ${JSON.stringify(TERMINALS[1].prompt)}, false)`));
    const general = JSON.parse(presets('general', files.dir).out);
    assert.deepEqual(general.terminals.map((x) => x.name), ['Frontend', 'Claude', 'Codex 1', 'Shell']);
    assert.ok(!('command' in general.terminals[0]));
    assert.deepEqual(JSON.parse(result.out), general);
});

test('allgemeiner Standard: Repository-Presets lassen ihn unberührt und er sie, und list zeigt ihn nicht als Repository', (t) => {
    const files = fixture(t);
    assert.equal(saveGeneral(files, { terminals: TERMINALS.slice(0, 1), urls: [] }).status, 0);
    const before = stored(files).default;
    assert.equal(save(files, '/repo/a', { terminals: TERMINALS.slice(1, 2), urls: [] }).status, 0);
    assert.equal(presets('reset', files.dir, '/repo/a').status, 0);
    assert.equal(save(files, '/repo/b', { terminals: TERMINALS.slice(2, 3), urls: [] }).status, 0);
    assert.deepEqual(stored(files).default, before);
    assert.deepEqual(JSON.parse(presets('list', files.dir).out).map((p) => p.path), ['/repo/b']);
    assert.equal(saveGeneral(files, { terminals: TERMINALS.slice(1, 2), urls: [] }).status, 0);    // überschreibt nur den Standard
    assert.deepEqual(Object.keys(stored(files).projects), ['/repo/b']);
});

test('allgemeiner Standard: Zurücksetzen entfernt nur ihn und ist wiederholbar', (t) => {
    const files = fixture(t);
    save(files, '/repo/a', { terminals: TERMINALS.slice(0, 1), urls: [] });
    saveGeneral(files, { terminals: TERMINALS.slice(0, 1), urls: [] });
    assert.equal(presets('reset-general', files.dir).out, 'ok');
    assert.deepEqual(Object.keys(stored(files)), ['version', 'projects']);
    assert.deepEqual(Object.keys(stored(files).projects), ['/repo/a']);
    assert.equal(presets('general', files.dir).out, 'null');
    const before = fs.readFileSync(files.file, 'utf8');
    assert.equal(presets('reset-general', files.dir).status, 0);                           // gibt es nicht mehr: kein Fehler
    assert.equal(fs.readFileSync(files.file, 'utf8'), before);                              // und nichts geschrieben
    assert.equal(presets('reset-general', fixture(t).dir).status, 0);                       // ohne Datei auch nicht
});

test('allgemeiner Standard: ungültige Eingaben werden abgelehnt und schreiben nichts', (t) => {
    const files = fixture(t);
    const one = (overrides) => ({ terminals: [Object.assign({ name: 'T', type: 'Shell', prompt: '', cwd: '' }, overrides)], urls: [] });
    for (const [preset, expected] of [[one({ cwd: '../x' }), /relativen Unterordner/], [one({ type: 'Hacker' }), /unbekannter Typ/],
        [{ terminals: [], urls: ['javascript:1'] }, /http:\/\/ oder https:\/\//], [null, /braucht terminals und urls/]]) {
        const result = saveGeneral(files, preset);
        assert.notEqual(result.status, 0, JSON.stringify(preset));
        assert.match(result.err, expected);
    }
    assert.ok(!fs.existsSync(files.file));
    assert.notEqual(presets('save-general', files.dir, path.join(files.dir, 'fehlt.json')).status, 0);   // Datei fehlt
});

test('allgemeiner Standard: eine beschädigte Angabe wird nie ersetzt, auch nicht durch Speichern oder Zurücksetzen', (t) => {
    const files = fixture(t);
    const valid = { terminals: TERMINALS.slice(0, 1), urls: [] };
    for (const bad of [null, [], 5, 'nein', { terminals: [{ name: 'x', type: 'Nix', prompt: '', command: '', cwd: '' }], urls: [] },
        { terminals: [], urls: [''] }]) {
        const content = JSON.stringify({ version: 2, default: bad, projects: {} });
        fs.writeFileSync(files.file, content);
        for (const attempt of [() => saveGeneral(files, valid), () => save(files, '/repo/a', valid),
            () => presets('reset-general', files.dir), () => presets('general', files.dir), () => presets('list', files.dir)]) {
            assert.notEqual(attempt().status, 0, content);
        }
        assert.equal(fs.readFileSync(files.file, 'utf8'), content);
    }
});



test('SSH-Host-Standards: ungültige Host-Daten werden abgelehnt und die Datei bleibt erhalten', (t) => {
    const files = fixture(t);
    const preset = { terminals: TERMINALS.slice(3), urls: [] };
    fs.writeFileSync(files.preset, JSON.stringify(preset));
    assert.notEqual(presets('save-host', files.dir, '-bad', files.preset).status, 0);
    assert.ok(!fs.existsSync(files.file));
    assert.equal(presets('save-host', files.dir, 'user@studio', files.preset).status, 0);
    assert.equal(stored(files).hostDefaults['user@studio'].terminals[0].command, 'exec bash -l');
    for (const hostDefaults of [null, [], { spark: null }, { spark: { terminals: 'bad' } }]) {
        const before = JSON.stringify({ version: 2, projects: {}, hostDefaults });
        fs.writeFileSync(files.file, before);
        assert.notEqual(presets('reset-host', files.dir, 'spark').status, 0);
        assert.notEqual(saveGeneral(files, preset).status, 0);
        assert.equal(fs.readFileSync(files.file, 'utf8'), before);
    }
});
