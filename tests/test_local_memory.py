"""Memory overview before a start (local-dev/memory.py). It only ever ends the throwaway processes started here."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'local-dev'))
import memory  # noqa: E402

GB = 10 ** 9


class Forecast(unittest.TestCase):
    def test_every_state(self):
        def text(free, per_token=100_000, limit=40960):
            return memory.forecast(free * GB, 10 * GB, per_token, limit, 5 * GB)
        self.assertEqual(text(8), 'Modell passt nicht, es fehlen 2,0 GB')
        self.assertEqual(text(14), 'knapp, es fehlen 1,0 GB Reserve')
        self.assertEqual(text(17), 'Kontext ca. 19.456 von 40.960 Token')
        self.assertEqual(text(20), 'voller Kontext 40.960 Token, 0,9 GB Luft')
        self.assertEqual(text(17, per_token=0), 'Modell passt, 2,0 GB Luft')
        self.assertEqual(memory.forecast(9 * GB, 0, 0, 0, 5 * GB), 'Bedarf des Modells unbekannt')

    def test_magnitude_names_its_need(self):
        rungs = {'rungs': [{'tokens': 101_000, 'memoryBytes': 11 * GB}, {'tokens': 1000, 'memoryBytes': 10 * GB}]}
        with mock.patch.object(memory.hosts, 'output', return_value=json.dumps(rungs)):
            base, per_token = memory.need('demo', magnitude='magnitude')
        self.assertEqual((round(base), per_token), (9_990_000_000, 10_000))

    def test_without_an_answer_the_files_count(self):
        entries = [{'store': 'ollama', 'name': 'demo', 'size': 4 * GB, 'partial': False}]
        with mock.patch.object(memory.hosts, 'output', return_value=''), mock.patch.object(memory.hosts, 'model_details', return_value=entries):
            self.assertAlmostEqual(memory.need('demo', 7, 'magnitude')[0], 4.4 * GB)
            self.assertEqual(memory.need('other', 7), (0, 7))


class Groups(unittest.TestCase):
    def test_programs_with_what_they_started(self):
        me = os.getpid()
        table = {pid: (parent, 'start', path, True) for pid, parent, path in (
            (me, 11, '/opt/python3'), (11, 10, '/bin/zsh'), (10, 1, '/Applications/Terminal.app/Contents/MacOS/Terminal'),
            (20, 10, '-zsh'), (21, 20, 'claude'), (22, 21, '/bin/zsh'), (23, 22, '/opt/bin/node'), (24, 23, '/opt/bin/node'),
            (30, 20, '/opt/bin/npm'), (31, 30, '/bin/sh'), (32, 31, '/opt/bin/node'),
            (40, 1, '/opt/bin/server'), (41, 40, '/opt/bin/worker'),
            (50, 1, '/usr/libexec/helper'), (51, 1, '/Applications/Demo.app/Contents/MacOS/Demo'),
            (60, 1, '/Library/Python.framework/Resources/Python.app/Contents/MacOS/Python'))}
        self.assertEqual(memory.groups(table, server=40), {21: [21], 23: [23, 24], 30: [30, 32], 60: [60]})


@unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
class Offer(unittest.TestCase):
    def test_ends_only_the_chosen_program(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            pids = {}
            for name in ('chosen-demo', 'other-demo'):
                folder = directory / name
                folder.mkdir()
                # Through a shell that ends at once: a child of this test would count as part of it.
                started = subprocess.run(['/bin/sh', '-c', '"$0" -c "import os, time; data = os.urandom(260_000_000); open(\'ready\', \'w\').close(); time.sleep(60)" '
                                          '>/dev/null 2>&1 & echo $!', sys.executable], cwd=folder, capture_output=True, text=True, check=True)
                pids[name] = int(started.stdout)
                self.addCleanup(subprocess.run, ['kill', str(pids[name])], stderr=subprocess.DEVNULL)
                deadline = time.monotonic() + 20
                while not (folder / 'ready').exists():
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.1)
            dialog = directory / 'osascript'
            dialog.write_text(f'''#!{sys.executable}
import json, sys
sys.stdin.read()
print(json.dumps([row for row in json.loads(sys.argv[5]) if "chosen-demo" in row]))
''')
            dialog.chmod(0o755)

            def offer(*extra):
                return subprocess.run([sys.executable, str(ROOT / 'local-dev/memory.py'), 'offer', '--model', 'demo', *extra],
                                      capture_output=True, text=True, timeout=60)
            shown = offer()
            self.assertEqual((shown.returncode, shown.stdout), (0, ''), shown.stderr)          # without a dialog: only the overview
            self.assertIn('chosen-demo', shown.stderr)
            result = offer('--dialog', str(dialog))
            self.assertEqual(result.stdout, 'again\n', result.stderr)
            table = memory.processes()
            self.assertNotIn(pids['chosen-demo'], table)
            self.assertIn(pids['other-demo'], table)
            self.assertEqual(offer('--dialog', str(dialog)).stdout, '')                         # nothing chosen: go on


if __name__ == '__main__':
    unittest.main()
