"""Ollama models (local-dev/models.py), used the way the window does: through hosts.py. Only throwaway folders and a fake `ollama`, never the real one."""
import importlib.util
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'local-dev' / 'hosts.py'
spec = importlib.util.spec_from_file_location('local_models', SCRIPT.with_name('models.py'))
models = importlib.util.module_from_spec(spec)
spec.loader.exec_module(models)


FAKE_SERVICE = '''
import http.server, os
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
    def log_message(self, *args): pass
host, port = os.environ['OLLAMA_HOST'].split(':')
open(os.environ['FAKE_LOG'] + '.pid', 'w').write(f"{os.getpid()} {os.environ.get('OLLAMA_NOPRUNE')}")
http.server.HTTPServer((host, int(port)), Handler).serve_forever()
'''


def free_port():
    with socket.socket() as found:
        found.bind(('127.0.0.1', 0))
        return found.getsockname()[1]


class ModelsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='vibecode-models-'))
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.models = self.tmp / 'models'
        self.log = self.tmp / 'calls.log'
        self.fake = self.tmp / 'ollama'
        self.fake.write_text('#!/bin/sh\necho "$OLLAMA_HOST $*" >> "$FAKE_LOG"\n[ "$1" = rm ] && [ -n "$FAKE_RM_FAIL" ] && { echo "$FAKE_RM_FAIL" >&2; exit 1; }\n[ -n "$FAKE_FAIL" ] && { echo "$FAKE_FAIL" >&2; exit 1; }\n'
                             f'[ "$1" = serve ] && exec "{sys.executable}" -c "$FAKE_SERVICE"\nexit 0\n')
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IXUSR)
        self.config = self.tmp / 'local-ai.json'
        self.write_config()

    def write_config(self, **provider):
        profile = dict({'type': 'ollama', 'name': 'Ollama (lokal)', 'default_model': 'deepseek-coder:6.7b', 'host': '127.0.0.1',
                        'port': 11434, 'server_command': str(self.fake)}, **provider)
        self.config.write_text(json.dumps({'providers': {'mlx': {'type': 'mlx'}, 'ollama': profile}}), encoding='utf-8')

    def manifest(self, name, layers=(100, 20), namespace='library', host='registry.ollama.ai'):
        model, _, tag = name.rpartition(':')
        path = self.models / 'manifests' / host / namespace / model / tag
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'config': {'size': 5}, 'layers': [{'size': size} for size in layers]}), encoding='utf-8')

    def run_hosts(self, *args, script=SCRIPT, **extra):
        env = dict(os.environ, HOME=str(self.tmp), HF_HOME='', PATH='/usr/bin:/bin', LOCAL_DEV_SYSTEM_ROOT=str(self.tmp / 'system'),
                   LOCAL_DEV_STATE_DIR=str(self.tmp / 'state'), LOCAL_DEV_CONFIG_FILE=str(self.config), OLLAMA_MODELS=str(self.models),
                   FAKE_LOG=str(self.log), FAKE_FAIL='', FAKE_SERVICE=FAKE_SERVICE, LOCAL_DEV_HOSTS_POLL_SECONDS='0.05')
        env.update(extra)
        return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, timeout=30, env=env, stdin=subprocess.DEVNULL)

    def listing(self, **extra):
        result = self.run_hosts('list', **extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def ollama(self):
        return next(host for host in self.listing()['hosts'] if host['id'] == 'ollama')

    def test_ollama_prefers_the_app_for_mlx_and_respects_explicit_commands(self):
        bundled = self.tmp / 'Ollama.app' / 'Contents' / 'Resources' / 'ollama'
        bundled.parent.mkdir(parents=True)
        bundled.symlink_to(self.fake)
        with patch.object(models, 'OLLAMA_APP_DIR', str(bundled.parent)), patch.dict(os.environ, PATH=str(self.tmp)):
            self.assertEqual(models.resolve_executable('ollama'), str(bundled))
            self.assertEqual(models.resolve_executable(str(self.fake)), str(self.fake))
            bundled.unlink()
            self.assertEqual(models.resolve_executable('ollama'), str(self.fake))

    def test_installed_models_come_from_the_manifests_with_name_and_size(self):
        self.manifest('qwen2.5-coder:7b')
        self.manifest('llama3.1:8b', layers=(1000,))
        self.manifest('tool:latest', namespace='someone')
        self.manifest('private:1b', namespace='team', host='registry.example.invalid')
        found = {model['name']: model['size'] for model in self.listing()['models']}
        self.assertEqual(found, {'qwen2.5-coder:7b': 125, 'llama3.1:8b': 1005, 'someone/tool:latest': 125,
                                 'registry.example.invalid/team/private:1b': 125})
        self.assertTrue(all((model['store'], model['runtime'], model['partial']) == ('ollama', 'Ollama', False) and len(model['modified']) == 10
                            for model in self.listing()['models']))
        self.assertEqual(self.ollama()['models'], sorted(found, key=str.casefold))
        self.assertEqual(self.run_hosts('models', 'ollama').stdout.split(), sorted(found, key=str.casefold))       # what launcher.zsh offers

    def test_listing_never_calls_ollama_and_survives_missing_or_broken_files(self):
        self.manifest('ok:1b')
        broken = self.models / 'manifests' / 'registry.ollama.ai' / 'library' / 'broken' / 'latest'
        broken.parent.mkdir(parents=True)
        broken.write_text('{kein json', encoding='utf-8')
        (self.models / 'manifests' / 'registry.ollama.ai' / 'library' / 'tiefer' / 'a' / 'b').mkdir(parents=True)   # wrong depth
        found = {model['name']: model['size'] for model in self.listing()['models']}
        self.assertEqual(found, {'broken:latest': 0, 'ok:1b': 125})                # a manifest nobody can read counts 0 bytes
        self.assertFalse(self.log.exists())                                        # the fake was never started
        self.assertEqual(self.listing(OLLAMA_MODELS=str(self.tmp / 'nothing'))['models'], [])

    def test_models_are_listed_only_while_ollama_can_remove_them(self):
        self.manifest('a:1b')
        self.assertTrue(self.ollama()['installed'])                                # a program of the person's own, named in the profile
        self.write_config(server_command=str(self.tmp / 'gibt-es-nicht'))
        self.assertEqual((self.ollama()['installed'], self.listing()['models']), (False, []))
        for command in (('pull', 'ollama'), ('remove-model', 'ollama')):
            result = self.run_hosts(*command, 'a:1b')
            self.assertEqual(result.returncode, 1, command)
            self.assertRegex(result.stderr, 'Ollama (ist nicht installiert|wurde nicht gefunden)')

    def running_service(self):
        """An Ollama that is already open."""
        port = free_port()
        self.write_config(port=port)
        process = subprocess.Popen([sys.executable, '-c', FAKE_SERVICE], env=dict(os.environ, OLLAMA_HOST=f'127.0.0.1:{port}', FAKE_LOG=str(self.tmp / 'open')))
        self.addCleanup(lambda: (process.kill(), process.wait()))
        for _ in range(200):
            with socket.socket() as probe:
                if probe.connect_ex(('127.0.0.1', port)) == 0:
                    return port, process
            time.sleep(0.05)
        self.fail('fake service did not start')

    def test_remove_with_ollama_closed_runs_it_only_for_that_long(self):
        for fail in ('', 'kaputt'):
            self.manifest('qwen2.5-coder:7b')
            port = free_port()
            self.write_config(port=port)
            result = self.run_hosts('remove-model', 'ollama', 'qwen2.5-coder:7b', FAKE_RM_FAIL=fail)
            self.assertEqual(result.returncode, 1 if fail else 0, result.stderr)
            self.assertIn('kaputt' if fail else 'wurde entfernt.', result.stderr if fail else result.stdout.splitlines()[-1])
            self.assertEqual(self.log.read_text().splitlines(), [f'127.0.0.1:{port} serve', f'127.0.0.1:{port} rm qwen2.5-coder:7b'])
            pid, noprune = Path(f'{self.log}.pid').read_text().split()
            self.assertEqual(noprune, '1')
            self.assertRaises(ProcessLookupError, os.kill, int(pid), 0)
            self.log.unlink()
        broken = self.run_hosts('remove-model', 'ollama', 'qwen2.5-coder:7b', FAKE_SERVICE='raise SystemExit(1)')
        self.assertIn('Ollama ist nicht gestartet', broken.stderr)

    def test_remove_runs_ollama_rm_for_an_installed_model_only(self):
        self.manifest('qwen2.5-coder:7b')
        port, process = self.running_service()
        ok = self.run_hosts('remove-model', 'ollama', 'qwen2.5-coder:7b')
        self.assertEqual((ok.returncode, ok.stdout.strip()), (0, '„qwen2.5-coder:7b“ wurde entfernt.'))
        self.assertEqual(self.log.read_text().strip(), f'127.0.0.1:{port} rm qwen2.5-coder:7b')
        self.assertIsNone(process.poll())                                          # an open Ollama stays open
        self.log.unlink()
        other = self.run_hosts('remove-model', 'ollama', 'llama3.1:8b')
        self.assertEqual(other.returncode, 1)
        self.assertIn('nicht geladen', other.stderr)
        self.assertFalse(self.log.exists())

    def test_remove_reports_why_ollama_failed(self):
        self.manifest('qwen2.5-coder:7b')
        self.running_service()
        failed = self.run_hosts('remove-model', 'ollama', 'qwen2.5-coder:7b', FAKE_FAIL='could not connect to ollama app, is it running?')
        self.assertEqual(failed.returncode, 1)
        self.assertIn('could not connect to ollama app, is it running?', failed.stderr)

    def test_names_are_checked_before_anything_runs(self):
        for bad in ('-oProxy', '--force', 'a b', '../x', 'x;rm', '', 'a:b:c', 'x' * 400, 'ok\nname'):
            for command in ('check', 'pull'):
                with self.subTest(command=command, name=bad):
                    result = self.run_hosts(command, 'ollama', bad)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn('Ungültiger Modellname', result.stderr)
        self.assertEqual(self.run_hosts('check', 'ollama', 'qwen2.5-coder:7b').stdout, 'ok\n')
        self.assertFalse(self.log.exists())

    def test_pull_replaces_itself_with_ollama_pull_and_the_configured_endpoint(self):
        self.write_config(port=11999)
        result = self.run_hosts('pull', 'ollama', 'https://ollama.com/library/qwen2.5-coder:7b')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text().strip(), '127.0.0.1:11999 pull qwen2.5-coder:7b')

    def test_the_launcher_asks_for_the_usual_program(self):
        script = SCRIPT.with_name('models.py')
        self.assertEqual(self.run_hosts('executable', script=script).returncode, 1)
        self.assertEqual(self.run_hosts('executable', script=script, PATH=f'{self.tmp}:/usr/bin:/bin').stdout.strip(), str(self.fake))
        self.assertEqual(self.run_hosts('list', script=script).returncode, 2)


if __name__ == '__main__':
    unittest.main()
