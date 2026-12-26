// Nur Web-Entwicklungsserver des angemeldeten Benutzers, keine Liste beliebiger HTTP-Dienste.
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { execFile } = require("node:child_process");
const run = require("node:util").promisify(execFile);

async function lines(executable, args) {
    try {
        return (await run(executable, args, { timeout: 4000, maxBuffer: 4194304 })).stdout.split("\n");
    } catch (error) {
        // Zwischen lsof und ps kann ein Prozess schon verschwunden sein.
        if (error.code === 1 && !error.stderr) return (error.stdout || "").split("\n");
        throw new Error("Lokale Dev-Server konnten nicht ermittelt werden.");
    }
}

function listeners(rows) {
    const sockets = [];
    let pid, command, type;
    for (const row of rows) {
        if (row[0] === "p") pid = Number(row.slice(1));
        if (row[0] === "c") command = row.slice(1);
        if (row[0] === "t") type = row.slice(1);
        const match = row.match(/^n(127\.0\.0\.1|\[::1\]|\*):(\d+)$/);
        if (!match || !/^(node|bun|deno|next-serv|npm|pnpm|vite|nuxt)/i.test(command)) continue;
        const port = Number(match[2]);
        if (port < 1024 || port > 65535) continue;
        const ipv6 = match[1] === "[::1]" || (match[1] === "*" && type === "IPv6");
        sockets.push({ pid, port, hostname: ipv6 ? "::1" : "127.0.0.1" });
    }
    return sockets;
}

function framework(command, parent = "") {
    if (/(?:^|[\s/])vite(?:\.js)?(?:\s|$)/.test(command)) return "Vite";
    if (/(?:^|[\s/])(?:storybook(?:\.js|\/(?:dist\/)?bin\/(?:dispatcher|index)\.c?js)?\s+dev|start-storybook)(?:\s|$)/.test(command)) return "Storybook";
    if (/(?:^|[\s/])next(?:\.js)?\s+dev\b/.test(command) ||
        (/^next-server\b/.test(command) && /(?:^|[\s/])next\s+dev\b/.test(parent))) return "Next.js";
    if (/(?:^|[\s/])(?:nuxt|nuxi)(?:\.m?js)?\s+dev\b/.test(command)) return "Nuxt";
    if (/(?:^|[\s/])astro(?:\.js)?\s+dev\b/.test(command)) return "Astro";
    if (/(?:^|[\s/])ng\s+serve\b/.test(command)) return "Angular";
    if (/(?:^|[\s/])(?:webpack-dev-server|webpack\s+serve|react-scripts\/scripts\/start\.js)\b/.test(command)) return "Webpack";
    if (/(?:^|[\s/])(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?dev(?:\s|$)/.test(parent)) return "Dev-Server";
}

function workspaceFolders(directory) {
    if (!fs.existsSync(directory)) return [];
    return fs.readdirSync(directory).filter(name => /^\d+\.json$/.test(name)).flatMap(name => {
        try {
            const entry = JSON.parse(fs.readFileSync(path.join(directory, name), "utf8"));
            if (entry.trusted !== true || !Number.isSafeInteger(entry.pid) || entry.pid <= 0 || entry.pid + ".json" !== name ||
                !Number.isFinite(entry.at) || Math.abs(Date.now() - entry.at) > 30000) return [];
            process.kill(entry.pid, 0);
            return entry.folders.filter(folder => path.isAbsolute(folder) && folder !== "/").map(folder => fs.realpathSync(folder));
        } catch { return []; }
    });
}

async function commands(pids) {
    const table = new Map();
    if (!pids.length) return table;
    for (const row of await lines("/bin/ps", ["-ww", "-p", pids.join(","), "-o", "pid=,ppid=,command="])) {
        const match = row.match(/^\s*(\d+)\s+(\d+)\s+(.+)$/);
        if (match) table.set(Number(match[1]), { parent: Number(match[2]), command: match[3] });
    }
    return table;
}

function htmlServer(target) {
    return new Promise(resolve => {
        const probe = http.request({
            ...target, method: "HEAD", agent: false, headers: { Host: "localhost:" + target.port, Accept: "text/html" },
        }, response => {
            response.resume();
            resolve(response.statusCode >= 200 && response.statusCode < 400 && /^text\/html\b/i.test(response.headers["content-type"]));
        });
        probe.on("error", () => resolve(false));
        probe.setTimeout(1800, () => probe.destroy());
        probe.end();
    });
}

async function discover(roots) {
    if (roots && !roots.length) return [];
    const sockets = listeners(await lines("/usr/sbin/lsof", ["-nP", "-a", "-u", String(process.getuid()), "-iTCP", "-sTCP:LISTEN", "-Fpcftn"]));
    if (!sockets.length) return [];
    const dirs = new Map();
    let pid;
    const ids = [...new Set(sockets.map(item => item.pid))];
    for (const row of await lines("/usr/sbin/lsof", ["-nP", "-a", "-p", ids.join(","), "-d", "cwd", "-Fpn"])) {
        if (row[0] === "p") pid = Number(row.slice(1));
        if (!row.startsWith("n/")) continue;
        const dir = row.slice(1);
        if (!roots || roots.some(root => dir === root || dir.startsWith(root + "/"))) dirs.set(pid, dir);
    }
    const processes = await commands([...dirs.keys()]);
    const parents = await commands([...new Set([...processes.values()].filter(p => !framework(p.command)).map(p => p.parent))]);
    const found = await Promise.all(sockets.map(async ({ pid, hostname, port }) => {
        const proc = processes.get(pid);
        if (!proc) return;
        const kind = framework(proc.command, parents.get(proc.parent)?.command);
        if (!kind || !await htmlServer({ hostname, port })) return;
        return { pid, hostname, port, kind, name: path.basename(dirs.get(pid)) };
    }));
    return found.filter(Boolean).sort((a, b) => a.name.localeCompare(b.name) || a.port - b.port);
}

module.exports = { discover, workspaceFolders, listeners, framework };
