"""Codex-Wrapper (workspaces/codex-auto-resume.py): ein nachgebautes `codex` schreibt eine Verlaufsdatei wie das echte.

Nie das echte Codex, nie ~/.codex: CODEX_HOME, der Konfigurationsordner und PATH zeigen in einen Wegwerf-Ordner.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / 'workspaces' / 'codex-auto-resume.py'
spec = importlib.util.spec_from_file_location('codex_auto_resume', WRAPPER)
wrapper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wrapper)

SESSION_ID = '01a00000-0000-7000-8000-000000000001'

# Das nachgebaute codex: `resume …` schreibt nur seine Argumente auf. Sonst legt es eine Sitzung an, schreibt die Zeilen aus
# FAKE_LINES (JSON-Liste; "NOW+n" wird zur Zeit) und wartet, bis es beendet wird oder FAKE_EXIT_AFTER abläuft.
FAKE_CODEX = r'''#!/usr/bin/env python3
import datetime, json, os, sys, time
from pathlib import Path
log = Path(os.environ['FAKE_LOG'])
if sys.argv[1:2] == ['resume']:
    log.write_text(json.dumps(sys.argv[1:]))
    sys.exit(0)
log.write_text(json.dumps(['start'] + sys.argv[1:]))
now = time.time()
day = Path(os.environ['CODEX_HOME']) / 'sessions' / datetime.date.today().strftime('%Y/%m/%d')
day.mkdir(parents=True, exist_ok=True)
stamp = datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00', 'Z')
lines = [{'timestamp': stamp, 'type': 'session_meta', 'payload': {'id': os.environ['FAKE_ID'], 'cwd': os.getcwd()}}]
for line in json.loads(os.environ.get('FAKE_LINES', '[]')):
    text = json.dumps(line)
    lines.append(json.loads(text.replace('"NOW"', str(int(now))).replace('"PAST"', str(int(now) - 100))
                            .replace('"FAR"', str(int(now) + 3 * 86400)).replace('"STAMP"', json.dumps(stamp))))
(day / f'rollout-test-{os.environ["FAKE_ID"]}.jsonl').write_text(''.join(json.dumps(l) + '\n' for l in lines))
time.sleep(float(os.environ.get('FAKE_EXIT_AFTER', '30')))
sys.exit(5)
'''


def token_count(**rate_limits):
    return {'timestamp': 'STAMP', 'type': 'event_msg', 'payload': {'type': 'token_count', 'rate_limits': rate_limits}}


class WrapperRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='vibecode-codex-')).resolve()
        self.addCleanup(lambda: subprocess.run(['/bin/rm', '-rf', str(self.tmp)]))
        (self.tmp / 'bin').mkdir()
        fake = self.tmp / 'bin' / 'codex'
        fake.write_text(FAKE_CODEX)
        fake.chmod(0o755)
        self.repo = self.tmp / 'Repo A'
        self.repo.mkdir()
        self.config = self.tmp / 'config'
        self.config.mkdir()
        self.log = self.tmp / 'codex-args.json'

    def run_wrapper(self, lines=(), exit_after=30.0, enabled=True, args=('--dangerously-bypass-approvals-and-sandbox', '--', 'mein Prompt')):
        if enabled:
            (self.config / 'codex-auto-resume').write_text('on\n')
        env = {'PATH': f'{self.tmp / "bin"}:/usr/bin:/bin', 'HOME': str(self.tmp), 'CODEX_HOME': str(self.tmp / 'codex-home'),
               'VIBECODE_CONFIG_DIR': str(self.config), 'VIBECODE_CODEX_POLL': '0.1', 'VIBECODE_CODEX_RESUME_SLACK': '0',
               'FAKE_LOG': str(self.log), 'FAKE_ID': SESSION_ID, 'FAKE_LINES': json.dumps(list(lines)),
               'FAKE_EXIT_AFTER': str(exit_after)}
        result = subprocess.run([sys.executable, str(WRAPPER), *args], cwd=self.repo, env=env, capture_output=True, text=True,
                                timeout=60, stdin=subprocess.DEVNULL)
        return result, json.loads(self.log.read_text())

    def test_after_the_weekly_limit_only_when_switched_on(self):
        hit = token_count(rate_limit_reached_type='rate_limit_reached', primary={'used_percent': 20.0, 'window_minutes': 300, 'resets_at': 'FAR'},
                          secondary={'used_percent': 100.0, 'window_minutes': 10080, 'resets_at': 'PAST'})
        (self.config / 'codex-auto-resume').write_text('weekly\n')
        result, args = self.run_wrapper([hit], enabled=False)
        self.assertEqual(args[:1], ['resume'], result.stderr)
        self.assertIn('Wochenlimit', result.stdout)

    def test_switched_off_it_is_plain_codex(self):
        result, args = self.run_wrapper([token_count(rate_limit_reached_type='rate_limit_reached')], exit_after=0.5, enabled=False)
        self.assertEqual(result.returncode, 5)
        self.assertEqual(args, ['start', '--dangerously-bypass-approvals-and-sandbox', '--', 'mein Prompt'])

    def test_after_the_reset_it_resumes_exactly_this_session(self):
        hit = token_count(rate_limit_reached_type='rate_limit_reached',
                          primary={'used_percent': 100.0, 'window_minutes': 300, 'resets_at': 'PAST'})
        result, args = self.run_wrapper([hit])
        self.assertEqual(result.returncode, 0, result.stderr)
        # Die Flags bleiben, der ursprüngliche Prompt nicht; die ID kommt aus der Datei dieses Terminals, nie --last.
        self.assertEqual(args, ['resume', '--dangerously-bypass-approvals-and-sandbox', SESSION_ID, wrapper.PROMPT])
        self.assertIn(SESSION_ID, result.stdout)

    def test_no_limit_a_new_turn_or_a_far_reset_leave_codex_alone(self):
        cases = {
            'kein Limit': [token_count(primary={'used_percent': 40.0, 'resets_at': 'PAST'})],
            'neuer Turn': [token_count(rate_limit_reached_type='rate_limit_reached', primary={'used_percent': 100.0, 'resets_at': 'PAST'}),
                           {'timestamp': 'STAMP', 'type': 'event_msg', 'payload': {'type': 'task_started'}}],
            'Wochenlimit (nur 5 Stunden an)': [token_count(rate_limit_reached_type='rate_limit_reached',
                                                           secondary={'used_percent': 100.0, 'window_minutes': 10080, 'resets_at': 'PAST'})],
        }
        for name, lines in cases.items():
            with self.subTest(name):
                result, args = self.run_wrapper(lines, exit_after=1.5)
                self.assertEqual(result.returncode, 5, result.stderr)          # Codex lief bis zu seinem eigenen Ende
                self.assertEqual(args[0], 'start')


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='vibecode-codex-')).resolve()
        self.addCleanup(lambda: subprocess.run(['/bin/rm', '-rf', str(self.tmp)]))
        # Der Schalter liegt in einem Wegwerf-Ordner (an, nur 5 Stunden), nie im echten ~/.config.
        self.flag = self.tmp / 'config' / 'codex-auto-resume'
        self.flag.parent.mkdir()
        self.flag.write_text('on\n')
        env = patch.dict(os.environ, {'VIBECODE_CONFIG_DIR': str(self.flag.parent)})
        env.start()
        self.addCleanup(env.stop)

    def write(self, name, session_id, cwd, lines=(), mtime=None):
        day = self.tmp / 'sessions' / time.strftime('%Y/%m/%d')
        day.mkdir(parents=True, exist_ok=True)
        path = day / name
        meta = {'type': 'session_meta', 'payload': {'id': session_id, 'cwd': str(cwd)}}
        path.write_text(''.join(json.dumps(line) + '\n' for line in [meta, *lines]))
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    def test_it_follows_the_newest_session_of_its_own_folder_only(self):
        now = time.time()
        mine, other = self.tmp / 'mine', self.tmp / 'other'
        self.write('rollout-old.jsonl', 'old', mine, mtime=now - 3600)              # vor dem Start: eine frühere Sitzung
        self.write('rollout-other.jsonl', 'other', other, mtime=now + 2)            # anderer Ordner (z. B. Codex 1 im Nachbarprojekt)
        self.write('rollout-a.jsonl', 'a', mine, mtime=now + 1)
        session = wrapper.Session(self.tmp, str(mine), now)
        session.poll(now)
        self.assertEqual(session.id, 'a')
        self.write('rollout-b.jsonl', 'b', mine, mtime=now + 5)                     # /new in Codex: die neuere Sitzung zählt
        session.rescan(now + 6)
        self.assertEqual(session.id, 'b')

    def test_history_from_before_the_start_never_triggers(self):
        now = time.time()
        old = '2000-01-01T00:00:00Z'
        self.write('rollout-a.jsonl', 'a', self.tmp, [{'timestamp': old, 'type': 'event_msg', 'payload': {'type': 'token_count',
                   'rate_limits': {'rate_limit_reached_type': 'rate_limit_reached'}}}], mtime=now + 1)
        session = wrapper.Session(self.tmp, str(self.tmp), now)
        session.poll(now)
        self.assertEqual(session.id, 'a')
        self.assertIsNone(session.reset_at)

    def test_a_usage_limit_error_also_counts(self):
        session = wrapper.Session(self.tmp, str(self.tmp), 0)
        session.rate_limits = {'primary': {'used_percent': 40.0, 'resets_at': 1500}}
        session.handle({'type': 'event_msg', 'payload': {'type': 'error', 'codex_error_info': 'usage_limit_reached'}}, 1000)
        self.assertEqual(session.reset_at, 1500)
        session.handle({'type': 'event_msg', 'payload': {'type': 'error', 'message': 'stream disconnected'}}, 1000)
        session.handle({'type': 'event_msg', 'payload': {'type': 'task_started'}}, 1000)
        self.assertIsNone(session.reset_at)

    def test_reset_time_and_limits(self):
        now = 1000
        five, week = {'window_minutes': 300}, {'window_minutes': 10080}
        self.assertEqual(wrapper.reset_time({'primary': dict(five, used_percent=100, resets_at=1500),
                                             'secondary': dict(week, used_percent=100, resets_at=1800)}, now), (1800, 'weekly'))   # beide voll: das spätere
        self.assertEqual(wrapper.reset_time({'rate_limit_reached_type': 'x', 'primary': dict(five, used_percent=90, resets_at=1500),
                                             'secondary': dict(week, used_percent=20, resets_at=9000)}, now), (1500, 'hourly'))
        self.assertEqual(wrapper.reset_time({}, now), (now + wrapper.FALLBACK_WAIT, 'hourly'))
        session = wrapper.Session(self.tmp, str(self.tmp), 0)
        flag = self.flag
        weekly_hit = {'secondary': dict(week, used_percent=100, resets_at=now + 3 * 86400)}
        session.rate_limits = weekly_hit
        session.hit(now)
        self.assertIsNone(session.reset_at)                                         # Wochenlimit: nur mit „weekly“
        flag.write_text('weekly\n')
        session.hit(now)
        self.assertEqual((session.reset_at, session.kind), (now + 3 * 86400, 'weekly'))   # dann auch über Tage
        session.resumes = wrapper.MAX_RESUMES
        session.hit(now)
        self.assertIsNone(session.reset_at)                                         # nach drei Fortsetzungen in Folge nicht mehr


if __name__ == '__main__':
    unittest.main()
