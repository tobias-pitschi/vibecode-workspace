const { test } = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');
const vm = require('node:vm');

const file = require.resolve('../workspaces/vscode-extension/auto-open-tabs/mobile-preview');
const { localTarget, ownDevices, upstream, listen } = require(file);
const loopback = '127.0.0.1';
const device = { id: 'phone', ip: loopback };

test('only explicit local HTTP development ports can be shared', () => {
    assert.equal(localTarget('5173').href, 'http://localhost:5173/');
    assert.equal(localTarget('http://[::1]:3000/app?x=1#test').hash, '#test');
    for (const value of ['0', '80', '65536', 'http://localhost', 'https://localhost:3000',
        'http://user@localhost:3000', 'http://localhost.example:5173', 'http://192.0.2.5:3000', 'file:///']) {
        assert.equal(localTarget(value), undefined, value);
    }
});

test('only personal devices on the running tailnet are eligible, with phones first', () => {
    const self = { UserID: 1001, TailscaleIPs: ['100.64.0.5'] };
    const peer = { UserID: 1001, ID: 'phone', DNSName: 'phone.example.', TailscaleIPs: ['100.64.0.6'], OS: 'iOS', Online: true };
    const status = { BackendState: 'Running', Self: self, Peer: {
        laptop: { ...peer, ID: 'laptop', DNSName: 'laptop.example.', TailscaleIPs: ['100.64.0.7'], OS: 'macOS' },
        phone: peer, foreign: { ...peer, UserID: 1002 }, shared: { ...peer, ShareeNode: true },
        tagged: { ...peer, Tags: ['tag:server'] }, self: { ...peer, ...self },
        invalid: { ...peer, TailscaleIPs: ['192.0.2.5'] }, missing: { ...peer, ID: undefined },
    } };
    const { host, devices } = ownDevices(status);
    assert.equal(host, '100.64.0.5');
    assert.deepEqual(devices.map(d => d.name), ['phone', 'laptop']);
    assert.equal(devices[0].mobile, true);
    assert.equal(devices[1].mobile, false);
    const tablet = { ...peer, OS: 'Android', DNSName: '', HostName: 'Example Tablet' };
    assert.equal(ownDevices({ ...status, Peer: { tablet } }).devices[0].name, 'Example Tablet');
    assert.throws(() => ownDevices({ ...status, BackendState: 'Stopped' }), /Tailscale/);
    for (const bad of [{ UserID: undefined }, { Tags: ['tag:server'] }, { TailscaleIPs: [loopback] }]) {
        assert.throws(() => ownDevices({ ...status, Self: { ...self, ...bad } }), /Tailscale/);
    }
});

async function site(t, handler, host = loopback) {
    const server = http.createServer((req, res) => {
        if (req.method === 'HEAD') return res.writeHead(405).end();
        handler(req, res);
    });
    server.listen(0, host);
    await once(server, 'listening');
    t.after(() => server.close());
    const url = localTarget(`http://${host === '::1' ? '[::1]' : host}:${server.address().port}/board?view=app#new`);
    return { server, url };
}

function request(link, headers = {}, body) {
    return new Promise((resolve, reject) => {
        const req = http.request(link, { headers, method: body ? 'POST' : 'GET', agent: false }, async res => {
            let text = '';
            for await (const chunk of res) text += chunk;
            resolve({ code: res.statusCode, headers: res.headers, text });
        });
        req.on('error', reject);
        if (body) req.write(body);
        req.end();
    });
}

test('link retains the route, proxies form requests and follows redirects on the phone', async t => {
    const { url, server } = await site(t, async (req, res) => {
        if (req.url === '/login') return res.writeHead(302, { Location: url.origin + '/done' }).end();
        let body = '';
        for await (const chunk of req) body += chunk;
        res.write(JSON.stringify({ url: req.url, body, headers: req.headers }));
        res.end();
    }, '::1');
    const preview = await listen(url, await upstream(url), loopback, device);
    t.after(() => preview.dispose());
    const phone = new URL(preview.link);
    assert.equal(preview.link, phone.origin + '/board?view=app#new');
    const result = await request(phone, { origin: phone.origin, 'Tailscale-User-Login': 'example', 'X-Forwarded-Host': 'example' }, 'check');
    const { headers, body, url: route } = JSON.parse(result.text);
    assert.equal(route, '/board?view=app');
    assert.equal(body, 'check');
    assert.equal(headers.host, url.host);
    assert.equal(headers.origin, url.origin);
    assert.equal(headers['tailscale-user-login'], undefined);
    assert.equal(headers['x-forwarded-host'], undefined);
    const redirect = await request(phone.origin + '/login');
    assert.equal(redirect.headers.location, phone.origin + '/done');
    server.close();
    assert.equal((await request(phone)).code, 502);
    await assert.rejects(upstream(url), /npm run dev/);
});

test('requests from another device, host or web origin never reach the dev server', async t => {
    let calls = 0;
    const { url } = await site(t, (_, res) => { calls++; res.end(); });
    const target = await upstream(url);
    const other = await listen(url, target, loopback, { ip: '192.0.2.5' });
    t.after(() => other.dispose());
    await assert.rejects(request(other.link), /ECONNRESET|socket hang up/);
    const preview = await listen(url, target, loopback, device);
    t.after(() => preview.dispose());
    for (const headers of [{ Host: url.host }, { Origin: 'https://example.com' }, { 'Sec-Fetch-Site': 'cross-site' }]) {
        assert.equal((await request(preview.link, headers)).code, 403);
    }
    assert.equal(calls, 0);
    const nav = { 'Sec-Fetch-Site': 'cross-site', 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'document' };
    assert.equal((await request(preview.link, nav)).code, 200);
    assert.equal(calls, 1);
});

test('live reload passes initial and subsequent data in both directions and disconnects on stop', { timeout: 5000 }, async t => {
    const { server, url } = await site(t);
    server.on('upgrade', (req, socket, head) => {
        assert.equal(req.headers.host, url.host);
        assert.equal(req.headers.origin, url.origin);
        assert.equal(req.url, '/hmr?view=test');
        socket.write('HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Protocol: vite-hmr\r\n\r\nready');
        if (head.length) socket.write(head);
        socket.pipe(socket);
    });
    const preview = await listen(url, await upstream(url), loopback, device);
    t.after(() => preview.dispose());
    const phone = new URL(preview.link);
    const socket = net.createConnection(Number(phone.port), loopback);
    t.after(() => socket.destroy());
    let data = '';
    socket.on('data', chunk => { data += chunk; });
    socket.write(`GET /hmr?view=test HTTP/1.1\r\nHost: ${phone.host}\r\nOrigin: ${phone.origin}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\nfirst`);
    while (!data.endsWith('first')) await once(socket, 'data');
    assert.match(data, /101 Switching Protocols/);
    assert.match(data, /Sec-WebSocket-Protocol: vite-hmr\r\n\r\nreadyfirst/);
    socket.write('next');
    while (!data.endsWith('next')) await once(socket, 'data');
    const closed = once(socket, 'close');
    preview.dispose();
    await closed;
    await assert.rejects(request(phone), /ECONNREFUSED/);
    assert.equal(server.listening, true);
});

test('a replaced device, a disconnected network or the eight-hour limit ends the session', async t => {
    const { url } = await site(t, (_, res) => res.end());
    const session = { host: loopback, devices: [device] };
    const timers = new Map();
    const sandbox = {
        module: {}, require, URL, status: session,
        setTimeout: (callback, ms) => timers.set(ms, callback) && ms,
        setInterval: (callback, ms) => timers.set(ms, callback) && ms,
        clearTimeout: ms => timers.delete(ms), clearInterval: ms => timers.delete(ms),
    };
    vm.runInNewContext(fs.readFileSync(file, 'utf8') + '\nnetwork = async () => status;', sandbox);
    const { start } = sandbox.module.exports;
    await assert.rejects(start(url, { ...device, id: 'old' }), /Gerät/);
    for (const next of [{ ...session, devices: [{ ...device, id: 'another' }] }, { ...session, host: '192.0.2.5' }, session]) {
        sandbox.status = session;
        const stopped = [];
        const preview = await start(url, device, reason => stopped.push(reason));
        t.after(() => preview.dispose());
        await timers.get(60000)();
        assert.equal((await request(preview.link)).code, 200);
        sandbox.status = next;
        await timers.get(next === session ? 8 * 3600000 : 60000)();
        assert.equal(timers.size, 0);
        preview.dispose();
        assert.equal(stopped.length, 1);
        assert.match(stopped[0], next === session ? /acht Stunden/ : /Tailscale/);
        await assert.rejects(request(preview.link), /ECONNREFUSED/);
    }
});

test('workspace preview validates the port and handles missing Tailscale without starting anything', () => {
    const command = path.resolve(__dirname, '../workspaces/workspace');
    const run = port => execFileSync(command, ['preview', port], {
        env: { ...process.env, VIBECODE_TAILSCALE: '' }, stdio: 'pipe',
    });
    assert.throws(() => run('22'), /1024 bis 65535/);
    assert.throws(() => run('5173'), /Tailscale/);
});
