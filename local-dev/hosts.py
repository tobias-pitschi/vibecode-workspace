#!/usr/bin/env python3
"""LLM runtimes for local models (hosts.json): what is installed, install or remove it, enter it in the Local Dev configuration.

    hosts.py list                  JSON for the window (reads files only: no program call, no network, fast enough for every redraw)
    hosts.py check ID              can ID be installed here? (no side effects; the window asks before opening a Terminal)
    hosts.py install ID            run the official installer, then `add` (meant for a Terminal)
    hosts.py check-remove ID       can ID be removed now? (no side effects)
    hosts.py remove ID             uninstall it the way it was installed; downloaded models and the profile stay (meant for a Terminal)
    hosts.py add ID                copy the profile from local-ai.example.json into local-ai.json if it is missing
    hosts.py executable ID         path of the installed program, for launcher.zsh
    hosts.py models magnitude      downloaded model IDs, one per line (reads files only)
    hosts.py pull magnitude [NAME] download a model and wait for it; without NAME it shows what fits this Mac and asks

The catalog is hosts.json. The window passes only an ID, never a command or URL. Ollama's own models are in models.py.

Standard library only (Python 3.9 is enough). Reads the same local-ai.json as launcher.zsh (LOCAL_DEV_CONFIG_FILE overrides it).
"""
import ctypes
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import models

HERE = Path(__file__).resolve().parent
MAGNITUDE_HEALTH = 'http://127.0.0.1:10100/health'
STOP_TIMEOUT = 10
START_TIMEOUT = 180                 # the first start fetches Magnitude's own engine
MEASURE_TIMEOUT = 300               # recommendations stay empty until Magnitude has measured this Mac
OPTIMIZE_TIMEOUT = 300
APPEAR_TIMEOUT = 20                 # a model may take a moment to show up in `models list` after `models pull`
POLL = float(os.environ.get('LOCAL_DEV_HOSTS_POLL_SECONDS') or 2)
SETTLE = 5 * POLL                   # recommendations arrive in batches, the small models last
# Passed as one argument, never through a shell: no leading "-", no spaces or control characters.
MODEL = re.compile(r'[A-Za-z0-9][!-~]{0,300}')
# Files next to a model that are not a model: image input, drafters, and every part of a split model except the first.
NOT_A_MODEL = re.compile(r'mmproj|draft|-(?!0*1-of-)\d+-of-\d+\.gguf$', re.IGNORECASE)


def catalog():
    return (models.read_json(HERE / 'hosts.json') or {}).get('hosts') or []


def host_by_id(host_id):
    for host in catalog():
        if host['id'] == host_id:
            return host
    raise ValueError(f'Unbekannte LLM-Runtime „{host_id}“.')


def located(path):
    """A catalog path on this Mac: "~" is the home folder, everything else is absolute."""
    return os.path.expanduser(path) if path.startswith('~') else models.SYSTEM_ROOT + path


def executable(host):
    if host['id'] == 'ollama':
        return models.resolve_executable(None)
    for candidate in host['executables']:
        found = models.resolve_executable(located(candidate))
        if found:
            return found
    return shutil.which(host['id'])


def brew():
    return shutil.which('brew', path=os.pathsep.join(models.EXTRA_BIN_DIRS))


def blocked(host):
    """Why the install button cannot work on this Mac, or ''."""
    return 'Homebrew fehlt, bitte von der Webseite laden' if 'cask' in host['install'] and not brew() else ''


def configured(host):
    if host['id'] == 'ollama':
        return models.ollama_provider()[0] is not None                  # by type, as models.py reads it; the profile may have any name
    providers = (models.read_json(models.config_path()) or {}).get('providers')
    return isinstance(providers, dict) and host['id'] in providers


def magnitude_models():
    """Downloaded models as Magnitude names them (hf:OWNER/REPO/FILE), from its Hugging Face style folder."""
    hub = Path.home() / '.magnitude' / 'models' / 'hub'
    found = set()
    for path in hub.glob('models--*--*/snapshots/*/**/*.gguf'):
        repository, _, _, *file = path.relative_to(hub).parts
        name = '/'.join(file)
        if path.is_file() and not NOT_A_MODEL.search(name):
            found.add('hf:' + '/'.join(repository.split('--', 2)[1:]) + '/' + name)
    return sorted(found, key=str.casefold)


def listing():
    result = []
    for host in catalog():
        install = host['install']
        item = {'id': host['id'], 'name': host['name'], 'note': host['note'], 'homepage': host['homepage'],
                'changes': host['changes'], 'source': install.get('script') or f'brew install --cask {install["cask"]}',
                'installed': executable(host) is not None, 'configured': configured(host), 'blocked': blocked(host),
                'removes': [text for text, _, _ in removal(host)], 'keeps': host['keeps']}
        if host.get('models'):
            item['models'] = magnitude_models()
        result.append(item)
    return {'available': True, 'hosts': result}


def add(host):
    """Copy the provider profile from the example. An existing profile and the current selection stay as they are."""
    path = models.config_path().resolve()
    if configured(host):
        return f'{host["name"]} steht bereits in Local Dev.'
    data = models.read_json(path)
    if data is None or not isinstance(data.get('providers'), dict):
        raise ValueError('Die Local-Dev-Konfiguration ist nicht lesbar. Öffne Local Dev und richte es neu ein.')
    data['providers'][host['id']] = models.read_json(HERE / 'local-ai.example.json')['providers'][host['id']]
    handle, temporary = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as file:
            file.write(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
    return f'{host["name"]} steht jetzt in Local Dev.'


def run_script(url):
    # Never `curl | sh`: a broken download would run half a script or end as success.
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / 'install.sh'
        if subprocess.run(['curl', '--fail', '--silent', '--show-error', '--location', '--proto', '=https', '--proto-redir', '=https',
                           '--max-time', '60', '--output', str(script), url]).returncode:
            raise ValueError(f'Der Installer konnte nicht geladen werden: {url}')
        if not script.read_bytes().startswith(b'#!'):
            raise ValueError(f'Unter {url} liegt kein Installer. Es wurde nichts ausgeführt.')
        return subprocess.run(['/bin/sh', str(script)]).returncode


def install(host):
    if executable(host) is None:
        if blocked(host):
            raise ValueError(blocked(host) + f': {host["homepage"]}')
        steps = host['install']
        print(f'→ {host["name"]} wird installiert', flush=True)
        code = run_script(steps['script']) if 'script' in steps else subprocess.run([brew(), 'install', '--cask', steps['cask']]).returncode
        if code or executable(host) is None:
            raise ValueError(f'{host["name"]} wurde nicht installiert (Status {code}). Die Meldung darüber nennt den Grund.')
        if steps.get('open'):
            subprocess.run(['open', '-a', steps['open']])
    print('✓ ' + add(host))


# --- Remove. Apps and folders go to the Trash; only Homebrew deletes, and only its own package. ----------------------------------

def removal(host):
    """What is there of this runtime, however it was installed: [(text for people, path, Homebrew arguments or None)]."""
    known, program, found = host['remove'], brew(), []
    for kind, folder in (('formula', 'Cellar'), ('cask', 'Caskroom')):
        package = Path(program).parent.parent / folder / known[kind] if program and kind in known else None
        if package and package.is_dir():
            found.append((f'Homebrew-Paket {known[kind]}', package, ['uninstall', '--force', f'--{kind}', known[kind]]))
    return found + [(path, Path(located(path)), None) for path in known['paths'] if os.path.lexists(located(path))]


def check_remove(host):
    if not removal(host):
        found = executable(host)
        raise ValueError(f'{host["name"]} liegt unter {found} und wurde auf eigenem Weg installiert. Entferne es so, wie du es installiert hast.'
                         if found else f'{host["name"]} ist nicht installiert.')
    session = subprocess.run(['/bin/zsh', str(HERE / 'launcher.zsh'), '--active-session'], capture_output=True, text=True, timeout=10,
                             stdin=subprocess.DEVNULL)
    provider = session.stdout.split('\t')[0] if session.returncode == 0 else None
    if provider and provider == (models.ollama_provider()[0] if host['id'] == 'ollama' else host['id']):
        raise ValueError(f'{host["name"]} läuft gerade in Local Dev. Beende zuerst die Sitzung.')


def stop_processes(folder):
    """End this user's programs that run from inside `folder` (the app itself, a service in the background)."""
    inside = os.path.realpath(folder) + os.sep
    libproc = ctypes.CDLL('/usr/lib/libproc.dylib')                     # `ps` shows the name a program gave itself, not its file

    def program(pid):
        buffer = ctypes.create_string_buffer(4096)
        return os.fsdecode(buffer.value) if libproc.proc_pidpath(pid, buffer, len(buffer)) > 0 else ''

    def running():
        pids = subprocess.run(['ps', '-xo', 'pid='], capture_output=True, text=True).stdout.split()
        return [pid for pid in map(int, pids) if program(pid).startswith(inside)]
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        pids = running()
        if not pids:
            return
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        time.sleep(0.5)
    raise ValueError(f'Ein Programm aus {folder} läuft noch. Beende es und versuche es erneut.')


def remove(host):
    check_remove(host)
    trash = shutil.which('trash', path=models.SYSTEM_ROOT + '/usr/bin')
    for text, path, arguments in removal(host):
        if not os.path.lexists(path):
            continue                                                    # the app went with its Homebrew package
        print(f'→ {text} wird entfernt', flush=True)
        if arguments and (Path.home() / 'Library' / 'LaunchAgents' / f'homebrew.mxcl.{path.name}.plist').exists():
            subprocess.run([brew(), 'services', 'stop', path.name])     # otherwise macOS keeps starting it
        stop_processes(path)
        if not arguments and not trash:
            raise ValueError(f'Dieses macOS hat keinen Befehl für den Papierkorb. Lege {path} im Finder selbst hinein.')
        code = subprocess.run([brew(), *arguments] if arguments else [trash, str(path)]).returncode
        if code or os.path.lexists(path):
            raise ValueError(f'{text} wurde nicht entfernt (Status {code}). Die Meldung darüber nennt den Grund.')
    left = executable(host)
    if left:
        raise ValueError(f'Entfernt, aber {host["name"]} liegt noch einmal unter {left}. Entferne es so, wie du es installiert hast.')
    link = located(host['remove'].get('link') or '')
    if link and os.path.islink(link) and not os.path.exists(link):
        print(f'  Übrig ist ein toter Link, er stört nicht. Weg damit: sudo rm {link}')
    print(f'✓ {host["name"]} ist entfernt. Geblieben: {host["keeps"]}')


# --- Magnitude: download a model. Its model commands need the running service. --------------------------------------------------

def healthy(url):
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


@contextmanager
def magnitude_service(cli):
    """Use the running service, or run one for as long as this download takes."""
    profile = ((models.read_json(models.config_path()) or {}).get('providers') or {}).get('magnitude') or {}
    url = profile.get('health_url') or MAGNITUDE_HEALTH
    if healthy(url):
        yield
        return
    print('→ Magnitude startet (beim ersten Mal dauert das etwas)', flush=True)
    # Its own session: Ctrl-C must reach only this script, which still needs the service to cancel the download.
    process = subprocess.Popen([cli, 'serve'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True)
    try:
        deadline = time.monotonic() + START_TIMEOUT
        while not healthy(url):
            if process.poll() is not None or time.monotonic() > deadline:
                raise ValueError('Magnitude ist nicht gestartet. Prüfe es im Terminal mit: magnitude serve')
            time.sleep(POLL)
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()


def magnitude(cli, *args):
    try:
        result = subprocess.run([cli, 'models', *args, '--json'], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        data = json.loads(result.stdout)
    except (ValueError, subprocess.TimeoutExpired):
        raise ValueError('Magnitude hat keine lesbare Antwort gegeben.') from None
    if result.returncode or 'error' in data:
        raise ValueError('Magnitude: ' + str((data.get('error') or {}).get('message') or f'Status {result.returncode}'))
    return data


def choose_model(cli):
    print('→ Magnitude misst diesen Mac und sucht passende Modelle (beim ersten Mal einige Minuten)', flush=True)
    offers, changed = magnitude(cli, 'recommend').get('models') or [], time.monotonic()
    deadline = changed + MEASURE_TIMEOUT
    while time.monotonic() < deadline and (not offers or time.monotonic() - changed < SETTLE):
        time.sleep(POLL)
        latest = magnitude(cli, 'recommend').get('models') or []
        if len(latest) != len(offers):
            offers, changed = latest, time.monotonic()
    offers = [offer['model'] for offer in offers]
    print(f'\n{"Empfohlen für diesen Mac" if offers else "Magnitude hat noch keine Empfehlung"} (frei auf der Festplatte: {shutil.disk_usage(Path.home()).free / 1e9:.0f} GB):')
    for number, model in enumerate(offers, 1):
        print(f'  {number}) {model["presentation"]["displayName"]}  {model["storageBytes"] / 1e9:.1f} GB')
    try:
        answer = input('\nNummer, Hugging-Face-Name (besitzer/repo:Q4_K_M) oder leer zum Abbrechen: ').strip()
    except EOFError:
        answer = ''
    if answer.isdigit() and 1 <= int(answer) <= len(offers):
        return offers[int(answer) - 1]['modelId']
    return answer


def wait_for_model(cli, model_id):
    started, optimizing = time.monotonic(), None
    while True:
        state = next((m.get('acquisitionState') or {} for m in magnitude(cli, 'list')['models'] if m['modelId'] == model_id), {})
        tag = state.get('_tag', 'NotInstalled')
        if tag == 'Installing':
            progress = state.get('progress') or {}
            done, total = progress.get('completedBytes') or 0, progress.get('totalBytes') or 0
            text = f'{done / 1e9:.1f} von {total / 1e9:.1f} GB ({done * 100 // total} %)' if total else 'wird vorbereitet'
        elif tag == 'Optimizing' and (optimizing is None or time.monotonic() - optimizing < OPTIMIZE_TIMEOUT):
            optimizing = optimizing or time.monotonic()
            text = 'geladen, wird an diesen Mac angepasst'
        elif tag == 'NotInstalled' and time.monotonic() - started < APPEAR_TIMEOUT:
            text = 'wird vorbereitet'
        elif tag in ('InstallFailed', 'NotInstalled', 'Unavailable'):
            failure = state.get('failure') or {}
            reason = {'InsufficientDiskSpace': 'Der Platz auf der Festplatte reicht nicht.', 'NetworkUnavailable': 'Keine Verbindung.',
                      'HuggingFaceAccessRequired': 'Hugging Face verlangt für dieses Modell eine Anmeldung.'}.get(
                          failure.get('_tag'), failure.get('message') or failure.get('_tag') or 'abgebrochen')
            raise ValueError(f'Das Modell wurde nicht geladen: {reason}')
        else:
            print(f'\r\033[K✓ {model_id} ist bereit')
            return
        print(f'\r\033[K  {text}', end='', flush=True)
        time.sleep(POLL)


def pull(host, name):
    cli = executable(host)
    if cli is None:
        raise ValueError(f'{host["name"]} ist nicht installiert.')
    if not host.get('models'):
        raise ValueError(f'Modelle für {host["name"]} lädt models.py.')
    with magnitude_service(cli):
        name = name or choose_model(cli)
        if not name:
            print('Abgebrochen, es wurde nichts geladen.')
            return
        if not MODEL.fullmatch(name):
            raise ValueError('Ungültiger Modellname. Beispiel: besitzer/repo:Q4_K_M')
        reply = magnitude(cli, 'pull', name)
        model_id = reply.get('modelId') or (reply.get('added') or {}).get('modelId')
        if not model_id:
            raise ValueError(f'„{name}“ ist nicht eindeutig. Gib die Variante mit an, zum Beispiel {name}:Q4_K_M.')
        print(f'→ Lade {model_id} (Abbrechen mit Ctrl-C)', flush=True)
        try:
            wait_for_model(cli, model_id)
        except KeyboardInterrupt:
            subprocess.run([cli, 'models', 'cancel', model_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            raise ValueError('Abgebrochen.') from None


def main(argv):
    command, host_id, name = (argv + [None] * 3)[:3]
    signal.signal(signal.SIGHUP, signal.default_int_handler)            # closing the Terminal window cleans up like Ctrl-C
    try:
        if argv == ['list']:
            print(json.dumps(listing(), ensure_ascii=False))
        elif len(argv) == 2 and command in ('check', 'install', 'check-remove', 'remove', 'add', 'executable', 'models') or len(argv) in (2, 3) and command == 'pull':
            host = host_by_id(host_id)
            if command == 'check':
                if executable(host) is None and blocked(host):
                    raise ValueError(blocked(host))
                print('ok')
            elif command == 'install':
                install(host)
            elif command == 'check-remove':
                check_remove(host)
                print('ok')
            elif command == 'remove':
                remove(host)
            elif command == 'add':
                print(add(host))
            elif command == 'executable':
                found = executable(host)
                if found is None:
                    raise ValueError(f'{host["name"]} ist nicht installiert.')
                print(found)
            elif command == 'models':
                for model in magnitude_models() if host.get('models') else []:
                    print(model)
            else:
                pull(host, name)
        else:
            print('Aufruf: hosts.py list | check ID | install ID | check-remove ID | remove ID | add ID | executable ID | models ID | pull ID [NAME]', file=sys.stderr)
            return 2
    except ValueError as exc:
        print(f'\n× {exc}' if command in ('install', 'remove', 'pull') else f'× {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\n× Abgebrochen.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
