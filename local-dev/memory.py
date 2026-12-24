#!/usr/bin/env python3
"""What uses memory right now, what a start could end, and which context the model would then have. For launcher.zsh:

    memory.py offer [--dialog OSASCRIPT] [--provider ID] --model NAME [--limit TOKENS] [--token-bytes N] [--magnitude CLI] [--server PID]

Prints the overview to stderr. With --dialog it also asks, ends the chosen programs outside of apps itself, and prints to stdout what launcher.zsh
has to do: `app<TAB>NAME` for an app to close (it reopens it after the stop), `again` when something was chosen and asking again makes sense.

Standard library only (Python 3.9 is enough). macOS only: launcher.zsh does not call it elsewhere.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

import hosts

GB = 1e9
# Share of the RAM that stays free for macOS and growing programs. Measured on 32 GB: with 6.8 GB left after loading, Magnitude
# still had to unload its model during the session.
RESERVE = 0.2
OVERHEAD = 1.1                      # buffers next to the weights, for servers that do not name their need
SMALLEST = 0.2 * GB                 # smaller ones are not worth a line
SHELLS = {'zsh', 'bash', 'sh', 'fish', 'login', 'tmux', 'screen', 'sshd', 'sudo'}
AGENTS = {'claude', 'codex'}         # what they started (a dev server) is a line of its own: ending it must not cost the session
SYSTEM = ('/System/', '/usr/libexec/', '/usr/sbin/', '/Library/Apple/')
STOP_TIMEOUT = 5
ASK = '''function run(argv) {
    const app = Application.currentApplication();
    app.includeStandardAdditions = true;
    const items = JSON.parse(argv[1]);
    const chosen = app.chooseFromList(items, {
        withTitle: "VibeCode Local AI · Arbeitsspeicher", withPrompt: argv[0], multipleSelectionsAllowed: true, emptySelectionAllowed: true,
        okButtonName: "Auswahl beenden", cancelButtonName: "Weiter"
    });
    return JSON.stringify(chosen === false ? [] : chosen);
}'''


def gb(size):
    return f'{size / GB:.1f} GB'.replace('.', ',')


def number(value):
    return f'{value:,}'.replace(',', '.')


def physical():
    return int(os.environ.get('LOCAL_DEV_MEMORY_BYTES') or hosts.output('sysctl', '-n', 'hw.memsize') or 0)


def available():
    """RAM a model can get without swapping: everything except what programs, the kernel and the compressor hold (file cache can go)."""
    text = hosts.output('vm_stat')
    page = int((re.search(r'page size of (\d+)', text) or [0, 0])[1])
    pages = {name: int(count) for name, count in re.findall(r'^"?([^":\n]+)"?: +(\d+)\.', text, re.MULTILINE)}
    used = pages.get('Anonymous pages', 0) - pages.get('Pages purgeable', 0) + pages.get('Pages wired down', 0) \
        + pages.get('Pages occupied by compressor', 0)
    return max(physical() - used * page, 0) if page and used else 0


# --- What uses memory ----------------------------------------------------------------------------------------------------------

def processes():
    """{pid: (parent, start time, path, has a terminal)} of this user."""
    lines = re.findall(r'^ *(\d+) +(\d+) +(\S+) +(\S+ +\S+ +\S+ +[\d:]+ +\d+) +(.+)$',
                       hosts.output('/usr/bin/env', 'LC_ALL=C', 'ps', '-xo', 'pid=,ppid=,tty=,lstart=,comm='), re.MULTILINE)
    return {int(pid): (int(parent), start, path, tty != '??') for pid, parent, tty, start, path in lines}


def program(path):
    return os.path.basename(path).lstrip('-')


def groups(table, server=0):
    """{pid: [pids]}: programs outside of apps, each with everything it started. Not Local Dev itself, not its server."""
    def outside(pid):
        path = table[pid][2].replace('/Python.app/', '/')               # Apple's and python.org's Python run from inside such a folder
        return '.app/' not in path and not path.startswith(SYSTEM) and program(path) not in SHELLS

    def root(pid):
        top, seen = pid, set()
        while pid in table and pid not in seen:
            seen.add(pid)
            if outside(pid):
                if pid != top and program(table[pid][2]) in AGENTS:
                    break
                top = pid
            elif program(table[pid][2]) not in SHELLS:                  # a shell in between belongs to the program that started it
                break
            pid = table[pid][0]
        return top

    own, pid = set(), os.getpid()
    while pid in table and pid not in own:
        own.add(pid)
        pid = table[pid][0]
    found = {}
    for pid in table:
        if outside(pid):
            found.setdefault(root(pid), []).append(pid)
    return {top: pids for top, pids in found.items() if not own & set(pids) and server not in pids}


def label(pid, path):
    """Program, what it runs, and its folder: `node next · demo`."""
    name = program(path)
    if re.fullmatch(r'(?i)node|bun|deno|ruby|python[\d.]*', name):
        words = hosts.output('ps', '-o', 'args=', '-p', str(pid)).split()[1:]
        script = next((word for word in words if not word.startswith('-')), '')
        name = f'{name} {os.path.basename(script)}'.strip()
    name = {'claude': 'Claude Code', 'codex': 'Codex'}.get(name, name)
    folder = re.search(r'^n(.+)$', hosts.output('lsof', '-a', '-d', 'cwd', '-p', str(pid), '-Fn'), re.MULTILINE)
    folder = os.path.basename(folder[1]) if folder else ''
    return f'{name} · {folder}' if folder else name


def consumers(server=0):
    """([what can be ended], [(name, bytes) of what stays]), the largest first."""
    table = processes()
    ends, stays = [], []
    for name, size in hosts.running_apps().items():
        if name in hosts.KEEP_OPEN:
            stays.append((name, size))
        else:
            ends.append({'app': name, 'size': size, 'label': name})
    for top, pids in groups(table, server).items():
        size = sum(map(hosts.footprint, pids))
        if size >= SMALLEST:
            ends.append({'pids': {pid: table[pid][1] for pid in pids}, 'size': size, 'label': label(top, table[top][2]) + (' (Terminal)' if table[top][3] else ' (Hintergrund)')})
    return ([entry for entry in sorted(ends, key=lambda entry: -entry['size']) if entry['size'] >= SMALLEST],
            [entry for entry in sorted(stays, key=lambda entry: -entry[1]) if entry[1] >= SMALLEST])


def end(pids):
    """Ask these processes to end; True when all did. A PID that belongs to another process by now is left alone."""
    def alive():
        table = processes()
        return [pid for pid, start in pids.items() if pid in table and table[pid][1] == start]
    for pid in alive():
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + STOP_TIMEOUT
    while alive():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.2)
    return True


# --- What the model needs ------------------------------------------------------------------------------------------------------

def need(model, token_bytes=0, magnitude=None, provider=None):
    """(bytes without context, bytes per token); 0 = unknown."""
    if magnitude:
        try:
            rungs = sorted((rung['tokens'], rung['memoryBytes'])
                           for rung in json.loads(hosts.output(magnitude, 'models', 'context', model, '--json'))['rungs'])
            (few, small), (many, large) = rungs[0], rungs[-1]
            per_token = (large - small) / (many - few) if many > few else 0
            return small - few * per_token, per_token
        except (ValueError, KeyError, TypeError, IndexError):
            pass                                                        # then the size of its files has to do
    # Runtimes share stores, so the store of this provider goes first and any other one counts too.
    sizes = sorted((entry['store'] != provider, entry['size']) for entry in hosts.model_details() if entry['name'] == model and not entry['partial'])
    return (sizes[0][1] * OVERHEAD if sizes else 0), token_bytes


def forecast(free, base, per_token, limit, reserve):
    """What a start with `free` bytes means, in one phrase."""
    if not base:
        return 'Bedarf des Modells unbekannt'
    spare = free - base - reserve
    tokens = int(spare / per_token) // 1024 * 1024 if per_token and spare > 0 else 0
    if free < base:
        return f'Modell passt nicht, es fehlen {gb(base - free)}'
    if spare <= 0 or per_token and tokens < 1024:
        return f'knapp, es fehlen {gb(max(-spare, 0.1 * GB))} Reserve'
    if not per_token:
        return f'Modell passt, {gb(spare)} Luft'
    if limit and tokens >= limit:
        return f'voller Kontext {number(limit)} Token, {gb(spare - limit * per_token)} Luft'
    return f'Kontext ca. {number(tokens)}' + (f' von {number(limit)}' if limit else '') + ' Token'


# --- Overview and question -----------------------------------------------------------------------------------------------------

def offer(options):
    ends, stays = consumers(options.server)
    free, reserve = available(), physical() * RESERVE
    if not free:
        return
    base, per_token = need(options.model, options.token_bytes, options.magnitude, options.provider)

    def after(size):
        return forecast(free + size, base, per_token, options.limit, reserve)
    head = [f'Verfügbar: {gb(free)} von {gb(physical())}' + (f' · Modell braucht ca. {gb(base)} · Reserve {gb(reserve)}' if base else ''),
            f'Jetzt: {after(0)}' + (' (das Modell kann mittendrin entladen werden)' if after(0).startswith('knapp') else '')]
    if ends and base:
        head.append(f'Wenn alles aus der Liste beendet ist: {after(sum(entry["size"] for entry in ends))}')
    if stays:
        head.append('Bleibt offen: ' + ', '.join(f'{name} {gb(size)}' for name, size in stays))
    rows = [f'{index}. {gb(entry["size"])} · {entry["label"]}' + (f' → {after(entry["size"])}' if base else '') for index, entry in enumerate(ends, 1)]
    print('\n'.join(head + ['  ' + row for row in rows]), file=sys.stderr)
    if not options.dialog or not ends:
        return

    prompt = '\n'.join(head + ['', 'Was soll beendet werden? Mehrere mit ⌘.' + (' Hinter jedem Eintrag steht die Schätzung, wenn nur er endet.' if base else ''),
                               'Apps öffnet Local Dev nach dem Stoppen wieder. Terminal- und Hintergrundprogramme nicht: laufende Arbeit darin bricht ab.'])
    answer = subprocess.run([options.dialog, '-l', 'JavaScript', '-', prompt, json.dumps(rows, ensure_ascii=False)], input=ASK, capture_output=True, text=True)
    try:
        chosen = json.loads(answer.stdout)
    except ValueError:
        chosen = []
    chosen = [entry for row, entry in zip(rows, ends) if isinstance(chosen, list) and row in chosen]
    for entry in chosen:
        if 'app' in entry:
            print(f'app\t{entry["app"]}')
        elif end(entry['pids']):
            print(f'✓ {entry["label"]} beendet', file=sys.stderr)
        else:
            print(f'! {entry["label"]} reagiert nicht und läuft weiter', file=sys.stderr)
    if chosen:
        print('again')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['offer'])
    parser.add_argument('--model', required=True)
    parser.add_argument('--provider')
    parser.add_argument('--dialog')
    parser.add_argument('--magnitude')
    for name in ('--limit', '--token-bytes', '--server'):
        parser.add_argument(name, type=int, default=0)
    offer(parser.parse_args())


if __name__ == '__main__':
    main()
