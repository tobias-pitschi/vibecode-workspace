#!/usr/bin/env python3
"""Discover Git checkouts on configured SSH hosts, with an offline snapshot."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from urllib.parse import quote


SCAN_SCRIPT = r'''
root=$1
case "$root" in
    '~') root=$HOME ;;
    '~/'*) root="$HOME/${root#\~/}" ;;
esac
if [ ! -d "$root" ]; then
    printf 'Suchordner existiert nicht: %s\n' "$root" >&2
    exit 2
fi
cd "$root" || exit 2
root=$(pwd -P) || exit 2
# Windows that VibeCode on this Mac shares with the owner's other Macs (written by remote.py's control terminal). Only files whose
# process is still that control terminal count: a crashed window leaves its file behind. Sent before the repositories, so a partial
# scan below does not lose them; the reader treats everything before the repositories marker as banner plus this block.
printf 'VIBECODE_SHARE_SESSIONS\000'
for file in "$HOME"/.config/vibecode-workspace/remote/share-sessions/*.json; do
    [ -f "$file" ] || continue
    pid=${file##*/}
    pid=${pid%.json}
    case "$pid" in ''|*[!0-9]*) continue ;; esac
    case "$(ps -p "$pid" -o command= 2>/dev/null)" in
        *remote.py*' control'*) head -c 16384 "$file"; printf '\000' ;;
    esac
done
printf 'VIBECODE_REMOTE_REPOS\000'
find "$root" -mindepth 1 \( -name node_modules -o -name .venv -o -name venv \
    -o -name .cache -o -name .Trash -o -name Library \) -prune \
    -o -name .git \( -type d -o -type f \) -print0 -prune
status=$?
# A partial scan must not remove previously discovered, now unreadable repos.
[ "$status" -eq 0 ] || exit 3
'''


def valid_path(value, home=False):
    return (isinstance(value, str) and bool(value) and
            (value.startswith('/') or home and (value == '~' or value.startswith('~/'))) and
            not re.search(r'[\x00-\x1f\x7f]', value) and
            not any(part in ('.', '..') for part in value.split('/')))


MAX_SESSIONS = 50


def clean_session(raw):
    """One window another Mac shares: {name, paths}, or None. Anything unexpected is dropped, never repaired."""
    if (not isinstance(raw, dict) or raw.get('version') != 1 or not isinstance(raw.get('name'), str)
            or len(raw['name']) > 60 or re.search(r'[\x00-\x1f\x7f]', raw['name'])
            or not isinstance(raw.get('paths'), list) or not 1 <= len(raw['paths']) <= 20
            or not all(valid_path(path) for path in raw['paths'])):
        return None
    return {'name': raw['name'].strip(), 'paths': list(dict.fromkeys(raw['paths']))}


def cached_session(session):
    """A session as this module stored it (clean_session's output, which has no version)."""
    return isinstance(session, dict) and clean_session({**session, 'version': 1}) == session


def parse_sessions(head):
    """The sessions block of a scan: everything before the repositories marker, after the sessions marker."""
    _banner, found, block = head.partition(b'VIBECODE_SHARE_SESSIONS\0')
    sessions = []
    for chunk in block.split(b'\0') if found else []:
        try:
            session = clean_session(json.loads(chunk.decode('utf-8')))
        except ValueError:                                   # empty, cut off at 16 KB, not UTF-8, not JSON
            continue
        if session:
            sessions.append(session)
    return sessions[:MAX_SESSIONS]


def project(host, path):
    """(name, URI) of a repository on a host, exactly as the launcher lists it."""
    # Match encodeURIComponent in remote-project.js for stable identities.
    encoded_path = quote(path, safe="/!'()*")
    return f'{Path(path).name or "Remote"} [SSH: {host}]', f'vscode-remote://ssh-remote+{host}{encoded_path}'


def location(host, root):
    if not isinstance(host, str) or re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.@-]*', host) is None:
        raise ValueError('Ungültiger SSH-Host. Bitte einen Hostalias oder user@host angeben.')
    if isinstance(root, str) and root and not root.startswith(('/', '~')):
        root = '~/' + root                                    # „code/repos“ heißt ~/code/repos: nur den Ordner tippen
    if not valid_path(root, home=True):
        raise ValueError('Suchordner muss ein Pfad sein: absolut, ~ oder relativ zum Home-Verzeichnis (z. B. code/repos).')
    return host, root.rstrip('/') or '/'


def read_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def hosts(config):
    raw = read_json(config / 'remote-hosts.json', {'version': 1, 'hosts': []})
    if not isinstance(raw, dict) or raw.get('version') != 1 or not isinstance(raw.get('hosts'), list):
        raise ValueError('Ungültige remote-hosts.json. Die Datei wurde nicht verändert.')
    entries, seen = [], set()
    for entry in raw['hosts']:
        if not isinstance(entry, dict):
            raise ValueError('Ungültiger Remote-Host-Eintrag.')
        host, root = location(entry.get('host'), entry.get('root'))
        if not isinstance(entry.get('quickOpen', False), bool):
            raise ValueError(f'Ungültiger Remote-Host-Eintrag: quickOpen muss true oder false sein ({host}).')
        if host in seen:
            raise ValueError(f'SSH-Host doppelt konfiguriert: {host}')
        seen.add(host)
        entries.append({'host': host, 'root': root, **({'quickOpen': True} if entry.get('quickOpen') else {})})
    return entries


def snapshot(config):
    raw = read_json(config / 'remote-repositories.json', {'version': 1, 'hosts': {}})
    if not isinstance(raw, dict) or raw.get('version') != 1 or not isinstance(raw.get('hosts'), dict):
        raise ValueError('Ungültiger Remote-Repository-Cache. Die Datei wurde nicht verändert.')
    for host, entry in raw['hosts'].items():
        if not isinstance(entry, dict):
            raise ValueError('Ungültiger Remote-Repository-Cache-Eintrag.')
        location(host, entry.get('root'))
        if not isinstance(entry.get('paths'), list) or any(not valid_path(p) for p in entry['paths']):
            raise ValueError('Ungültige Repository-Pfade im Remote-Cache.')
        if not isinstance(entry.get('sessions', []), list) or any(not cached_session(session) for session in entry.get('sessions', [])):
            raise ValueError('Ungültige geteilte Fenster im Remote-Cache.')
    return raw['hosts']


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def add_host(config, host, root):
    host, root = location(host, root)
    entries = hosts(config)
    old = next((entry for entry in entries if entry['host'] == host), {})        # ein neuer Ordner behält Quick-Öffnen
    entries = [entry for entry in entries if entry['host'] != host]
    entries.append({**old, 'host': host, 'root': root})
    write_json(config / 'remote-hosts.json', {'version': 1, 'hosts': entries})


def set_quick_open(config, host, enabled):
    """Switch the host's Desktop shortcut (quick open) on or off; the flag is only written when on, like the local search folders."""
    entries = hosts(config)
    entry = next((entry for entry in entries if entry['host'] == host), None)
    if entry is None:
        raise ValueError(f'Dieser SSH-Host ist nicht eingerichtet: {host}')
    entry.pop('quickOpen', None)
    if enabled:
        entry['quickOpen'] = True
    write_json(config / 'remote-hosts.json', {'version': 1, 'hosts': entries})


def remove_host(config, host):
    """Forget a host and its cached repositories; never touches the server or ~/.ssh/config."""
    entries = hosts(config)
    kept = [entry for entry in entries if entry['host'] != host]
    if len(kept) == len(entries):
        raise ValueError(f'Dieser SSH-Host ist nicht eingerichtet: {host}')
    cache = snapshot(config)
    write_json(config / 'remote-hosts.json', {'version': 1, 'hosts': kept})
    if host in cache:
        del cache[host]
        write_json(config / 'remote-repositories.json', {'version': 1, 'hosts': cache})


def scan(host, root, interactive=False):
    """(repository paths, scan was partial, windows the host shares right now)."""
    # SSH runs the remote command through a shell; quote its one variable argument.
    # The scanner itself goes over stdin and requires only POSIX sh and find remotely.
    command = ['ssh', '-T', '-o', 'ConnectTimeout=5', '-o', 'ConnectionAttempts=1',
               '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=1']
    if not interactive:
        command += ['-o', 'BatchMode=yes']
    command += ['--', host, 'sh -s -- ' + shlex.quote(root)]
    result = subprocess.run(command, input=SCAN_SCRIPT.encode(), stdout=subprocess.PIPE,
                            stderr=None if interactive else subprocess.PIPE, timeout=60 if interactive else 15)
    if result.returncode not in (0, 3):
        detail = (result.stderr or b'').decode('utf-8', errors='replace').strip()
        raise ValueError(detail or f'SSH-Suche fehlgeschlagen (Status {result.returncode}).')
    head, separator, payload = result.stdout.partition(b'VIBECODE_REMOTE_REPOS\0')
    if not separator:
        raise ValueError('Die SSH-Verbindung hat keine gültige Repository-Liste geliefert.')
    paths = []
    for marker in payload.decode('utf-8').split('\0'):
        if marker.endswith('/.git'):
            path = marker[:-5] or '/'
            if valid_path(path):
                paths.append(path)
    return sorted(set(paths)), result.returncode == 3, parse_sessions(head)


def listing(config):
    """Configured hosts with the number of repositories found last time (no SSH connection)."""
    cache = snapshot(config)
    result = []
    for entry in hosts(config):
        known = cache.get(entry['host'], {})
        count = len(known.get('paths', [])) if known.get('root') == entry['root'] else 0
        result.append({'host': entry['host'], 'root': entry['root'], 'repos': count,
                       **({'quickOpen': True} if entry.get('quickOpen') else {})})
    return result


def discover(config, cached=False, interactive=False, output=sys.stderr):
    entries, previous = hosts(config), snapshot(config)
    updated, projects = dict(previous), []

    def refresh(entry):
        host, root = entry['host'], entry['root']
        old = previous.get(host, {})
        paths = old.get('paths', []) if old.get('root') == root else []
        if cached:
            return paths, None
        try:
            found, partial, sessions = scan(host, root, interactive)
            if partial:
                print(f'Remote {host}: Suche unvollständig; bisherige Repositories bleiben erhalten.', file=output)
                found = sorted(set(paths + found))
            return found, {'root': root, 'paths': found, 'sessions': sessions}
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f'Remote {host}: {error}\nVerwende {len(paths)} zuletzt gefundene Repositories.', file=output)
            # Repositories bleiben, geteilte Fenster nicht: ein Host, den man nicht erreicht, hat nichts „gerade offen“.
            return paths, ({**old, 'sessions': []} if old.get('sessions') else None)

    # Password/key prompts in setup must happen one host at a time.
    with ThreadPoolExecutor(max_workers=1 if interactive else 4) as pool:
        for entry, (paths, fresh) in zip(entries, pool.map(refresh, entries)):
            host = entry['host']
            if fresh is not None:
                updated[host] = fresh
            projects.extend(project(host, path) for path in paths)
    if updated != previous and not cached:
        write_json(config / 'remote-repositories.json', {'version': 1, 'hosts': updated})
    return projects


def host_name(host):
    """The host without user, e.g. "studio" for user@studio.example-tailnet.ts.net (an address stays whole)."""
    name = host.rpartition('@')[2]
    return name if re.fullmatch(r'[0-9.]+', name) else name.split('.')[0]


def shared(config):
    """(label, name, URI) per repository of every window the configured hosts share, from the last scan (no SSH connection).

    The label names the window and where it is open: "Demo (studio)"; a window without a workspace name lists its repositories."""
    cache = snapshot(config)
    entries = hosts(config)
    names = [host_name(entry['host']) for entry in entries]
    labels, rows = set(), []
    for entry, name in zip(entries, names):
        host = entry['host']
        where = name if names.count(name) == 1 else host.rpartition('@')[2]
        for session in cache.get(host, {}).get('sessions', []):
            what = session['name'] or ', '.join(Path(path).name or '/' for path in session['paths'])
            base = f'{what[:57] + "…" if len(what) > 60 else what} ({where})'
            label, number = base, 2
            while label in labels:                           # two windows with one name stay two entries
                label, number = f'{base} {number}', number + 1
            labels.add(label)
            rows.extend((label, *project(host, path)) for path in session['paths'])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add')
    add.add_argument('config', type=Path)
    add.add_argument('host')
    add.add_argument('root', nargs='?', default='~')
    quick = commands.add_parser('quick')
    quick.add_argument('config', type=Path)
    quick.add_argument('host')
    quick.add_argument('mode', choices=['on', 'off'])
    removed = commands.add_parser('remove')
    removed.add_argument('config', type=Path)
    removed.add_argument('host')
    listed = commands.add_parser('list')
    listed.add_argument('config', type=Path)
    open_windows = commands.add_parser('sessions')
    open_windows.add_argument('config', type=Path)
    find = commands.add_parser('discover')
    find.add_argument('config', type=Path)
    find.add_argument('--cached', action='store_true')
    find.add_argument('--interactive', action='store_true')
    args = parser.parse_args()
    if args.command == 'add':
        add_host(args.config, args.host, args.root)
    elif args.command == 'quick':
        set_quick_open(args.config, args.host, args.mode == 'on')
    elif args.command == 'remove':
        remove_host(args.config, args.host)
    elif args.command == 'list':
        print(json.dumps(listing(args.config), ensure_ascii=False))
    elif args.command == 'sessions':
        for row in shared(args.config):
            print('\t'.join(row))
    else:
        for name, uri in discover(args.config, args.cached, args.interactive):
            print(f'{name}\t{uri}')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        print(f'Remote-Repository-Suche: {error}', file=sys.stderr)
        sys.exit(1)
