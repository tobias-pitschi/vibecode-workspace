const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { fork } = require('node:child_process');
const { once } = require('node:events');
const { discover, listeners, framework, workspaceFolders } = require('../workspaces/vscode-extension/auto-open-tabs/mobile-projects');
const { PORT, pairing, authorized, serve, controller } = require('../workspaces/vscode-extension/auto-open-tabs/mobile-dashboard');
const { chooseDevice } = require('../workspaces/vscode-extension/auto-open-tabs/mobile-preview');

const host = '127.0.0.1';
const device = { id: 'phone', ip: host, name: 'example-phone', mobile: true };
const network = { host, machine: 'example-mac', owner: 1001, devices: [device] };
const pair = pairing(network, device, 'workspaces');

function temp(t) {
    const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'example-dashboard-')));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    return dir;
}

function request(url, headers = {}, method = 'GET') {
    return new Promise((resolve, reject) => {
        const req = http.request(url, { agent: false, headers, method }, res => {
            let text = '';
            res.on('data', chunk => { text += chunk; });
            res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, text }));
            res.on('error', reject);
        });
        req.on('error', reject);
        req.end();
    });
}

async function project(t) {
    const app = http.createServer((req, res) => res.end('example'));
    app.listen(0, host);
    await once(app, 'listening');
    t.after(() => app.close());
    return { name: 'example-web', kind: 'Vite', pid: process.pid, hostname: host, port: app.address().port };
}

test('discovery only considers local web tooling and keeps IPv4 and IPv6 bindings distinct', () => {
    const rows = ['p110', 'cnode', 'f4', 'tIPv4', 'n127.0.0.1:5173', 'f5', 'tIPv6', 'n[::1]:5173',
        'n192.0.2.5:5173', 'n127.0.0.1:88', 'p111', 'cnext-serv', 'tIPv4', 'n*:3000',
        'p112', 'cpostgres', 'n127.0.0.1:5432'];
    assert.deepEqual(listeners(rows), [
        { pid: 110, port: 5173, hostname: host }, { pid: 110, port: 5173, hostname: '::1' },
        { pid: 111, port: 3000, hostname: host },
    ]);
    assert.equal(framework('node /example/node_modules/.bin/vite --port 5174'), 'Vite');
    assert.equal(framework('node /example/node_modules/.bin/storybook dev'), 'Storybook');
    assert.equal(framework('node /example/node_modules/storybook/dist/bin/dispatcher.js dev -p 6008'), 'Storybook');
    assert.equal(framework('node /example/node_modules/storybook/dist/bin/dispatcher.js build'), undefined);
    assert.equal(framework('next-server (v1)', 'node /example/.bin/next dev'), 'Next.js');
    assert.equal(framework('node server.js', 'npm run dev'), 'Dev-Server');
    assert.equal(framework('next-server (v1)', 'node /example/.bin/next start'), undefined);
    assert.equal(framework('node /example/vite-plugin/index.js'), undefined);
    assert.equal(framework('node dashboard.js'), undefined);
});

test('workspace scope uses only fresh reports from trusted, live local windows', t => {
    const root = temp(t);
    const file = path.join(root, process.pid + '.json');
    const entry = { pid: process.pid, at: Date.now(), trusted: true, folders: [root, '/'] };
    fs.writeFileSync(file, JSON.stringify(entry));
    assert.deepEqual(workspaceFolders(root), [root]);
    for (const bad of [{ trusted: false }, { at: Date.now() - 60000 }, { at: undefined }, { pid: 0 }]) {
        fs.writeFileSync(file, JSON.stringify({ ...entry, ...bad }));
        assert.deepEqual(workspaceFolders(root), []);
    }
});

test('real local discovery finds a running HTML dev server and excludes other folders, API ports and stopped processes',
    { timeout: 15000 }, async t => {
        const root = temp(t);
        const dir = path.join(root, 'example-web');
        fs.mkdirSync(dir);
        fs.writeFileSync(path.join(dir, 'vite.js'), `
            const http = require('node:http');
            for (const type of ['text/html', 'application/json']) {
                const server = http.createServer((req, res) => res.writeHead(200, { 'Content-Type': type }).end());
                server.listen(0, '127.0.0.1', () => process.send({ port: server.address().port, type }));
            }`);
        const child = fork(path.join(dir, 'vite.js'), [], { cwd: dir });
        t.after(() => { if (!child.killed) child.kill(); });
        const messages = [];
        child.on('message', data => messages.push(data));
        while (messages.length < 2) await once(child, 'message');
        assert.deepEqual(await discover([path.join(root, 'example')]), []);
        const list = await discover([root]);
        assert.deepEqual(list, [{ port: messages.find(m => m.type === 'text/html').port,
            hostname: host, kind: 'Vite', name: 'example-web', pid: child.pid }]);
        const exit = once(child, 'exit');
        child.kill();
        await exit;
        assert.deepEqual(await discover([root]), []);
    });

test('a saved selection cannot transfer to another account, machine or device with the same name or IP', () => {
    assert.equal(chooseDevice(network.devices), device);
    assert.throws(() => chooseDevice([device, { ...device, name: 'tablet' }]), /Mehrere/);
    assert.throws(() => pairing({ ...network, machine: undefined }, device, 'all'), /Tailscale/);
    for (const change of [{ owner: 1002 }, { machine: 'other' }, { devices: [{ ...device, id: 'another' }] }]) {
        assert.equal(authorized(pair, { ...network, ...change }), undefined);
    }
    const moved = { ...device, name: 'renamed', ip: '192.0.2.5' };
    assert.equal(authorized(pair, { ...network, devices: [moved] }), moved);
});

test('only the chosen device can access the board, which never accepts a caller-supplied target', async t => {
    const wrong = await serve(host, { ...device, ip: '192.0.2.5' }, async () => [], 0);
    t.after(() => wrong.dispose());
    await assert.rejects(request(wrong.link), /socket hang up|ECONNRESET/);
    const entry = await project(t);
    const home = await serve(host, device, async () => [entry], 0);
    t.after(() => home.dispose());
    const page = await request(home.link);
    assert.equal(page.status, 200);
    assert.match(page.text, /Handy-Übersicht/);
    assert.match(page.headers['content-security-policy'], /frame-ancestors 'none'/);
    assert.equal(page.headers['cache-control'], 'no-store');
    assert.equal((await request(home.link, { Host: 'example.com' })).status, 403);
    assert.equal((await request(home.link + 'projects', { Origin: 'https://example.com' })).status, 403);
    assert.equal((await request(home.link + 'projects', {}, 'POST')).status, 405);
    assert.equal((await request(home.link + 'open/' + entry.port)).status, 404);
    const [row] = JSON.parse((await request(home.link + 'projects')).text);
    assert.deepEqual(Object.keys(row).sort(), ['id', 'kind', 'name', 'port']);
    assert.equal(row.name, 'example-web');
});

test('a tap opens one private proxy, stale links stop on removal or port reuse', async t => {
    const entry = await project(t);
    let list = [entry];
    const home = await serve(host, device, async () => list, 0);
    t.after(() => home.dispose());
    const [row] = JSON.parse((await request(home.link + 'projects')).text);
    const open = home.link + 'open/' + row.id;
    const [first, second] = await Promise.all([request(open), request(open)]);
    const link = first.headers.location;
    assert.equal(first.status, 302);
    assert.equal(second.headers.location, link);
    assert.equal((await request(link)).text, 'example');
    list = [{ ...entry, pid: entry.pid + 1 }];
    assert.equal((await request(open)).status, 303);
    assert.equal((await request(open)).headers.location, '/');
    await assert.rejects(request(link), /ECONNREFUSED/);
    const [next] = JSON.parse((await request(home.link + 'projects')).text);
    assert.notEqual(next.id, row.id);
    list = [];
    assert.deepEqual(JSON.parse((await request(home.link + 'projects')).text), []);
    home.dispose();
    await assert.rejects(request(home.link), /ECONNREFUSED/);
});

test('after a disconnect the same bookmark and live project return only for the paired phone', async t => {
    assert.equal(PORT, 47831);
    const entry = await project(t);
    const reserved = http.createServer().listen(0, host);
    await once(reserved, 'listening');
    const port = reserved.address().port;
    let state, current = network;
    const control = controller(pair, async () => [entry], next => { state = next; },
        async () => { if (!current) throw Error('offline'); return current; }, port);
    t.after(() => { control.dispose(); reserved.close(); });
    await control.refresh();
    assert.equal(state.busy, true, 'a port conflict never changes the address');
    await new Promise(resolve => reserved.close(resolve));
    await control.refresh();
    const link = state.link;
    assert.equal(link, 'http://' + host + ':' + port + '/');
    const [row] = JSON.parse((await request(link + 'projects')).text);
    const url = (await request(link + 'open/' + row.id)).headers.location;
    current = undefined;
    await control.refresh();
    assert.ok(!state.link);
    await assert.rejects(request(link), /ECONNREFUSED/);
    await assert.rejects(request(url), /ECONNREFUSED/);
    current = { ...network, devices: [{ ...device, id: 'other' }] };
    await control.refresh();
    assert.ok(!state.link);
    current = network;
    await control.refresh();
    assert.equal(state.link, link);
    assert.equal((await request(url)).text, 'example');
    const [next] = JSON.parse((await request(link + 'projects')).text);
    assert.equal((await request(link + 'open/' + next.id)).headers.location, url);
    control.dispose();
    await control.refresh();
    await assert.rejects(request(link), /ECONNREFUSED/);
    await assert.rejects(request(url), /ECONNREFUSED/);
});

test('a second window takes over the same address only after the first window closes', async t => {
    let first, second;
    const owner = controller(pair, async () => [], state => { first = state; }, async () => network, 0);
    t.after(() => owner.dispose());
    await owner.refresh();
    const port = Number(new URL(first.link).port);
    const waiting = controller(pair, async () => [], state => { second = state; }, async () => network, port);
    t.after(() => waiting.dispose());
    await waiting.refresh();
    assert.equal(second.busy, true);
    assert.equal((await request(first.link)).status, 200);
    owner.dispose();
    await waiting.refresh();
    assert.equal(second.link, first.link);
    assert.equal((await request(second.link)).status, 200);
});
