"""LLM runtimes (local-dev/hosts.py): throwaway HOME and system folders, fake installer, Homebrew and Trash, fake `magnitude` and a local health
server; never the network, and never the real programs of this Mac (LOCAL_DEV_SYSTEM_ROOT hides them)."""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'local-dev' / 'hosts.py'
EXAMPLE = json.loads((ROOT / 'local-dev' / 'local-ai.example.json').read_text(encoding='utf-8'))
MODEL = 'hf:example/tiny-GGUF/tiny-Q4.gguf'

# Answers `magnitude models … --json`. Each `list` moves the download one step on: not listed yet -> downloading -> optimizing -> installed.
FAKE_MAGNITUDE = '''#!/bin/sh
echo "$*" >> "$FAKE_LOG"
case "$2" in
  pull) case "$3" in
      unknown/*) echo '{"error":{"message":"Repository not found."}}' >&2; exit 1 ;;
      *quants*) echo '{"error":{"message":"Name a version.","code":"invalid_model_reference"}}' >&2; exit 1 ;;
      many/*) echo '{"_tag":"HuggingFace"}' ;;
      *) echo '{"_tag":"HuggingFace","added":{"modelId":"MODEL"}}' ;;
    esac ;;
  rm) echo "{\\"modelId\\":\\"$3\\"}" ;;
  list)
    count=$(grep -c '^models list' "$FAKE_LOG")
    case "$count" in
      1) echo '{"models":[]}'; exit ;;
      2) state='{"_tag":"Installing","progress":{"completedBytes":1,"totalBytes":2}}' ;;
      3) state='{"_tag":"Optimizing"}'; [ -z "$FAKE_STATE" ] || state="$FAKE_STATE" ;;
      *) state='{"_tag":"Installed"}' ;;
    esac
    echo "{\\"models\\":[{\\"modelId\\":\\"MODEL\\",\\"acquisitionState\\":$state}]}" ;;
esac
'''.replace('MODEL', MODEL)


# Behaves like LM Studio's CLI: the service and its server live in the background, `ls` and `ps` print JSON, and every command except
# `daemon status` opens LM Studio when it is closed. State is in files next to FAKE_LOG.
FAKE_LMS = f'''#!{sys.executable}
import json, os, pathlib, signal, subprocess, sys
log = pathlib.Path(os.environ['FAKE_LOG'])
state = log.parent / 'lms.json'
data = json.loads(state.read_text()) if state.exists() else {{'running': False, 'server': 0, 'loaded': []}}
args = [arg for arg in sys.argv[1:] if arg != '--json']
with log.open('a') as file:
    file.write(' '.join(args) + chr(10))
def stop():
    if data['server']:
        os.kill(data['server'], signal.SIGKILL)
        data['server'] = 0
if args == ['daemon', 'status']:
    print(json.dumps({{'status': 'running', 'isDaemon': True}} if data['running'] else {{'status': 'not-running'}}))
    sys.exit()
data['running'] = args != ['daemon', 'down']
if args == ['daemon', 'down']:
    stop()
    data['loaded'] = []
elif args[:2] == ['server', 'start']:
    (log.parent / 'www' / 'v1').mkdir(parents=True, exist_ok=True)
    (log.parent / 'www' / 'v1' / 'models').write_text('{{"data":[]}}')
    data['server'] = subprocess.Popen([sys.executable, '-m', 'http.server', args[3], '--bind', '127.0.0.1', '--directory', str(log.parent / 'www')],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True).pid
elif args[:2] == ['server', 'stop']:
    stop()
elif args[0] == 'ls':
    print(json.dumps([{{'path': 'example/tiny-GGUF/tiny.gguf', 'modelKey': 'tiny', 'maxContextLength': 8192}}, {{'path': 'example/big', 'modelKey': 'big', 'maxContextLength': 99999}}]))
elif args[0] == 'ps':
    print(json.dumps(data['loaded']))
elif args[0] == 'load':
    data['loaded'].append({{'identifier': args[3], 'contextLength': int(args[5]), 'ttlMs': int(args[7]) * 1000}})
elif args[0] == 'unload':
    data['loaded'] = [model for model in data['loaded'] if model['identifier'] != args[1]]
elif args[0] == 'get':
    sys.exit(1)
state.write_text(json.dumps(data))
'''


# A Python whose huggingface_hub is a stand-in: it runs the script it is given. HUB says what the library finds: 'old' does not know the shared
# files, 'broken' never lists the model, anything else lists it once its refs are gone (real: refs that name a missing version).
FAKE_PYTHON = f'''#!{sys.executable}
import os, pathlib, sys, types
_, _, code, hub, name, folder = sys.argv[1:]
kind, folder = os.environ['HUB'], pathlib.Path(folder)
def scan_cache_dir(path):
    found = path == hub and kind != 'broken' and not (folder / 'refs').exists()
    def delete_revisions(*revisions):
        return types.SimpleNamespace(execute=lambda: pathlib.Path(os.environ['FAKE_LOG']).write_text(' '.join((name, *revisions))))
    repos = [types.SimpleNamespace(repo_type=kind, repo_id=name, revisions=[types.SimpleNamespace(commit_hash=kind + '-1')]) for kind in ('model', 'dataset')]
    return types.SimpleNamespace(repos=repos if found else [], warnings=['Snapshots dir doesn\\'t exist' + chr(10) + 'in cached repo'], delete_revisions=delete_revisions)
sys.modules['huggingface_hub'] = types.SimpleNamespace(scan_cache_dir=scan_cache_dir)
sys.modules['huggingface_hub.constants'] = types.SimpleNamespace(**({{}} if kind == 'old' else {{'HF_HUB_DISABLE_SHARED_BLOBS': False}}))
sys.argv = ['-c', hub, name, str(folder)]
exec(code)
'''


class Healthy(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_args):
        pass


class HostsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='vibecode-hosts-'))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.home, self.bin, self.log = self.tmp / 'home', self.tmp / 'bin', self.tmp / 'calls.log'
        self.system, self.trashed = self.tmp / 'system', self.tmp / 'trashed'
        self.home.mkdir()
        self.bin.mkdir()
        self.config = self.tmp / 'local-ai.json'
        self.write_config({'ollama': {'type': 'ollama', 'name': 'Meins'}})
        self.binary = self.home / '.magnitude' / 'bin' / 'magnitude'
        # `curl` hands out the "installer" named by FAKE_INSTALLER instead of loading one.
        self.program(self.bin / 'curl', '#!/bin/sh\nwhile [ "$1" != --output ]; do shift; done\n[ -n "$FAKE_INSTALLER" ] || exit 22\ncp "$FAKE_INSTALLER" "$2"\n')

    def program(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        path.chmod(0o755)
        return path

    def write_config(self, providers):
        self.config.write_text(json.dumps({'provider': 'ollama', 'model': 'a:1b', 'framework': 'codex', 'providers': providers}), encoding='utf-8')

    def installer(self, text):
        return str(self.program(self.tmp / 'installer.sh', text))

    def run_hosts(self, *args, **extra):
        env = dict(os.environ, HOME=str(self.home), HF_HOME='', OLLAMA_MODELS='', PATH=f'{self.bin}:/usr/bin:/bin', LOCAL_DEV_CONFIG_FILE=str(self.config),
                   LOCAL_DEV_SYSTEM_ROOT=str(self.system), LOCAL_DEV_STATE_DIR=str(self.tmp / 'state'), FAKE_LOG=str(self.log), LOCAL_DEV_HOSTS_POLL_SECONDS='0.2', **dict({'FAKE_INSTALLER': '', 'FAKE_STATE': ''}, **extra))
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=40, env=env, stdin=subprocess.DEVNULL)

    def listed(self, host_id='magnitude'):
        result = self.run_hosts('list')
        self.assertEqual(result.returncode, 0, result.stderr)
        return next(host for host in json.loads(result.stdout)['hosts'] if host['id'] == host_id)

    def providers(self):
        return json.loads(self.config.read_text(encoding='utf-8'))

    def serve(self):
        """Magnitude counts as running: its health URL answers."""
        server = ThreadingHTTPServer(('127.0.0.1', 0), Healthy)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.write_config({'magnitude': {'health_url': f'http://127.0.0.1:{server.server_address[1]}/health'}})
        self.program(self.binary, FAKE_MAGNITUDE)

    def test_every_host_has_a_profile_in_the_example_and_unknown_ids_are_rejected(self):
        for host in json.loads((ROOT / 'local-dev' / 'hosts.json').read_text(encoding='utf-8'))['hosts']:
            self.assertIn(host['id'], EXAMPLE['providers'])
        for command in ('check', 'install', 'check-remove', 'remove', 'add', 'executable', 'pull'):
            result = self.run_hosts(command, '../x', *(['a/b'] if command == 'pull' else []))
            self.assertEqual(result.returncode, 1)
            self.assertIn('Unbekannte LLM-Runtime', result.stderr)

    def test_install_runs_the_installer_and_adds_the_profile_without_touching_the_selection(self):
        self.assertEqual((self.listed()['installed'], self.listed()['configured']), (False, False))
        self.write_config({'mein-ollama': {'type': 'ollama'}})
        self.assertTrue(self.listed('ollama')['configured'])                                  # recognised by type, not by name
        self.write_config({'ollama': {'type': 'ollama', 'name': 'Meins'}})
        script = self.installer('#!/bin/sh\necho run >> "$FAKE_LOG"\nmkdir -p "$HOME/.magnitude/bin"\n'
                                'printf "#!/bin/sh\\n" > "$HOME/.magnitude/bin/magnitude"\nchmod +x "$HOME/.magnitude/bin/magnitude"\n')
        result = self.run_hosts('install', 'magnitude', FAKE_INSTALLER=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = self.providers()
        self.assertEqual(data['providers'], {'ollama': {'type': 'ollama', 'name': 'Meins'}, 'magnitude': EXAMPLE['providers']['magnitude']})
        self.assertEqual((data['provider'], data['model'], data['framework']), ('ollama', 'a:1b', 'codex'))
        self.assertEqual((self.listed()['installed'], self.listed()['configured']), (True, True))
        self.assertEqual(self.run_hosts('executable', 'magnitude').stdout.strip(), str(self.binary))

        before = self.config.read_bytes()
        self.assertEqual(self.run_hosts('install', 'magnitude', FAKE_INSTALLER=script).returncode, 0)          # second time: nothing to do
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(self.log.read_text(), 'run\n')

    def test_a_failed_or_empty_installation_is_an_error_and_leaves_the_configuration_alone(self):
        before = self.config.read_bytes()
        for name, script, message in (('no download', '', 'konnte nicht geladen werden'),
                                      ('an error page', self.tmp / 'page.html', 'kein Installer'),
                                      ('installer fails', self.tmp / 'fails.sh', 'wurde nicht installiert'),
                                      ('installer ends early', self.tmp / 'nothing.sh', 'wurde nicht installiert')):
            if script:
                self.program(script, {'page.html': '<html>', 'fails.sh': '#!/bin/sh\nexit 3\n', 'nothing.sh': '#!/bin/sh\n'}[script.name])
            with self.subTest(name):
                result = self.run_hosts('install', 'magnitude', FAKE_INSTALLER=str(script))
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.config.read_bytes(), before)

    def removable(self):
        """Fake Homebrew and Trash. Both only touch the throwaway folders and write down how they were called."""
        self.trashed.mkdir()
        self.program(self.system / 'usr' / 'bin' / 'trash', f'#!/bin/sh\necho "trash $*" >> "$FAKE_LOG"\nmv "$1" "{self.trashed}/"\n')
        self.program(self.system / 'opt' / 'homebrew' / 'bin' / 'brew', f'''#!/bin/sh
echo "brew $*" >> "$FAKE_LOG"
[ "$1" = uninstall ] || exit 0
case "$3" in
  --formula) rm -rf "{self.system}/opt/homebrew/Cellar/$4" "{self.system}/opt/homebrew/bin/$4" ;;
  --cask) rm -rf "{self.system}/opt/homebrew/Caskroom/$4" "{self.system}/Applications/Ollama.app" ;;
esac
''')

    def test_remove_ends_the_running_service_and_keeps_models_and_profile(self):
        self.removable()
        sleeper = self.home / '.magnitude' / 'cli' / 'sleeper'
        self.program(self.binary, '#!/bin/sh\n')
        sleeper.parent.mkdir()
        shutil.copy('/bin/sleep', sleeper)
        subprocess.run(['codesign', '--force', '--sign', '-', str(sleeper)], check=True, capture_output=True)      # macOS kills a plain copy
        model = self.home / '.magnitude' / 'models' / 'hub' / 'keep.txt'
        self.program(model, 'x')
        self.write_config({'magnitude': EXAMPLE['providers']['magnitude']})
        before = self.config.read_bytes()
        self.assertEqual(self.listed()['removes'], ['~/.magnitude/cli', '~/.magnitude/bin'])
        service = subprocess.Popen([str(sleeper), '60'])
        self.addCleanup(service.kill)
        self.assertEqual(self.run_hosts('check-remove', 'magnitude').returncode, 0)
        self.assertFalse(self.log.exists())                                                    # the check changes nothing
        reaper = threading.Thread(target=service.wait, daemon=True)                            # or it stays in the process list as a zombie
        reaper.start()
        result = self.run_hosts('remove', 'magnitude')
        self.assertEqual(result.returncode, 0, result.stderr)
        reaper.join(timeout=5)
        self.assertEqual(service.returncode, -signal.SIGTERM)
        self.assertIn('Geladene Modelle und Einstellungen', result.stdout)
        self.assertEqual(sorted(path.name for path in self.trashed.iterdir()), ['bin', 'cli'])
        self.assertTrue(model.exists())
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual((self.listed()['installed'], self.listed()['configured'], self.listed()['removes']), (False, True, []))

    def test_remove_takes_every_installation_the_way_it_was_made(self):
        self.removable()
        brew = self.system / 'opt' / 'homebrew'
        app = self.system / 'Applications' / 'Ollama.app'
        link = self.system / 'usr' / 'local' / 'bin' / 'ollama'
        link.parent.mkdir(parents=True)
        link.symlink_to(app / 'Contents' / 'Resources' / 'ollama')
        for cask in (False, True):
            with self.subTest(cask=cask):
                self.log.unlink(missing_ok=True)
                self.program(app / 'Contents' / 'Resources' / 'ollama', '#!/bin/sh\n')
                self.program(brew / 'Cellar' / 'ollama' / '1.0' / 'bin' / 'ollama', '#!/bin/sh\n')
                self.program(brew / 'bin' / 'ollama', '#!/bin/sh\n')
                self.program(self.home / 'Library' / 'LaunchAgents' / 'homebrew.mxcl.ollama.plist', '')
                if cask:
                    (brew / 'Caskroom' / 'ollama-app').mkdir(parents=True)
                result = self.run_hosts('remove', 'ollama')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.log.read_text().splitlines(), ['brew services stop ollama', 'brew uninstall --force --formula ollama',
                                 'brew uninstall --force --cask ollama-app' if cask else f'trash {app}'])
                self.assertIn(f'sudo rm {link}', result.stdout)
                self.assertFalse(self.listed('ollama')['installed'])

    def test_remove_refuses_what_it_cannot_do_and_never_claims_success(self):
        self.removable()
        self.assertIn('ist nicht installiert', self.run_hosts('check-remove', 'magnitude').stderr)
        own = self.program(self.bin / 'magnitude', '#!/bin/sh\n')
        self.assertIn(f'{own} und wurde auf eigenem Weg installiert', self.run_hosts('remove', 'magnitude').stderr)
        self.program(self.binary, '#!/bin/sh\n')
        result = self.run_hosts('remove', 'magnitude')                                          # the second one is still found
        self.assertEqual(result.returncode, 1)
        self.assertIn(f'noch einmal unter {own}', result.stderr)
        own.unlink()
        self.program(self.binary, '#!/bin/sh\n')
        self.program(self.system / 'usr' / 'bin' / 'trash', '#!/bin/sh\nexit 4\n')
        result = self.run_hosts('remove', 'magnitude')
        self.assertIn('wurde nicht entfernt (Status 4)', result.stderr)
        self.assertTrue(self.binary.exists())
        (self.system / 'usr' / 'bin' / 'trash').unlink()
        self.assertIn('keinen Befehl für den Papierkorb', self.run_hosts('remove', 'magnitude').stderr)

    def test_a_server_whose_python_lies_elsewhere_ends_before_its_folder_goes(self):
        self.removable()
        script = self.program(self.home / '.venv-vllm-metal' / 'bin' / 'vllm', 'import time\ntime.sleep(60)\n')
        reader = subprocess.Popen(['/usr/bin/tail', '-f', str(script)], stdout=subprocess.DEVNULL)          # only has a file open: not a runtime
        server = subprocess.Popen([sys.executable, str(script), 'serve'])
        self.addCleanup(reader.kill)
        self.addCleanup(server.kill)
        threading.Thread(target=server.wait, daemon=True).start()
        result = self.run_hosts('remove', 'vllm')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(server.wait(timeout=5), -signal.SIGTERM)
        self.assertIsNone(reader.poll())
        self.assertFalse(self.listed('vllm')['installed'])

    def test_each_runtime_is_installed_its_own_way_and_found_by_its_command(self):
        self.program(self.system / 'opt' / 'homebrew' / 'bin' / 'brew', f'''#!/bin/sh
echo "brew $*" >> "$FAKE_LOG"
case "$3" in mlx-lm) new="{self.system}/opt/homebrew/bin/mlx_lm.server" ;; *) new="{self.system}/Applications/LM Studio.app/Contents/Resources/app/.webpack/lms" ;; esac
mkdir -p "$(dirname "$new")"; printf '#!/bin/sh\\n' > "$new"; chmod +x "$new"
''')
        self.program(self.bin / 'open', '#!/bin/sh\necho "open $*" >> "$FAKE_LOG"\n')
        script = self.installer('#!/usr/bin/env bash\nset -o pipefail\n[[ -n "$BASH_VERSION" ]] && echo "script $*" >> "$FAKE_LOG"\n'
                                'mkdir -p ~/.venv-vllm-metal/bin\nprintf "#!/bin/sh\\n" > ~/.venv-vllm-metal/bin/vllm\nchmod +x ~/.venv-vllm-metal/bin/vllm\n')
        for host_id, command, calls in (('mlx-lm', 'mlx_lm.server', ['brew install --formula mlx-lm']),
                                        ('lmstudio', 'lms', ['brew install --cask lm-studio', 'open -a LM Studio']),
                                        ('vllm', 'vllm', ['script --stable'])):
            with self.subTest(host_id):
                self.log.unlink(missing_ok=True)
                self.assertFalse(self.listed(host_id)['installed'])
                result = self.run_hosts('install', host_id, FAKE_INSTALLER=script)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.log.read_text().splitlines(), calls)
                self.assertEqual(self.providers()['providers'][host_id], EXAMPLE['providers'][host_id])
                found = self.run_hosts('executable', command)
                self.assertEqual((found.returncode, Path(found.stdout.strip()).name), (0, command))

    def test_downloaded_models_of_lm_studio_and_the_shared_hugging_face_cache(self):
        studio, elsewhere = self.home / '.lmstudio', self.tmp / 'models'
        for path in ('example/tiny-GGUF/tiny.gguf', 'example/tiny-GGUF/mmproj-tiny.gguf', 'example/mlx/model-00001-of-00002.safetensors',
                     'example/mlx/model-00002-of-00002.safetensors', 'maker/base-GGUF/base.gguf'):
            self.program(elsewhere / path, 'x')
        source = {'type': 'huggingface', 'user': 'maker'}
        self.program(studio / 'hub/models/shop/base/manifest.json', json.dumps({'dependencies': [{'sources': [dict(source, repo='base-GGUF')]}]}))
        self.program(studio / 'hub/models/shop/deleted/manifest.json', json.dumps({'dependencies': [{'sources': [dict(source, repo='gone')]}]}))
        self.program(studio / 'settings.json', json.dumps({'downloadsFolder': str(elsewhere)}))
        self.assertEqual(self.run_hosts('models', 'lms').stdout.splitlines(), ['example/mlx', 'example/tiny-GGUF/tiny.gguf', 'shop/base'])
        hub = self.home / '.cache/huggingface/hub'
        shards = {'a': 'model-00001-of-00002.safetensors', 'b': 'model-00002-of-00002.safetensors'}
        for folder, weights in (('models--example--mlx-4bit', ['model.safetensors']), ('models--example--sharded', shards.values()),
                                ('models--example--half', [shards['a']]), ('models--example--empty', []), ('datasets--example--data', ['model.safetensors'])):
            for name in ('config.json', *weights):
                self.program(hub / folder / 'snapshots/abc' / name, '{}')
            if 'sharded' in folder or 'half' in folder:
                self.program(hub / folder / 'snapshots/abc/model.safetensors.index.json', json.dumps({'weight_map': shards}))
            self.program(hub / folder / 'blobs/0000.deadbeef.incomplete', '')                   # an interrupted download leaves this for good
        for host_id in ('mlx-lm', 'vllm'):
            self.assertEqual(self.listed(host_id)['models'], ['example/mlx-4bit', 'example/sharded'])

    def test_a_shared_model_names_who_runs_it_and_an_installed_runtime_leads_to_its_models(self):
        for name in ('own', 'other'):
            self.program(self.home / f'.cache/huggingface/hub/models--example--{name}/snapshots/abc/config.json', '{}')
            self.program(self.home / f'.cache/huggingface/hub/models--example--{name}/snapshots/abc/model.safetensors', 'x')
        self.write_config({'mlx': {'type': 'mlx', 'name': 'Meins', 'default_model': 'example/own'}, 'vllm': {'default_model': 'example/other'}, 'kaputt': 1})
        runtimes = lambda: {name: model['runtime'] for name, model in self.stored().items()}
        self.assertEqual(runtimes(), {'example/own': 'Meins', 'example/other': 'Hugging Face'})
        self.assertEqual(self.listed('vllm')['homepage'], 'https://github.com/vllm-project/vllm-metal')
        self.program(self.bin / 'mlx_lm.server', '#!/bin/sh\n')
        self.program(self.home / '.venv-vllm-metal/bin/vllm', '#!/bin/sh\n')
        self.assertEqual(runtimes(), {'example/own': 'Meins', 'example/other': 'MLX-LM, vLLM'})
        self.assertEqual(self.listed('vllm')['homepage'], 'https://huggingface.co/mlx-community/models')

    def stored(self):
        result = self.run_hosts('list')
        self.assertEqual(result.returncode, 0, result.stderr)
        return {model['name']: model for model in json.loads(result.stdout)['models']}

    def removed(self, store, name):
        result = self.run_hosts('remove-model', store, name)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertIn(f'„{name}“ wurde entfernt.', result.stdout)

    def test_removing_an_lm_studio_model_takes_its_files_and_nothing_another_model_needs(self):
        studio, outside = self.home / '.lmstudio', self.tmp / 'outside'
        root = studio / 'models'
        for path in ('example/tiny-GGUF/tiny.gguf', 'example/tiny-GGUF/mmproj-tiny.gguf', 'example/mlx/model.safetensors', 'example/mlx/config.json',
                     'example/two-GGUF/big-00001-of-00002.gguf', 'example/two-GGUF/big-00002-of-00002.gguf', 'example/two-GGUF/small.gguf',
                     'example/two-GGUF/mmproj.gguf', 'maker/base-GGUF/base.gguf'):
            self.program(root / path, 'x')
        self.program(outside / 'mine.gguf', 'x')
        (root / 'example/linked').symlink_to(outside)
        for name, repo in (('base', 'base-GGUF'), ('same', 'base-GGUF'), ('evil', '..')):
            self.program(studio / 'hub/models/shop' / name / 'manifest.json', json.dumps({'dependencies': [{'sources': [{'user': 'maker', 'repo': repo}]}]}))
        self.assertEqual(sorted(self.stored()), ['example/linked/mine.gguf', 'example/mlx', 'example/tiny-GGUF/tiny.gguf',
                                                 'example/two-GGUF/big-00001-of-00002.gguf', 'example/two-GGUF/small.gguf', 'shop/base', 'shop/same'])
        self.assertEqual(self.stored()['example/two-GGUF/big-00001-of-00002.gguf']['size'], 2)
        for name in ('../../outside', 'example', 'example/two-GGUF', 'shop/evil', ''):
            self.assertIn('ist nicht geladen', self.run_hosts('remove-model', 'lmstudio', name).stderr)
        self.removed('lmstudio', 'example/two-GGUF/big-00001-of-00002.gguf')
        self.assertEqual(sorted(path.name for path in (root / 'example/two-GGUF').iterdir()), ['mmproj.gguf', 'small.gguf'])
        for name in ('example/two-GGUF/small.gguf', 'example/tiny-GGUF/tiny.gguf', 'example/mlx', 'example/linked/mine.gguf'):
            self.removed('lmstudio', name)                                                      # the last one takes its folder along
        self.assertEqual(list((root / 'example').iterdir()), [])
        self.assertTrue((outside / 'mine.gguf').exists())
        self.removed('lmstudio', 'shop/base')
        self.assertTrue((root / 'maker/base-GGUF/base.gguf').exists())                          # shop/same still runs on it
        self.removed('lmstudio', 'shop/same')
        self.assertFalse((root / 'maker/base-GGUF').exists())
        self.assertEqual(self.stored(), {})

    def test_a_model_loaded_in_lm_studio_is_not_removed_and_a_closed_lm_studio_stays_closed(self):
        self.program(self.system / 'Applications/LM Studio.app/Contents/Resources/app/.webpack/lms', FAKE_LMS)
        model, state = self.home / '.lmstudio/models/example/tiny-GGUF/tiny.gguf', self.tmp / 'lms.json'
        self.program(model, 'x')
        state.write_text(json.dumps({'running': True, 'server': 0, 'loaded': [{'identifier': 'mine', 'path': 'example/tiny-GGUF/tiny.gguf'}]}))
        self.assertIn('ist gerade in LM Studio geladen', self.run_hosts('remove-model', 'lmstudio', 'example/tiny-GGUF/tiny.gguf').stderr)
        self.assertTrue(model.exists())
        self.log.unlink()
        state.unlink()
        self.removed('lmstudio', 'example/tiny-GGUF/tiny.gguf')
        self.assertEqual(self.log.read_text(), 'daemon status\n')

    def test_removing_a_hugging_face_model_frees_the_shared_files_or_says_what_is_missing(self):
        hub = self.home / '.cache/huggingface/hub'
        blob = self.program(hub / 'blobs/ab/abcd', 'x' * 1000)
        for name in ('shared', 'plain', 'half'):
            folder = hub / f'models--example--{name}'
            self.program(folder / 'snapshots/abc/config.json', '{}')
            self.program(folder / 'refs/main', '')
            (folder / 'blobs').mkdir()
            if name == 'half':
                self.program(folder / 'blobs/0000.incomplete', 'x' * 10)
            else:
                self.program(folder / 'blobs/0000', 'x' * 500) if name == 'plain' else (folder / 'blobs/0000').symlink_to(blob)
                (folder / 'snapshots/abc/model.safetensors').symlink_to(folder / 'blobs/0000')
        self.assertEqual({name: (model['size'], model['partial'], model['runtime']) for name, model in self.stored().items()},
                         {'example/shared': (1002, False, 'Hugging Face'), 'example/plain': (502, False, 'Hugging Face'), 'example/half': (12, True, 'Hugging Face')})
        for name in ('example/plain', 'example/half'):                                          # complete in their own folder: no runtime needed
            self.removed('huggingface', name)
        shared = ('remove-model', 'huggingface', 'example/shared')
        self.assertIn('braucht es ein aktuelles MLX-LM oder vLLM', self.run_hosts(*shared).stderr)
        folder = self.home / '.venv-vllm-metal/bin'
        self.program(folder / 'vllm', '#!/bin/sh\n')
        self.program(folder / 'python', FAKE_PYTHON)
        self.assertIn('braucht es ein aktuelles MLX-LM oder vLLM', self.run_hosts(*shared, HUB='old').stderr)
        self.assertIn("wurde nicht entfernt: Snapshots dir doesn't exist in cached repo", self.run_hosts(*shared, HUB='broken').stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(list(self.stored()), ['example/shared'])                               # never "removed" while the big files stay
        self.program(hub / 'models--example--shared/refs/main', '')
        self.assertIn('wurde entfernt', self.run_hosts(*shared, HUB='current').stdout)
        self.assertEqual(self.log.read_text(), 'example/shared model-1')
        self.assertEqual(self.stored(), {})

    def test_magnitude_removes_its_models_itself(self):
        self.program(self.home / '.magnitude/models/hub/models--example--tiny-GGUF/snapshots/abc/tiny-Q4.gguf', 'x')
        self.assertEqual(self.stored(), {})                                                     # without Magnitude there is nothing to click
        self.assertIn('Magnitude ist nicht installiert', self.run_hosts('remove-model', 'magnitude', MODEL).stderr)
        self.serve()
        self.assertEqual(list(self.stored()), [MODEL])
        self.removed('magnitude', MODEL)
        self.assertEqual(self.log.read_text(), f'models rm {MODEL} --json\n')
        self.assertIn('Unbekannter Modellordner', self.run_hosts('remove-model', 'anders', 'a:1b').stderr)

    def test_apps_are_found_on_this_mac_with_their_memory(self):
        for path in ('Applications/Anki.app', 'Applications/Suite/Zeichnen.app', 'Applications/Anki.app/Inner.app', 'System/Applications/Mail.app',
                     'System/Applications/Utilities/Terminal.app'):
            (self.system / path).mkdir(parents=True)
        (self.home / 'Applications/Eigene App.app').mkdir(parents=True)
        own = os.getpid()                                                      # stands for a helper of Anki; the others do not exist
        self.program(self.bin / 'lsappinfo', """#!/bin/sh
echo ' 1) "Anki" ASN:0x0-0x1: '; echo '    pid = 999910 token=[x] type="Foreground" flavor=3'
echo '    pid = 999912 token=[x] type="BackgroundOnly" flavor=3'; echo '    pid = 999914 token=[x] type="Foreground" flavor=3'
""")
        self.program(self.bin / 'ps', f"""#!/bin/sh
echo '999910 /Applications/Anki.app/Contents/MacOS/Anki'
echo ' {own} /Applications/Anki.app/Contents/Frameworks/Helper Tool.app/Contents/MacOS/Helper Tool'
echo '999912 /System/Applications/Mail.app/Contents/MacOS/Mail'
echo '999913 /usr/sbin/cron'
echo '999914 /Users/example/Applications/Eigene App.app/Contents/MacOS/Eigene App'
""")
        self.write_config({})
        self.config.write_text(json.dumps(dict(self.providers(), memory_management={'close_apps_on_start': ['Mail', 'Weg']})), encoding='utf-8')
        result = self.run_hosts('apps')
        self.assertEqual(result.returncode, 0, result.stderr)
        apps = json.loads(result.stdout)
        self.assertGreater(apps[0]['memory'], 2 ** 20)
        self.assertEqual([(*tuple(app.values())[:3], app['memory'] if app['name'] != 'Anki' else 1) for app in apps], [
            ('Anki', False, True, 1), ('Eigene App', False, True, 0), ('Mail', True, False, 0), ('Weg', True, False, 0), ('Zeichnen', False, False, 0)])

    def test_apps_to_close_are_switched_without_touching_the_rest(self):
        self.write_config({})
        data = dict(self.providers(), memory_management={'enabled': False, 'close_apps_on_start': ['Mail'], 'app_choices': ['Notion'], 'restore_apps_on_stop': True})
        self.config.write_text(json.dumps(data), encoding='utf-8')
        closed = lambda: [self.providers()['memory_management'][key] for key in ('enabled', 'close_apps_on_start')]
        for name, value, expected in (('Docker', 'on', [True, ['Docker']]), ('Anki', 'on', [True, ['Docker', 'Anki']]),      # Mail was off: `enabled` was false
                                      ('Docker', 'off', [True, ['Anki']]), ('Anki', 'off', [False, []])):
            self.assertEqual(self.run_hosts('close-app', name, value).returncode, 0)
            self.assertEqual(closed(), expected)
        after = self.providers()
        self.assertEqual(after['memory_management'], {'enabled': False, 'close_apps_on_start': [], 'app_choices': ['Notion'], 'restore_apps_on_stop': True})
        self.assertEqual({k: v for k, v in after.items() if k != 'memory_management'}, {k: v for k, v in data.items() if k != 'memory_management'})
        for name, value, message in (('Terminal', 'on', 'bleibt offen'), ('a/b', 'on', 'Ungültiger'), ('a\nb', 'on', 'Ungültiger'), ('', 'on', 'Ungültiger'), ('Mail', 'x', 'on|off')):
            result = self.run_hosts('close-app', name, value)
            self.assertEqual((result.returncode, message in result.stderr), (1, True), result.stderr)
        self.assertEqual(self.providers(), after)

    def test_files_that_only_speed_up_a_model_are_not_offered_as_models(self):
        hub = self.home / '.magnitude/models/hub'
        for path in ('models--example--tiny-MTP-GGUF/snapshots/a/Q4/tiny-Q4.gguf', 'models--example--tiny-MTP-GGUF/snapshots/a/mmproj-tiny.gguf',
                     'models--example--tiny-MTP-GGUF/snapshots/a/MTP/mtp-tiny.gguf', 'models--maker--tiny-GGUF/snapshots/b/dflash-tiny-Q4.gguf',
                     'models--maker--tiny-GGUF/snapshots/b/tiny-DFlash2-BF16.gguf', 'models--maker--other/snapshots/c/tiny-LiLiCorr.gguf'):
            self.program(hub / path, 'x')
        self.assertEqual(self.run_hosts('models', 'magnitude').stdout.splitlines(), ['hf:example/tiny-MTP-GGUF/Q4/tiny-Q4.gguf'])

    def test_a_link_to_a_page_about_a_model_counts_as_its_name(self):
        hub = 'https://huggingface.co/example/tiny-GGUF'
        cases = [
            ('ollama', 'https://ollama.com/library/tiny:7b', 'tiny:7b'), ('ollama', 'https://ollama.com/library/tiny/tags', 'tiny'),
            ('ollama', 'https://ollama.com/someone/tiny?x=1', 'someone/tiny'), ('ollama', 'ollama run tiny:7b', 'tiny:7b'),
            ('ollama', 'https://ollama.com/library', None), ('ollama', hub, None),
            ('lmstudio', 'https://lmstudio.ai/models/maker/tiny', 'maker/tiny'), ('lmstudio', 'https://lmstudio.ai/models/tiny/', 'tiny'),
            ('lmstudio', hub, hub), ('lmstudio', 'https://lmstudio.ai/models', None), ('lmstudio', 'https://ollama.com/library/tiny', None),
            ('magnitude', hub + '/blob/main/tiny-Q4.gguf?x=1', hub + '/blob/main/tiny-Q4.gguf?x=1'), ('magnitude', 'example/tiny-GGUF:Q4', 'example/tiny-GGUF:Q4'),
            ('magnitude', MODEL, MODEL), ('magnitude', 'https://magnitude.dev/models/tiny', None),
            ('vllm', hub + '/tree/main?x=1#top', 'example/tiny-GGUF'), ('vllm', 'https://huggingface.co/example', None), ('vllm', '', None)]
        script = """
import json, sys
sys.path.insert(0, sys.argv[1])
import hosts
def read(host, name):
    try:
        return hosts.model_name(hosts.host_by_id(host), name)
    except ValueError as error:
        assert 'zum Beispiel' in str(error)
print(json.dumps([read(host, name) for host, name in json.loads(sys.argv[2])]))"""
        result = subprocess.run([sys.executable, '-c', script, str(SCRIPT.parent), json.dumps([case[:2] for case in cases])], capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout or 'null'), [case[2] for case in cases], result.stderr)

    def test_lm_studio_and_the_hugging_face_runtimes_load_from_a_link(self):
        python = self.home / '.venv-vllm-metal/bin/python'
        self.program(python.parent / 'vllm', '#!/bin/sh\n')
        self.program(python, '#!/bin/sh\necho "$4" >> "$FAKE_LOG"\n')
        link = 'https://huggingface.co/example/tiny'
        self.assertEqual(self.run_hosts('check', 'vllm', link).stdout, 'ok\n')
        self.assertIn('mlx-community/', self.run_hosts('check', 'vllm', 'https://example.invalid/a/b').stderr)      # says what a name looks like
        self.run_hosts('pull', 'vllm', link + '/tree/main?x=1')
        self.program(self.system / 'Applications/LM Studio.app/Contents/Resources/app/.webpack/lms', FAKE_LMS)
        for name in ('example/tiny@q4', 'example/tiny-GGUF/tiny.gguf', link):
            self.assertIn('wurde nicht geladen', self.run_hosts('pull', 'lmstudio', name).stderr)
        self.assertEqual(self.log.read_text().splitlines(), ['example/tiny', 'get example/tiny@q4', f'get {link}@q4',
                                                             f'get {link}-GGUF/blob/main/tiny.gguf', f'get {link}'])

    def test_a_hugging_face_model_is_loaded_with_the_python_of_the_runtime(self):
        self.assertIn('ist nicht installiert', self.run_hosts('pull', 'vllm', 'example/tiny').stderr)
        binary = self.program(self.home / '.venv-vllm-metal' / 'bin' / 'vllm', '#!/bin/sh\n')
        self.assertIn('gehört kein Python', self.run_hosts('pull', 'vllm', 'example/tiny').stderr)
        self.program(binary.parent / 'python', '#!/bin/sh\necho "$1 $2 $4" >> "$FAKE_LOG"\ncase "$4" in example/fails) exit 1 ;; esac\n')
        for name in ('tiny', '../x/y', '-x/y', 'a/b c', 'a/b/c'):
            self.assertIn('Ungültiger Modellname', self.run_hosts('pull', 'vllm', name).stderr)
        self.assertEqual(self.run_hosts('pull', 'vllm').returncode, 2)
        self.assertFalse(self.log.exists())
        self.assertIn('wurde nicht geladen', self.run_hosts('pull', 'vllm', 'example/fails').stderr)
        result = self.run_hosts('pull', 'vllm', 'example/tiny')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ['-I -c example/fails', '-I -c example/tiny'])

    def test_lm_studio_loads_under_the_exact_name_and_frees_only_what_agents_loaded(self):
        self.program(self.system / 'Applications/LM Studio.app/Contents/Resources/app/.webpack/lms', FAKE_LMS)
        state = self.tmp / 'lms.json'
        mine = {'identifier': 'mine', 'contextLength': 4096, 'ttlMs': None}
        state.write_text(json.dumps({'running': True, 'server': 0, 'loaded': [mine, {'identifier': 'example/big', 'contextLength': 32768, 'ttlMs': 5}]}))
        result = self.run_hosts('load', 'lmstudio', 'example/tiny-GGUF/tiny.gguf', '32768')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('höchstens 8192 Token', result.stdout)
        tiny = {'identifier': 'example/tiny-GGUF/tiny.gguf', 'contextLength': 8192, 'ttlMs': 3600000}
        self.assertEqual(json.loads(state.read_text())['loaded'], [mine, tiny])
        self.assertIn('load tiny --identifier example/tiny-GGUF/tiny.gguf', self.log.read_text())
        self.log.unlink()
        self.assertEqual(self.run_hosts('load', 'lmstudio', 'example/tiny-GGUF/tiny.gguf', '32768').returncode, 0)
        self.assertNotIn('load', self.log.read_text())                                          # already there: no second copy
        self.assertEqual(self.run_hosts('load', 'lmstudio', 'example/unknown', '32768').returncode, 1)
        self.assertEqual(json.loads(state.read_text())['loaded'], [mine, tiny])                 # a name that does not exist costs nobody their model

    def test_lm_studio_server_ends_with_the_session_but_the_open_app_stays(self):
        self.program(self.system / 'Applications/LM Studio.app/Contents/Resources/app/.webpack/lms', FAKE_LMS)
        state = self.tmp / 'lms.json'
        mine, agents = {'identifier': 'mine', 'ttlMs': None}, {'identifier': 'agents', 'ttlMs': 5}
        self.addCleanup(lambda: subprocess.run(['pkill', '-f', str(self.tmp / 'www')]))
        env = dict(os.environ, HOME=str(self.home), LOCAL_DEV_SYSTEM_ROOT=str(self.system), FAKE_LOG=str(self.log), LOCAL_DEV_HOSTS_POLL_SECONDS='0.2')
        for case, before, after in (('LM Studio was closed', False, (False, [])), ('it was open', True, (True, [mine])), ('the person quits it', True, None)):
            with self.subTest(case), socket.socket() as reservation:
                reservation.bind(('127.0.0.1', 0))
                port = str(reservation.getsockname()[1])
                reservation.close()
                state.write_text(json.dumps({'running': before, 'server': 0, 'loaded': [mine, agents] if before else []}))
                serve = subprocess.Popen([sys.executable, str(SCRIPT), 'serve', 'lmstudio', port], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                self.addCleanup(serve.kill)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and not json.loads(state.read_text() or '{}').get('server'):
                    time.sleep(0.05)
                server = json.loads(state.read_text())['server']
                time.sleep(1)
                self.assertIsNone(serve.poll())
                if after is None:
                    state.write_text(json.dumps({'running': False, 'server': 0, 'loaded': []}))
                    os.kill(server, signal.SIGKILL)
                else:
                    serve.terminate()
                _, error = serve.communicate(timeout=8 if after is None else 5)                                          # launcher.zsh kills after 5 seconds
                now = json.loads(state.read_text())
                self.assertEqual((now['running'], now['loaded'], now['server']), (*(after or (False, [])), 0))
                self.assertEqual(serve.returncode, 1 if after is None else 0, error)

    def test_a_runtime_in_use_by_local_dev_is_not_removed(self):
        self.removable()
        self.serve()
        config = json.loads(json.dumps(EXAMPLE))
        config['providers']['magnitude']['health_url'] = self.providers()['providers']['magnitude']['health_url']
        config.update(provider='magnitude', model=MODEL)
        self.config.write_text(json.dumps(config), encoding='utf-8')
        self.program(self.tmp / 'state' / 'active-session.json', json.dumps({'provider': 'magnitude', 'model': MODEL, 'framework': 'opencode'}))
        self.program(self.home / '.magnitude/models/hub/models--example--tiny-GGUF/snapshots/abc/tiny-Q4.gguf', 'x')
        for command in (('check-remove', 'magnitude'), ('remove', 'magnitude'), ('remove-model', 'magnitude', MODEL)):
            self.assertIn('läuft gerade in Local Dev', self.run_hosts(*command).stderr)
        self.assertTrue(self.binary.exists())
        self.assertFalse(self.log.exists())

    def test_downloaded_models_are_listed_without_the_program_and_without_helper_files(self):
        snapshot = self.home / '.magnitude' / 'models' / 'hub' / 'models--example--tiny--GGUF' / 'snapshots' / 'abc'
        for name in ('tiny-Q4.gguf', 'sub/big-00001-of-00002.gguf', 'sub/big-00002-of-00002.gguf', 'mmproj-tiny.gguf'):
            path = snapshot / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('x')
        expected = ['hf:example/tiny--GGUF/sub/big-00001-of-00002.gguf', 'hf:example/tiny--GGUF/tiny-Q4.gguf']
        self.assertEqual(self.listed()['models'], expected)
        self.assertEqual(self.run_hosts('models', 'magnitude').stdout.split(), expected)
        self.assertFalse(self.log.exists())

    def test_pull_waits_until_the_model_is_ready(self):
        self.serve()
        result = self.run_hosts('pull', 'magnitude', 'example/tiny-GGUF:Q4')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('50 %', result.stdout)
        self.assertIn(f'✓ {MODEL} ist bereit', result.stdout)

    def test_ctrl_c_in_the_terminal_cancels_the_download_before_the_service_ends(self):
        """Through the real Terminal wrapper: the whole process group gets the signal, as when someone presses Ctrl-C or closes the window."""
        for sent in (signal.SIGINT, signal.SIGHUP):
            with self.subTest(sent.name):
                self.log.unlink(missing_ok=True)
                with socket.socket() as reservation:
                    reservation.bind(('127.0.0.1', 0))
                    port = reservation.getsockname()[1]
                self.write_config({'magnitude': {'health_url': f'http://127.0.0.1:{port}/health'}})
                self.program(self.binary, f"""#!{sys.executable}
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
open({str(self.log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')
if sys.argv[1] == 'serve':
    import os, threading
    threading.Timer(60, lambda: os._exit(0)).start()                            # never outlives a failed test for long
    class Healthy(SimpleHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
    HTTPServer(('127.0.0.1', {port}), Healthy).serve_forever()
elif sys.argv[2] == 'cancel':
    import time, urllib.request
    time.sleep(0.6)                                                             # the real one needs about this long
    urllib.request.urlopen('http://127.0.0.1:{port}/health', timeout=2)          # only works while the service still runs
    open({str(self.log)!r}, 'a').write('cancelled\\n')
elif sys.argv[2] == 'pull':
    print('{{"_tag": "Model", "modelId": "{MODEL}"}}')
else:
    print('{{"models": [{{"modelId": "{MODEL}", "acquisitionState": {{"_tag": "Installing"}}}}]}}')
""")
                env = dict(os.environ, HOME=str(self.home), LOCAL_DEV_CONFIG_FILE=str(self.config), LOCAL_DEV_HOSTS_POLL_SECONDS='0.2', TERM_PROGRAM='')
                # A background job inherits "ignore Ctrl-C"; a Terminal does not.
                process = subprocess.Popen([sys.executable, str(ROOT / 'core' / 'terminal_session.py'), sys.executable, str(SCRIPT), 'pull', 'magnitude', 'example/tiny'],
                                           env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True,
                                           preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
                self.addCleanup(process.wait)
                self.addCleanup(process.kill)
                self.wait_for(lambda: self.log.exists() and 'models list' in self.log.read_text())
                os.killpg(process.pid, sent)
                process.wait(timeout=20)
                self.wait_for(lambda: 'cancelled' in self.log.read_text())

                def stopped():
                    with socket.socket() as probe:
                        return probe.connect_ex(('127.0.0.1', port)) != 0
                self.wait_for(stopped)

    def wait_for(self, condition):
        deadline = time.monotonic() + 20
        while not condition():
            self.assertLess(time.monotonic(), deadline, 'timed out')
            time.sleep(0.1)

    def test_pull_reports_why_nothing_was_loaded(self):
        self.serve()
        full = '{"_tag":"InstallFailed","failure":{"_tag":"InsufficientDiskSpace"}}'
        for name, message in (('unknown/repo', 'Repository not found.'), ('many/versions', 'nicht eindeutig'),
                              ('https://huggingface.co/example/quants', 'Magnitude: Name a version. Eindeutig ist der Link zu einer .gguf-Datei'), ('-x', 'Ungültiger Modellname'),
                              ('example/tiny-GGUF', 'Platz auf der Festplatte')):
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                result = self.run_hosts('pull', 'magnitude', name, FAKE_STATE=full)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)


if __name__ == '__main__':
    unittest.main()
