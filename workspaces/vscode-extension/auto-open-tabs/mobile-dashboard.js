const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { randomUUID } = require("node:crypto");
const preview = require("./mobile-preview");
const { discover } = require("./mobile-projects");

const PORT = 47831;
const RETRY_MS = 10000;

function pairing(network, device, scope) {
    if (!network.machine || !device?.id || !network.devices.some(d => d.id === device.id)) {
        throw new Error("Die Tailscale-Geräte konnten nicht eindeutig erkannt werden.");
    }
    return { machine: network.machine, owner: network.owner, device: device.id, scope };
}

function authorized(pair, network) {
    if (!pair.machine || pair.machine !== network.machine || pair.owner !== network.owner) return;
    return network.devices.find(device => device.id === pair.device);
}

// Jeder Dev-Server behält einen eigenen Ursprung, damit absolute Pfade und Hot Reload funktionieren.
async function serve(host, device, scan, port = PORT, resume = new Map()) {
    const page = fs.readFileSync(path.join(__dirname, "mobile-dashboard.html"), "utf8");
    const projects = new Map();
    let closed = false;
    let pending;

    function remove(key, item) {
        projects.delete(key);
        item.proxy?.dispose();
    }

    async function update() {
        let found;
        try {
            found = await scan();
        } catch (error) {
            projects.forEach((item, key) => remove(key, item));
            throw error;
        }
        if (closed) return;
        const live = new Set();
        for (const project of found) {
            const key = [project.pid, project.hostname, project.port].join("/");
            live.add(key);
            if (!projects.has(key)) projects.set(key, { project, key, id: randomUUID() });
        }
        for (const [key, item] of projects) if (!live.has(key)) remove(key, item);
        // Nach einem kurzen Netzausfall dieselbe Adresse nur für denselben laufenden Prozess übernehmen.
        const previous = [...resume];
        resume.clear();
        await Promise.all(previous.map(async ([key, port]) => {
            const item = projects.get(key);
            if (!item) return;
            try { await open(item, port); } catch { /* Belegter Port: beim nächsten Antippen einen neuen anfordern. */ }
        }));
    }

    function refresh() {
        if (!pending) pending = update().finally(() => { pending = undefined; });
        return pending;
    }

    async function open(item, preferredPort = 0) {
        const { hostname, port, pid } = item.project;
        const url = new URL(`http://localhost:${port}/`);
        const proxy = await preview.listen(url, { hostname, port, agent: false }, host, device, { port: preferredPort, pid });
        if (closed || projects.get(item.key) !== item) {
            proxy.dispose();
            throw new Error("Projekt beendet");
        }
        item.proxy = proxy;
        return proxy;
    }

    async function handle(request, response) {
        response.setHeader("Cache-Control", "no-store");
        response.setHeader("Referrer-Policy", "no-referrer");
        response.setHeader("X-Content-Type-Options", "nosniff");
        if (!preview.localOrigin(request)) return response.writeHead(403).end();
        if (request.method !== "GET") return response.writeHead(405).end();
        if (request.url === "/") {
            const nonce = randomUUID();
            return response.writeHead(200, {
                "Content-Type": "text/html; charset=utf-8",
                "Content-Security-Policy": `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`,
            }).end(page.replaceAll("NONCE", nonce));
        }
        if (request.url === "/projects") {
            await refresh();
            const list = [...projects.values()].map(({ id, project: { name, kind, port } }) => ({ id, name, kind, port }));
            return response.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(list));
        }
        // Die Anfrage enthält nur eine vom Mac vergebene ID, keine Zieladresse oder Portnummer.
        const item = [...projects.values()].find(p => request.url === "/open/" + p.id);
        if (!item) {
            if (/^\/open\/[a-f0-9-]{36}$/.test(request.url)) return response.writeHead(303, { Location: "/" }).end();
            return response.writeHead(404).end();
        }
        await refresh();
        if (closed || projects.get(item.key) !== item) return response.writeHead(303, { Location: "/" }).end();
        if (!item.proxy && !item.opening) item.opening = open(item).finally(() => { item.opening = undefined; });
        const proxy = item.proxy || await item.opening;
        response.writeHead(302, { Location: proxy.link }).end();
    }

    const server = http.createServer((request, response) => {
        handle(request, response).catch(() => {
            if (response.destroyed || response.headersSent) return;
            response.writeHead(503, { "Content-Type": "text/plain; charset=utf-8" })
                .end("Vorschau nicht verfügbar. Zur Übersicht zurückkehren und erneut versuchen.");
        });
    });
    const base = await preview.bindPrivate(server, host, port, device);
    return {
        link: base.link,
        async check() {
            if (resume.size || [...projects.values()].some(p => p.proxy)) await refresh();
        },
        dispose(remember = false) {
            closed = true;
            base.dispose();
            for (const [key, item] of projects) {
                if (remember && item.proxy) resume.set(key, Number(new URL(item.proxy.link).port));
                remove(key, item);
            }
        },
    };
}

// Die Auswahl überlebt einen Verbindungsabbruch. Erst nach erneuter Identitätsprüfung binden.
function controller(pair, scan, onState, readNetwork = preview.network, port = PORT) {
    let board, binding, pending;
    let disposed = false;
    const resume = new Map();

    function pause() {
        board?.dispose(!disposed);
        board = undefined;
    }

    async function check() {
        try {
            const network = await readNetwork();
            if (disposed) return;
            const device = authorized(pair, network);
            if (!device) throw new Error("Auf das gekoppelte Gerät warten");
            const key = network.host + "/" + device.ip;
            if (binding !== key) pause();
            if (!board) {
                const next = await serve(network.host, device, scan, port, resume);
                if (disposed) return next.dispose();
                board = next;
                binding = key;
            }
            await board.check();
            if (!disposed) onState({ link: board.link, name: device.name });
        } catch (error) {
            pause();
            if (!disposed) onState({ busy: error.code === "EADDRINUSE", message: error.message });
        }
    }

    function refresh() {
        if (!disposed && !pending) pending = check().finally(() => { pending = undefined; });
        return pending;
    }

    return { refresh, dispose() { disposed = true; pause(); } };
}

async function main(args) {
    const here = args.includes("--here");
    const names = args.filter(arg => arg !== "--here");
    if (names.length > 1 || names.some(name => name.startsWith("-"))) {
        throw new Error("Aufruf: workspace preview home [Gerätename] [--here]");
    }
    const current = await preview.network();
    const device = preview.chooseDevice(current.devices, names[0]);
    const roots = here ? [fs.realpathSync(process.cwd())] : undefined;
    const pair = pairing(current, device, here ? "here" : "all");
    let last = "", busy = false;
    const home = controller(pair, () => discover(roots), state => {
        busy = state.busy;
        const text = state.link || (state.busy ? `Port ${PORT} belegt` : "Warte auf Tailscale und das gewählte Gerät …");
        if (text !== last) console.log(text);
        last = text;
    });
    console.log(`Handy-Übersicht · ${here ? "dieser Ordner" : "alle erkannten Web-Dev-Server"} · Ctrl+C beendet die Freigabe`);
    await home.refresh();
    if (busy) throw new Error("Vorhandene Übersicht beenden oder im laufenden VibeCode-Fenster den Link kopieren.");
    setInterval(home.refresh, RETRY_MS);
}

if (require.main === module) main(process.argv.slice(2)).catch(error => {
    console.error("Handy-Übersicht: " + error.message);
    process.exitCode = 1;
});

module.exports = { PORT, pairing, authorized, serve, controller };
