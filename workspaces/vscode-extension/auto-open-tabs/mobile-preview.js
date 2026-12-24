// Ein laufender HTTP-Dev-Server, ein eigenes Tailscale-Gerät. Kein LAN-Listener und keine dauerhafte Freigabe.
const http = require("node:http");
const net = require("node:net");
const fs = require("node:fs");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { lookup } = require("node:dns").promises;

const tailnet = new net.BlockList();
tailnet.addSubnet("100.64.0.0", 10);
const address = (node) => node.TailscaleIPs?.find((ip) => net.isIPv4(ip) && tailnet.check(ip));

function ownDevices(status) {
    const me = status.Self;
    const host = me && address(me);
    if (status.BackendState !== "Running" || !host) {
        throw new Error("Tailscale auf dem Mac verbinden und erneut versuchen.");
    }
    if (!Number.isSafeInteger(me.UserID) || me.UserID <= 0 || me.Tags?.length) {
        throw new Error("Für die Vorschau ein persönliches Tailscale-Konto verwenden.");
    }
    const devices = [];
    for (const peer of Object.values(status.Peer || {})) {
        if (!peer || peer.UserID !== me.UserID || peer.ShareeNode || peer.Tags?.length || !peer.ID) continue;
        const ip = address(peer);
        if (!ip || ip === host) continue;
        const label = peer.DNSName?.split(".")[0] || peer.HostName;
        const name = /^[\p{L}\p{N} _.'’()-]{1,63}$/u.test(label || "") ? label : ip;
        devices.push({ id: peer.ID, ip, name, mobile: /^(ios|ipados|android)$/i.test(peer.OS), online: !!peer.Online });
    }
    devices.sort((a, b) => b.mobile - a.mobile || a.name.localeCompare(b.name));
    return { host, machine: me.ID, owner: me.UserID, devices };
}

async function network() {
    const cli = process.env.VIBECODE_TAILSCALE ?? [
        "/Applications/Tailscale.app/Contents/MacOS/Tailscale", "/opt/homebrew/bin/tailscale", "/usr/local/bin/tailscale",
    ].find((file) => fs.existsSync(file));
    if (!cli) throw new Error("Tailscale auf dem Mac und dem Handy mit demselben Konto einrichten.");
    let status;
    try {
        const { stdout } = await promisify(execFile)(cli, ["status", "--json"], {
            timeout: 5000, env: { ...process.env, TAILSCALE_BE_CLI: "1" },
        });
        status = JSON.parse(stdout);
    } catch {
        throw new Error("Tailscale-Status nicht lesbar. Auf dem Mac die Verbindung prüfen.");
    }
    return ownDevices(status);
}

function localTarget(value) {
    let url;
    try {
        url = new URL(/^\d+$/.test(value) ? `http://localhost:${value}` : value);
    } catch { return; }
    if (url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname) &&
        !url.username && !url.password && Number(url.port) >= 1024) return url;
}

async function upstream(url) {
    // Vite bindet localhost oft nur auf ::1. Die geprüfte Loopback-Adresse bleibt für die Sitzung fest.
    const host = url.hostname.replace(/^\[|\]$/g, "");
    for (const { address } of await lookup(host, { all: true })) {
        if (!["::1", "127.0.0.1"].includes(address)) continue;
        const target = { hostname: address, port: Number(url.port), agent: false };
        const ready = await new Promise((resolve) => {
            const probe = http.request({ ...target, method: "HEAD", headers: { host: url.host } }, (res) => {
                res.resume();
                resolve(true);
            });
            probe.on("error", () => resolve(false));
            probe.setTimeout(3000, () => probe.destroy());
            probe.end();
        });
        if (ready) return target;
    }
    throw new Error(`Kein HTTP-Dev-Server auf Port ${url.port}. Erst „npm run dev“ starten und den angezeigten Port prüfen.`);
}

function localOrigin(request) {
    const socket = request.socket;
    const host = `${socket.localAddress}:${socket.localPort}`;
    const origin = "http://" + host;
    const headers = request.headers;
    const navigation = request.method === "GET" && headers["sec-fetch-mode"] === "navigate" &&
        headers["sec-fetch-dest"] === "document";
    if (headers.host !== host || !request.url.startsWith("/") || request.url.startsWith("//") ||
        (headers.origin && headers.origin !== origin) || (headers["sec-fetch-site"] === "cross-site" && !navigation)) return;
    return origin;
}

function forward(url, target, request, response, head) {
    const socket = request.socket;
    const origin = localOrigin(request);
    const headers = { ...request.headers };
    if (!origin || (head && headers.upgrade?.toLowerCase() !== "websocket")) {
        if (head) return socket.destroy();
        response.writeHead(403).end();
        return;
    }
    // Erst nach der Herkunftsprüfung den lokalen Host für Vite und andere Dev-Server einsetzen.
    for (const key of Object.keys(headers)) {
        if (/^(forwarded$|x-forwarded-|tailscale-|proxy-|keep-alive$|transfer-encoding$|te$|trailer$)/.test(key)) delete headers[key];
    }
    headers.host = url.host;
    if (headers.origin) headers.origin = url.origin;
    if (head) headers.connection = "Upgrade";
    else {
        delete headers.connection;
        delete headers.upgrade;
    }
    const backend = http.request({ ...target, headers, method: request.method, path: request.url });
    const fail = () => {
        if (head || response.headersSent || response.destroyed) return response.destroy();
        response.writeHead(502, { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" });
        response.end("Der Dev-Server ist gerade nicht erreichbar. Port am Mac prüfen und die Seite neu laden.");
    };
    backend.on("error", fail);
    request.on("error", () => backend.destroy());
    response.on("close", () => backend.destroy());
    backend.on("response", (res) => {
        if (head) {
            res.destroy();
            return socket.destroy();
        }
        delete res.headers.connection;
        delete res.headers["keep-alive"];
        delete res.headers["transfer-encoding"];
        const location = res.headers.location;
        if (location?.startsWith(url.origin + "/")) res.headers.location = origin + location.slice(url.origin.length);
        response.writeHead(res.statusCode, res.headers);
        res.on("error", () => response.destroy());
        res.pipe(response);
    });
    if (head) {
        // Hot Reload: auch Bytes weitergeben, die schon zusammen mit dem Upgrade eingetroffen sind.
        backend.on("upgrade", (res, peer, pending) => {
            if (socket.destroyed) return peer.destroy();
            peer.on("error", () => socket.destroy());
            socket.on("close", () => peer.destroy());
            peer.on("close", () => socket.destroy());
            socket.write("HTTP/1.1 101 Switching Protocols\r\n");
            for (let i = 0; i < res.rawHeaders.length; i += 2) {
                socket.write(res.rawHeaders[i] + ": " + res.rawHeaders[i + 1] + "\r\n", "latin1");
            }
            socket.write("\r\n");
            if (pending.length) socket.write(pending);
            if (head.length) peer.write(head);
            peer.pipe(socket).pipe(peer);
        });
        backend.end();
    } else request.pipe(backend);
}

async function bindPrivate(server, host, port, device) {
    const clients = new Set();
    server.on("connection", (socket) => {
        if (socket.remoteAddress !== device.ip) return socket.destroy();
        clients.add(socket);
        socket.on("error", () => socket.destroy());
        socket.on("close", () => clients.delete(socket));
    });
    await new Promise((resolve, reject) => {
        server.once("error", reject);
        server.listen(port, host, resolve);
    });
    return {
        link: `http://${host}:${server.address().port}/`,
        dispose() {
            if (!server.listening) return;
            server.close();
            for (const socket of clients) socket.destroy();
        },
    };
}

async function listen(url, target, host, device, { port = 0, pid } = {}) {
    function relay(req, res, head) {
        if (pid) {
            // Bei einem Prozessende auch zwischen zwei Aktualisierungen keinen Port-Nachfolger freigeben.
            try { process.kill(pid, 0); } catch { return req.socket.destroy(); }
        }
        forward(url, target, req, res, head);
    }
    const server = http.createServer(relay);
    server.on("upgrade", relay);
    const preview = await bindPrivate(server, host, port, device);
    const link = new URL(url);
    link.host = new URL(preview.link).host;
    return { ...preview, link: link.href };
}

async function start(value, device, onStop) {
    const url = localTarget(value);
    if (!url) throw new Error("Bitte einen lokalen HTTP-Dev-Server mit Port ab 1024 wählen, z. B. 5173.");
    const target = await upstream(url);
    const current = await network();
    function matches({ host, devices }) {
        return host === current.host && devices.some((d) => d.id === device.id && d.ip === device.ip);
    }
    if (!matches(current)) throw new Error("Das gewählte Gerät ist nicht mehr im eigenen Tailscale-Konto.");
    const preview = await listen(url, target, current.host, device);
    let stopped = false;
    function stop(reason) {
        if (stopped) return;
        stopped = true;
        clearInterval(check);
        clearTimeout(expiry);
        preview.dispose();
        onStop(reason);
    }
    const expiry = setTimeout(() => stop("Die acht Stunden sind abgelaufen."), 8 * 60 * 60 * 1000);
    const check = setInterval(async () => {
        try {
            if (!matches(await network())) stop("Die Tailscale-Verbindung hat sich geändert.");
        } catch (error) {
            stop(error.message);
        }
    }, 60000);
    return { link: preview.link, dispose: () => stop() };
}

function chooseDevice(devices, name) {
    const choices = devices.filter((d) => name ? d.name === name : d.mobile);
    if (!choices.length) throw new Error(name ? "Kein eigenes Gerät mit diesem Tailscale-Namen gefunden." :
        "Kein Handy gefunden. Tailscale am Handy mit demselben Konto wie auf dem Mac verbinden.");
    if (choices.length !== 1) throw new Error("Mehrere Geräte gefunden. Den eindeutigen Tailscale-Gerätenamen nach dem Port angeben.");
    return choices[0];
}

async function main(args) {
    const [port, name] = args;
    if (!/^\d+$/.test(port) || !localTarget(port) || args.length > 2) {
        throw new Error("Aufruf: workspace preview PORT [Gerätename] (Port 1024 bis 65535)");
    }
    const device = chooseDevice((await network()).devices, name);
    const preview = await start(port, device, (reason) => { if (reason) console.error(reason); });
    console.log(`Vorschau für ${device.name} · Port ${port} · maximal 8 Stunden · Ctrl+C beendet die Freigabe\n${preview.link}`);
}

if (require.main === module) main(process.argv.slice(2)).catch((error) => {
    console.error("Handy-Vorschau: " + error.message);
    process.exitCode = 1;
});

module.exports = { ownDevices, network, chooseDevice, localTarget, upstream, listen, start, bindPrivate, localOrigin };
