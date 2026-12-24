#!/usr/bin/env python3
"""LLM runtimes for local models (hosts.json): what is installed, install or remove it, enter it in the Local Dev configuration.

    hosts.py list                  JSON for the window (reads files only: no program call, no network, fast enough for every redraw)
    hosts.py check ID [NAME]       can ID be installed here, and is NAME a model name for it? (no side effects; asked before opening a Terminal)
    hosts.py install ID            run the official installer, then `add` (meant for a Terminal)
    hosts.py check-remove ID       can ID be removed now? (no side effects)
    hosts.py remove ID             uninstall it the way it was installed; downloaded models and the profile stay (meant for a Terminal)
    hosts.py add ID                copy the profile from local-ai.example.json into local-ai.json if it is missing
    hosts.py executable ID         path of the installed program, for launcher.zsh
    hosts.py models ID             downloaded model names, one per line (reads files only)
    hosts.py pull ID [NAME]        download a model and wait for it; without NAME it shows suggestions and asks
    hosts.py remove-model STORE NAME   delete a downloaded model; STORE is magnitude, lmstudio or huggingface (shared by MLX-LM, vLLM and others)
    hosts.py serve lmstudio PORT   run LM Studio's server in the foreground, for launcher.zsh
    hosts.py load lmstudio NAME CONTEXT   load a model into the running LM Studio under exactly this name, for launcher.zsh

The catalog is hosts.json; ID is its `id` or its `command`. The window passes only an ID, never a command or URL. Ollama's own models are
in models.py.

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
GONE_TIMEOUT = 15 * POLL            # a server that is starting or busy with a big model may miss some checks
SETTLE = 5 * POLL                   # recommendations arrive in batches, the small models last
# Passed as one argument, never through a shell: no leading "-", no spaces or control characters.
MODEL = re.compile(r'[A-Za-z0-9][!-~]{0,300}')
HUB_MODEL = re.compile(r'[A-Za-z0-9][\w.-]*/[\w.-]+', re.ASCII)
# Files next to a model that are not a model: image input, drafters, and every part of a split model except the first.
NOT_A_MODEL = re.compile(r'mmproj|draft|-(?!0*1-of-)\d+-of-\d+\.gguf$', re.IGNORECASE)


def catalog():
    return (models.read_json(HERE / 'hosts.json') or {}).get('hosts') or []


def host_by_id(host_id):
    for host in catalog():
        if host_id in (host['id'], host.get('command')):
            return host
    raise ValueError(f'Unbekannte LLM-Runtime „{host_id}“.')


def located(path):
    """A catalog path on this Mac: "~" is the home folder, everything else is absolute."""
    return os.path.expanduser(path) if path.startswith('~') else models.SYSTEM_ROOT + path


def executable(host):
    if host['id'] == 'ollama':
        return models.resolve_executable(None)
    for candidate in host.get('executables', []):                      # a path through "llmster/.." exists only while llmster does
        found = models.resolve_executable(located(candidate))
        if found:
            return found
    return models.resolve_executable(host.get('command', host['id']))


def brew():
    return shutil.which('brew', path=os.pathsep.join(models.EXTRA_BIN_DIRS))


def blocked(host):
    """Why the install button cannot work on this Mac, or ''."""
    if host.get('apple_silicon') and os.uname().machine != 'arm64':
        return 'Braucht einen Mac mit Apple-Chip'
    return 'Homebrew fehlt, bitte von der Webseite laden' if 'script' not in host['install'] and not brew() else ''


def brew_package(install):
    return ['--cask', install['cask']] if 'cask' in install else ['--formula', install['formula']]


def configured(host):
    if host['id'] == 'ollama':
        return models.ollama_provider()[0] is not None                  # by type, as models.py reads it; the profile may have any name
    providers = (models.read_json(models.config_path()) or {}).get('providers')
    return isinstance(providers, dict) and host['id'] in providers


# --- Downloaded models. Each store answers {name: [files and folders that are this model]}; listing and removal both use it. --------

def gguf_parts(file):
    """All files of a model whose first part is `file` (big models are split)."""
    split = re.fullmatch(r'(.+-)0*1(-of-\d+\.gguf)', file.name)
    if not split:
        return [file]
    return sorted(part for part in file.parent.iterdir() if re.fullmatch(re.escape(split[1]) + r'\d+' + re.escape(split[2]), part.name))


def magnitude_models():
    """Names as Magnitude uses them (hf:OWNER/REPO/FILE), from its Hugging Face style folder."""
    hub = Path.home() / '.magnitude' / 'models' / 'hub'
    found = {}
    for path in hub.glob('models--*--*/snapshots/*/**/*.gguf'):
        repository, _, _, *file = path.relative_to(hub).parts
        name = '/'.join(file)
        if path.is_file() and not NOT_A_MODEL.search(name):
            found['hf:' + '/'.join(repository.split('--', 2)[1:]) + '/' + name] = gguf_parts(path)
    return found


def lmstudio_models():
    """Names as `lms ls` calls their path: OWNER/NAME from LM Studio's own catalog, else OWNER/REPO or OWNER/REPO/FILE.gguf."""
    home = Path.home() / '.lmstudio'
    root = Path((models.read_json(home / 'settings.json') or {}).get('downloadsFolder') or home / 'models')
    found, covered = {}, set()
    for manifest in (home / 'hub' / 'models').glob('*/*/manifest.json'):
        sources = [source for part in (models.read_json(manifest) or {}).get('dependencies') or [] for source in part.get('sources') or []]
        names = {f'{source.get("user")}/{source.get("repo")}' for source in sources}
        present = {name for name in names if re.fullmatch(r'\w[\w.-]*/\w[\w.-]*', name) and (root / name).is_dir()}     # never outside root
        if present:                                                     # the catalog entry stays behind when its files are deleted
            found['/'.join(manifest.parts[-3:-1])] = [*(root / name for name in sorted(present)), manifest.parent]
            covered |= present
    for repository in root.glob('*/*/'):
        name = '/'.join(repository.parts[-2:])
        if name not in covered:
            here = {f'{name}/{file.name}': gguf_parts(file) for file in repository.glob('*.gguf') if not NOT_A_MODEL.search(file.name)}
            weights = list(repository.glob('*.safetensors'))
            if weights:
                here[name] = weights
            found.update({only: [repository] for only in here} if len(here) == 1 else here)
    return found


def weights_complete(folder):
    """The small files arrive first. An interrupted download leaves its *.incomplete blob behind for good, so only the weights count."""
    index = (models.read_json(folder / 'model.safetensors.index.json') or {}).get('weight_map')
    if isinstance(index, dict):
        return all((folder / name).exists() for name in set(index.values()))
    return any('-of-' not in path.name and path.exists() for path in folder.glob('*.safetensors'))


def hub_folder():
    return Path(os.environ.get('HF_HOME') or Path.home() / '.cache' / 'huggingface') / 'hub'


def hub_models(complete=True):
    """The Hugging Face cache, which MLX-LM, vLLM and other programs share: finished models, or the interrupted downloads."""
    found = {}
    for folder in hub_folder().glob('models--*/'):
        done = any(weights_complete(path.parent) for path in folder.glob('snapshots/*/config.json'))
        wanted = done if complete else not done and any(folder.glob('blobs/*.incomplete'))
        if wanted:
            found['/'.join(folder.name.split('--')[1:])] = [folder]
    return found


STORES = {'magnitude': ('Magnitude', magnitude_models), 'lmstudio': ('LM Studio', lmstudio_models), 'huggingface': ('Hugging Face', hub_models)}


def store_of(host):
    return host['id'] if host['id'] in STORES else 'huggingface'


def downloaded_models(host):
    return sorted(STORES[store_of(host)][1](), key=str.casefold) if host.get('models') else []


def model_details():
    """Every downloaded model for the window. Magnitude's are listed only while it is installed: it has to remove them itself."""
    def details(store, name, paths, partial=False):
        try:
            files = {os.path.realpath(file) for path in paths for file in ([path] if path.is_file() else path.rglob('*')) if file.is_file()}
            size, day = sum(map(os.path.getsize, files)), time.strftime('%Y-%m-%d', time.localtime(paths[0].stat().st_mtime))
        except OSError:                                                 # changing right now
            size, day = 0, ''
        return {'store': store, 'storeName': STORES[store][0], 'name': name, 'size': size, 'modified': day, 'partial': partial}
    found = [details(store, name, paths) for store, (_, read) in STORES.items() if store != 'magnitude' or executable(host_by_id(store))
             for name, paths in read().items()]
    found += [details('huggingface', name, paths, partial=True) for name, paths in hub_models(complete=False).items()]
    return sorted(found, key=lambda model: model['name'].casefold())


def listing():
    result = []
    for host in catalog():
        install = host['install']
        item = {'id': host['id'], 'name': host['name'], 'note': host['note'], 'homepage': host['homepage'],
                'changes': host['changes'], 'source': install.get('script') or ' '.join(['brew', 'install', *brew_package(install)]),
                'installed': executable(host) is not None, 'configured': configured(host), 'blocked': blocked(host),
                'removes': [text for text, _, _ in removal(host)], 'keeps': host['keeps']}
        if host.get('models'):
            item.update(models=downloaded_models(host), suggestions=host['models'] if isinstance(host['models'], list) else [], hint=host['hint'])
        result.append(item)
    return {'available': True, 'hosts': result, 'models': model_details()}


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


def run_script(url, arguments):
    # Never `curl | sh`: a broken download would run half a script or end as success.
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / 'install.sh'
        if subprocess.run(['curl', '--fail', '--silent', '--show-error', '--location', '--proto', '=https', '--proto-redir', '=https',
                           '--max-time', '60', '--output', str(script), url]).returncode:
            raise ValueError(f'Der Installer konnte nicht geladen werden: {url}')
        if not script.read_bytes().startswith(b'#!'):
            raise ValueError(f'Unter {url} liegt kein Installer. Es wurde nichts ausgeführt.')
        script.chmod(0o700)                                             # its first line says which shell it needs
        return subprocess.run([str(script), *arguments]).returncode


def install(host):
    if executable(host) is None:
        if blocked(host):
            raise ValueError(blocked(host) + f': {host["homepage"]}')
        steps = host['install']
        print(f'→ {host["name"]} wird installiert', flush=True)
        code = run_script(steps['script'], steps.get('args', [])) if 'script' in steps \
            else subprocess.run([brew(), 'install', *brew_package(steps)]).returncode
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


def active_session():
    """(provider, model) of the running Local Dev session, or (None, None)."""
    session = subprocess.run(['/bin/zsh', str(HERE / 'launcher.zsh'), '--active-session'], capture_output=True, text=True, timeout=10,
                             stdin=subprocess.DEVNULL)
    return tuple(session.stdout.split('\t')[:2]) if session.returncode == 0 else (None, None)


def check_remove(host):
    if not removal(host):
        found = executable(host)
        raise ValueError(f'{host["name"]} liegt unter {found} und wurde auf eigenem Weg installiert. Entferne es so, wie du es installiert hast.'
                         if found else f'{host["name"]} ist nicht installiert.')
    provider = active_session()[0]
    if provider and provider == (models.ollama_provider()[0] if host['id'] == 'ollama' else host['id']):
        raise ValueError(f'{host["name"]} läuft gerade in Local Dev. Beende zuerst die Sitzung.')


def stop_processes(folder):
    """End this user's programs that run from inside `folder` (the app itself, a service in the background)."""
    inside = os.path.realpath(folder) + os.sep
    libproc = ctypes.CDLL('/usr/lib/libproc.dylib')                     # `ps` shows the name a program gave itself, not its file

    def program(pid):
        buffer = ctypes.create_string_buffer(4096)
        return os.fsdecode(buffer.value) if libproc.proc_pidpath(pid, buffer, len(buffer)) > 0 else ''

    def belongs(pid, arguments):
        path = program(pid)
        if os.path.basename(path).lower().startswith('python'):         # MLX-LM and vLLM: their script is inside, their Python is not
            path = os.path.realpath((arguments.split() + ['', ''])[1])
        return path.startswith(inside)

    def running():
        lines = subprocess.run(['ps', '-xo', 'pid=,args='], capture_output=True, text=True).stdout.splitlines()
        return [int(pid) for pid, _, arguments in (line.strip().partition(' ') for line in lines) if belongs(int(pid), arguments)]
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


def model_name(host, name):
    """The name to download, checked. A link to a Hugging Face page counts as the model on it; LM Studio reads such links itself."""
    store = store_of(host)
    if store != 'lmstudio':
        name = re.sub(r'^https://huggingface\.co/([^/?#]+/[^/?#]+).*', r'\1', name)
    if not (HUB_MODEL if store == 'huggingface' else MODEL).fullmatch(name):
        raise ValueError(f'Ungültiger Modellname. {host["hint"]}')
    return name


def ask_model(title, example, offers):
    """offers: [(name, text for people)]. Returns the chosen or typed name, or ''."""
    print(f'\n{title} (frei auf der Festplatte: {shutil.disk_usage(Path.home()).free / 1e9:.0f} GB):')
    for number, (_, text) in enumerate(offers, 1):
        print(f'  {number}) {text}')
    try:
        answer = input(f'\nNummer, Hugging-Face-Name ({example}) oder leer zum Abbrechen: ').strip()
    except EOFError:
        answer = ''
    if answer.isdigit() and 1 <= int(answer) <= len(offers):
        return offers[int(answer) - 1][0]
    return answer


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
    return ask_model('Empfohlen für diesen Mac' if offers else 'Magnitude hat noch keine Empfehlung', 'besitzer/repo:Q4_K_M',
                     [(model['modelId'], f'{model["presentation"]["displayName"]}  {model["storageBytes"] / 1e9:.1f} GB') for model in offers])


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
    {'magnitude': magnitude_pull, 'lmstudio': lmstudio_pull}.get(host['id'], hub_pull)(host, cli, name)


def magnitude_pull(host, cli, name):
    with magnitude_service(cli):
        name = name or choose_model(cli)
        if not name:
            print('Abgebrochen, es wurde nichts geladen.')
            return
        name = model_name(host, name)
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


# --- MLX-LM and vLLM: models from Hugging Face, downloaded with the runtime's own Python. ----------------------------------------

HUB_DOWNLOAD = """
import sys
from huggingface_hub import snapshot_download
KNOWN = {'RepositoryNotFoundError': 'Dieses Modell gibt es auf Hugging Face nicht, oder es ist privat.',
         'GatedRepoError': 'Hugging Face verlangt für dieses Modell eine Anmeldung.',
         'LocalEntryNotFoundError': 'Keine Verbindung zu Hugging Face.'}
try:
    snapshot_download(sys.argv[1], allow_patterns=['*.json', '*.safetensors', '*.py', '*.model', '*.tiktoken', '*.txt', '*.jsonl', '*.jinja'])
except KeyboardInterrupt:
    sys.exit(130)
except Exception as error:
    name = type(error).__name__
    sys.exit(KNOWN.get(name) or f'{name}: ' + (str(error).strip().splitlines() or [''])[0])
"""


def own_python(cli):
    folder = Path(os.path.realpath(cli)).parent
    return next((path for path in (folder / 'python', folder / 'python3') if path.exists()), None)


def hub_pull(host, cli, name):
    memory = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2 ** 30
    name = name or ask_model(f'Vorschläge für {host["name"]}, dieser Mac hat {memory:.0f} GB Arbeitsspeicher', 'besitzer/repo',
                             [(model['name'], f'{model["name"]}  {model["gb"]:.1f} GB, ab {model["memory"]} GB Arbeitsspeicher')
                              for model in host['models']])
    if not name:
        print('Abgebrochen, es wurde nichts geladen.')
        return
    name = model_name(host, name)
    python = own_python(cli)
    if python is None:
        raise ValueError(f'Zu {cli} gehört kein Python. Lade das Modell selbst: hf download {name}')
    print(f'→ Lade {name} (Abbrechen mit Ctrl-C, später geht es dort weiter)', flush=True)
    code = subprocess.run([str(python), '-I', '-c', HUB_DOWNLOAD, name]).returncode
    if code:
        raise ValueError('Abgebrochen.' if code == 130 else 'Das Modell wurde nicht geladen. Die Meldung darüber nennt den Grund.')
    print(f'✓ {name} ist bereit')


# --- LM Studio: `lms` starts a server in the background; the launcher wants a process it can stop. -------------------------------

def lms(cli, *arguments):
    result = subprocess.run([cli, *arguments, '--json'], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise ValueError('LM Studio hat keine lesbare Antwort gegeben. Öffne LM Studio einmal und versuche es erneut.') from None


def lmstudio_pull(host, cli, name):
    """`lms get` finds only LM Studio's own catalog by name; everything else on Hugging Face needs the link."""
    wanted = [model_name(host, name)] if name else [None]
    if name and name.endswith('.gguf') and name.count('/') == 2:        # as lmstudio_models() lists it
        wanted = ['https://huggingface.co/{}/{}/blob/main/{}'.format(*name.split('/'))]
    elif name and HUB_MODEL.fullmatch(name.partition('@')[0]):
        wanted.append('https://huggingface.co/' + name)
    for number, source in enumerate(wanted):
        if number:
            print('→ Über den Katalog von LM Studio nicht geladen, weiter mit Hugging Face (Abbrechen mit Ctrl-C)', flush=True)
        if subprocess.run([cli, 'get', *([source] if source else [])]).returncode == 0:
            return
    raise ValueError('Das Modell wurde nicht geladen. Die Meldung darüber nennt den Grund.')


def unload_agent_models(cli, keep=None):
    """Free what agents asked for: only models with an expiry. What the person loaded in the LM Studio window stays."""
    for model in lms(cli, 'ps'):
        if model.get('ttlMs') and model['identifier'] != keep:
            subprocess.run([cli, 'unload', model['identifier']], stdout=subprocess.DEVNULL)


def load(host, name, context):
    cli = executable(host)
    if cli is None:
        raise ValueError(f'{host["name"]} ist nicht installiert.')

    def find():
        return next((model for model in lms(cli, 'ls') if name in (model.get('path'), model.get('modelKey'))), None)
    known = find()
    if known is None:
        lmstudio_pull(host, cli, name)
        known = find()
        if known is None:
            raise ValueError(f'LM Studio kennt „{name}“ nicht. Wähle ein Modell aus „Modell laden…“.')
    wanted = min(int(context), known.get('maxContextLength') or int(context))
    if wanted < int(context):
        print(f'  Das Modell kann höchstens {wanted} Token Kontext. Trage das in local-ai.json unter lmstudio → model_limits ein.')
    unload_agent_models(cli, keep=name)
    loaded = next((model for model in lms(cli, 'ps') if model['identifier'] == name), None)
    if loaded and (loaded.get('contextLength') or 0) >= wanted:
        return
    if loaded:
        subprocess.run([cli, 'unload', name], stdout=subprocess.DEVNULL)
    if subprocess.run([cli, 'load', known['modelKey'], '--identifier', name, '--context-length', str(wanted), '--ttl', '3600', '--yes']).returncode:
        raise ValueError('LM Studio konnte das Modell nicht laden. Die Meldung darüber nennt den Grund.')


def serve(host, port):
    cli = executable(host)
    if cli is None:
        raise ValueError(f'{host["name"]} ist nicht installiert.')
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    was_running = lms(cli, 'daemon', 'status').get('status') == 'running'
    try:
        if subprocess.run([cli, 'server', 'start', '--port', port]).returncode:
            raise ValueError('Der Server von LM Studio ist nicht gestartet.')
        answered = time.monotonic()
        while time.monotonic() - answered < GONE_TIMEOUT:
            if healthy(f'http://127.0.0.1:{port}/v1/models'):
                answered = time.monotonic()
            time.sleep(POLL)
        raise ValueError('Der Server von LM Studio wurde beendet.')
    except KeyboardInterrupt:
        pass
    finally:                                                            # launcher.zsh waits 5 seconds before it kills
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        status = lms(cli, 'daemon', 'status')
        if status.get('status') != 'running':
            pass                                                        # the person quit LM Studio; any other command would open it again
        elif not was_running and status.get('isDaemon'):
            subprocess.run([cli, 'daemon', 'down'])
        else:
            unload_agent_models(cli)
            subprocess.run([cli, 'server', 'stop'])


# --- Remove a downloaded model. Only a name from the listing, so nothing outside the stores can be reached. -----------------------

HUB_REMOVE = """
import shutil, sys
from huggingface_hub import scan_cache_dir
try:
    from huggingface_hub.constants import HF_HUB_DISABLE_SHARED_BLOBS
except ImportError:
    sys.exit(3)
def find():
    cache = scan_cache_dir(sys.argv[1])
    return cache, [revision.commit_hash for repo in cache.repos if repo.repo_type == 'model' and repo.repo_id == sys.argv[2] for revision in repo.revisions]
cache, revisions = find()
if not revisions:     # the library skips a model whose refs name a version that never arrived (an update that was interrupted)
    shutil.rmtree(sys.argv[3] + '/refs', ignore_errors=True)
    cache, revisions = find()
if not revisions:
    sys.exit(' '.join(' '.join(map(str, cache.warnings)).split()) or 'Hugging Face findet es nicht.')
cache.delete_revisions(*revisions).execute()
"""


def delete(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()                                                   # a file, or only the link to a model kept elsewhere


def hub_remove(name, folder):
    """Newer versions of huggingface_hub keep big files in one store for all models and record there who uses them. An older version
    (exit 3) would delete only the links and leave the gigabytes behind where nobody finds them."""
    if any(blob.is_symlink() for blob in folder.glob('blobs/*')):
        programs = [executable(host) for host in catalog() if host.get('models') and store_of(host) == 'huggingface']
        for python in filter(None, (own_python(program) for program in programs if program)):
            result = subprocess.run([str(python), '-I', '-c', HUB_REMOVE, str(hub_folder()), name, str(folder)], capture_output=True, text=True, timeout=120)
            if result.returncode == 0:
                break
            if result.returncode != 3:
                raise ValueError(f'„{name}“ wurde nicht entfernt: {(result.stderr.strip().splitlines() or ["unbekannter Fehler"])[-1]}')
        else:
            raise ValueError('Die Dateien dieses Modells liegen im gemeinsamen Speicher von Hugging Face. Zum Löschen braucht es ein aktuelles '
                             'MLX-LM oder vLLM: Installiere oder aktualisiere eines davon.')
    if folder.exists():
        delete(folder)


def remove_model(store, name):
    if store not in STORES:
        raise ValueError(f'Unbekannter Modellordner „{store}“.')
    found = STORES[store][1]()
    if store == 'huggingface':
        found.update(hub_models(complete=False))
    if name not in found:
        raise ValueError(f'„{name}“ ist nicht geladen.')
    if active_session()[1] == name:
        raise ValueError(f'„{name}“ läuft gerade in Local Dev. Beende zuerst die Sitzung.')
    if store == 'huggingface':
        hub_remove(name, found[name][0])
    elif store == 'magnitude':
        cli = executable(host_by_id(store))
        if cli is None:
            raise ValueError('Magnitude ist nicht installiert. Es muss seine Modelle selbst entfernen.')
        with magnitude_service(cli):
            magnitude(cli, 'rm', name)
    else:
        cli = executable(host_by_id(store))                             # any other command would open LM Studio
        if cli and lms(cli, 'daemon', 'status').get('status') == 'running' \
                and any(name in (model.get('path'), model.get('modelKey'), model.get('identifier')) for model in lms(cli, 'ps')):
            raise ValueError(f'„{name}“ ist gerade in LM Studio geladen. Gib es dort zuerst frei.')
        kept = {path for other, paths in found.items() if other != name for path in paths}
        for path in found[name]:
            if path not in kept:
                delete(path)
    return f'„{name}“ wurde entfernt.'


def main(argv):
    command, host_id, name, context = (argv + [None] * 4)[:4]
    if command in ('install', 'remove', 'pull'):
        signal.signal(signal.SIGHUP, signal.default_int_handler)        # closing the Terminal window cleans up like Ctrl-C
    try:
        if argv == ['list']:
            print(json.dumps(listing(), ensure_ascii=False))
        elif command == 'remove-model' and len(argv) == 3:
            print(remove_model(host_id, name))
        elif len(argv) == 2 and command in ('check', 'install', 'check-remove', 'remove', 'add', 'executable', 'models') \
                or len(argv) in (2, 3) and command == 'pull' or len(argv) == 3 and command == 'check' \
                or argv[:2] == ['serve', 'lmstudio'] and len(argv) == 3 or argv[:2] == ['load', 'lmstudio'] and len(argv) == 4:
            host = host_by_id(host_id)
            if command == 'check':
                if name:
                    model_name(host, name)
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
                for model in downloaded_models(host):
                    print(model)
            elif command == 'serve':
                serve(host, name)
            elif command == 'load':
                load(host, name, context)
            else:
                pull(host, name)
        else:
            print('Aufruf: hosts.py list | check ID [NAME] | install ID | check-remove ID | remove ID | add ID | executable ID | models ID | '
                  'pull ID [NAME] | remove-model STORE NAME | serve lmstudio PORT | load lmstudio NAME CONTEXT', file=sys.stderr)
            return 2
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f'\n× {exc}' if command in ('install', 'remove', 'pull') else f'× {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\n× Abgebrochen.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
