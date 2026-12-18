'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

// Das Skript läuft als Datei, nicht über stdin: ein 100-KB-Skript in einer Pipe ließ osascript
// gelegentlich ewig in read() auf das Ende der Eingabe warten und hängte die ganze Testsuite.
function runJxa(source, args = [], options = {}) {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'jxa-'));
    const script = path.join(directory, 'script.js');
    fs.writeFileSync(script, source);
    try {
        return execFileSync('/usr/bin/osascript', ['-l', 'JavaScript', script, ...args],
            { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], timeout: 30000, ...options });
    } finally {
        fs.rmSync(directory, { recursive: true, force: true });
    }
}

module.exports = { runJxa };
