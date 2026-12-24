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
# `recommend` grows the way the real one does: nothing, the big model, then the small one.
FAKE_MAGNITUDE = '''#!/bin/sh
echo "$*" >> "$FAKE_LOG"
case "$2" in
  recommend)
    big='{"model":{"modelId":"hf:example/big-GGUF/big.gguf","storageBytes":33000000000,"presentation":{"displayName":"Big"}}}'
    tiny='{"model":{"modelId":"MODEL","storageBytes":700000000,"presentation":{"displayName":"Tiny"}}}'
    case "$(grep -c '^models recommend' "$FAKE_LOG")" in 1) echo '{"models":[]}' ;; 2) echo "{\\"models\\":[$big]}" ;; *) echo "{\\"models\\":[$big,$tiny]}" ;; esac ;;
  pull) case "$3" in
      unknown/*) echo '{"error":{"message":"Repository not found."}}'; exit 1 ;;
      many/*) echo '{"_tag":"HuggingFace"}' ;;
      *) echo '{"_tag":"HuggingFace","added":{"modelId":"MODEL"}}' ;;
    esac ;;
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

    def run_hosts(self, *args, stdin='', **extra):
        env = dict(os.environ, HOME=str(self.home), PATH=f'{self.bin}:/usr/bin:/bin', LOCAL_DEV_CONFIG_FILE=str(self.config),
                   LOCAL_DEV_SYSTEM_ROOT=str(self.system), LOCAL_DEV_STATE_DIR=str(self.tmp / 'state'), FAKE_LOG=str(self.log), LOCAL_DEV_HOSTS_POLL_SECONDS='0.2', **dict({'FAKE_INSTALLER': '', 'FAKE_STATE': ''}, **extra))
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=40, env=env, input=stdin)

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
        for command in ('check', 'install', 'check-remove', 'remove', 'add', 'pull', 'executable'):
            result = self.run_hosts(command, '../x')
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

    def test_a_runtime_in_use_by_local_dev_is_not_removed(self):
        self.removable()
        self.serve()
        config = json.loads(json.dumps(EXAMPLE))
        config['providers']['magnitude']['health_url'] = self.providers()['providers']['magnitude']['health_url']
        config.update(provider='magnitude', model=MODEL)
        self.config.write_text(json.dumps(config), encoding='utf-8')
        self.program(self.tmp / 'state' / 'active-session.json', json.dumps({'provider': 'magnitude', 'model': MODEL, 'framework': 'opencode'}))
        for command in ('check-remove', 'remove'):
            self.assertIn('läuft gerade in Local Dev', self.run_hosts(command, 'magnitude').stderr)
        self.assertTrue(self.binary.exists())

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

    def test_pull_waits_until_the_model_is_ready_and_offers_what_fits_this_mac(self):
        self.serve()
        result = self.run_hosts('pull', 'magnitude', 'example/tiny-GGUF:Q4')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('50 %', result.stdout)
        self.assertIn(f'✓ {MODEL} ist bereit', result.stdout)
        self.log.unlink()
        result = self.run_hosts('pull', 'magnitude', stdin='2\n')
        self.assertIn('2) Tiny  0.7 GB', result.stdout)
        self.assertIn(f'models pull {MODEL} --json', self.log.read_text())
        self.log.unlink()
        self.assertIn('nichts geladen', self.run_hosts('pull', 'magnitude', stdin='\n').stdout)
        self.assertNotIn('pull', self.log.read_text())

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
        for name, message in (('unknown/repo', 'Repository not found.'), ('many/versions', 'nicht eindeutig'), ('-x', 'Ungültiger Modellname'),
                              ('example/tiny-GGUF', 'Platz auf der Festplatte')):
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                result = self.run_hosts('pull', 'magnitude', name, FAKE_STATE=full)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)


if __name__ == '__main__':
    unittest.main()
