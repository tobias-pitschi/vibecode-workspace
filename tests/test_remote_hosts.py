import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('remote_hosts',
    Path(__file__).resolve().parents[1] / 'workspaces' / 'remote-hosts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class RemoteHostTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='vibecode-hosts-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.config = self.base / 'config'

    def repo(self, path, worktree=False):
        path.mkdir(parents=True)
        marker = path / '.git'
        if worktree:
            marker.write_text('gitdir: /elsewhere/worktrees/test\n')
        else:
            marker.mkdir()
        return str(path)

    def fake_ssh(self):
        executable = self.base / 'bin' / 'ssh'
        executable.parent.mkdir()
        executable.write_text('''#!/usr/bin/env python3
import json, os, subprocess, sys
with open(os.environ['SSH_ARGS_CAPTURE'], 'w') as handle:
    json.dump(sys.argv[1:], handle)
sys.stdout.buffer.write(b'Login banner before scanner\\n')
sys.stdout.buffer.flush()
result = subprocess.run(['/bin/sh', '-c', sys.argv[-1]], input=sys.stdin.buffer.read())
raise SystemExit(result.returncode)
''')
        executable.chmod(0o755)
        args_file = self.base / 'ssh-args.json'
        return {'PATH': str(executable.parent) + os.pathsep + os.environ['PATH'],
                'SSH_ARGS_CAPTURE': str(args_file)}, args_file

    def test_recursive_scan_detects_nested_repos_and_worktrees_and_skips_dependencies(self):
        remote_home = self.base / 'server-home'
        a = self.repo(remote_home / 'projects' / "Repo 'ä' #1%")
        b = self.repo(remote_home / 'nested' / 'group' / 'worktree', worktree=True)
        self.repo(remote_home / 'projects' / 'node_modules' / 'vendor')
        self.repo(remote_home / '.cache' / 'clone')
        self.repo(remote_home / 'Library' / 'clone')
        self.repo(Path(a) / '.git' / 'nested')
        env, capture = self.fake_ssh()
        with patch.dict(os.environ, {**env, 'HOME': str(remote_home)}):
            paths, partial, sessions = r.scan('user@server', '~')
            self.assertEqual(paths, sorted([a, b]))
            self.assertEqual(sessions, [])
            self.assertFalse(partial)
            arguments = json.loads(capture.read_text())
            self.assertIn('BatchMode=yes', arguments)
            self.assertEqual(arguments[-3:-1], ['--', 'user@server'])
            self.assertEqual(r.scan('server', '~/projects')[0], [a])

    def test_remote_root_is_a_literal_argument_even_with_shell_syntax(self):
        marker = self.base / 'must-not-exist'
        # A relative marker also proves that $() is never expanded by the shell.
        root = self.base / "quoted ' $(touch must-not-exist)"
        repo = self.repo(root / 'app')
        env, _capture = self.fake_ssh()
        with patch.dict(os.environ, env):
            self.assertEqual(r.scan('server', str(root))[0], [repo])
        self.assertFalse(marker.exists())
        self.assertFalse(Path('must-not-exist').exists())

    def test_refresh_adds_new_repos_removes_deleted_repos_and_preserves_config(self):
        r.add_host(self.config, 'spark', '~/projects')
        settings = (self.config / 'remote-hosts.json').read_text()
        with patch.object(r, 'scan', return_value=(["/repos/Repo 'ä' #1%", '/repos/old'], False, [])):
            projects = r.discover(self.config)
        self.assertEqual(projects[0], ("Repo 'ä' #1% [SSH: spark]",
            "vscode-remote://ssh-remote+spark/repos/Repo%20'%C3%A4'%20%231%25"))
        with patch.object(r, 'scan', return_value=(['/repos/new'], False, [])):
            self.assertEqual(r.discover(self.config), [('new [SSH: spark]',
                'vscode-remote://ssh-remote+spark/repos/new')])
        self.assertEqual((self.config / 'remote-hosts.json').read_text(), settings)
        self.assertEqual(r.snapshot(self.config)['spark']['paths'], ['/repos/new'])

    def test_offline_timeout_and_cached_diagnostics_preserve_last_successful_inventory(self):
        r.add_host(self.config, 'spark', '~')
        with patch.object(r, 'scan', return_value=(['/repos/app'], False, [])):
            expected = r.discover(self.config)
        original = (self.config / 'remote-repositories.json').read_text()
        log = io.StringIO()
        with patch.object(r, 'scan', side_effect=subprocess.TimeoutExpired('ssh', 15)):
            self.assertEqual(r.discover(self.config, output=log), expected)
        self.assertIn('Verwende 1', log.getvalue())
        self.assertEqual((self.config / 'remote-repositories.json').read_text(), original)
        with patch.object(r, 'scan') as scan:
            self.assertEqual(r.discover(self.config, cached=True), expected)
            scan.assert_not_called()

    def test_partial_scan_merges_previous_repos_but_a_successful_empty_scan_clears_them(self):
        r.add_host(self.config, 'spark', '~')
        with patch.object(r, 'scan', return_value=(['/repos/old'], False, [])):
            r.discover(self.config)
        with patch.object(r, 'scan', return_value=(['/repos/new'], True, [])):
            self.assertEqual(len(r.discover(self.config, output=io.StringIO())), 2)
        with patch.object(r, 'scan', return_value=([], False, [])):
            self.assertEqual(r.discover(self.config), [])
        self.assertEqual(r.snapshot(self.config)['spark']['paths'], [])

    def test_update_host_root_does_not_reuse_repos_from_old_root_and_deduplicates_host(self):
        r.add_host(self.config, 'spark', '/old')
        with patch.object(r, 'scan', return_value=(['/old/app'], False, [])):
            r.discover(self.config)
        r.add_host(self.config, 'spark', '/new/')
        self.assertEqual(r.hosts(self.config), [{'host': 'spark', 'root': '/new'}])
        self.assertEqual(r.discover(self.config, cached=True), [])

    def test_unreachable_host_does_not_hide_another_hosts_repos(self):
        r.add_host(self.config, 'offline', '~')
        r.add_host(self.config, 'online', '~')
        def scan(host, _root, _interactive):
            if host == 'offline':
                raise ValueError('Host offline')
            return ['/repos/app'], False, []
        with patch.object(r, 'scan', side_effect=scan):
            self.assertEqual(r.discover(self.config, output=io.StringIO()),
                [('app [SSH: online]', 'vscode-remote://ssh-remote+online/repos/app')])

    def test_invalid_settings_are_rejected_without_overwriting_them(self):
        r.add_host(self.config, 'spark', '~')
        original = (self.config / 'remote-hosts.json').read_text()
        for host, root in [('-option', '~'), ('spark:22', '~'), ('spark', '../repo'),
                           ('spark', '/home/../repo'), ('spark', '/path\nother')]:
            with self.assertRaises(ValueError):
                r.add_host(self.config, host, root)
            self.assertEqual((self.config / 'remote-hosts.json').read_text(), original)
        for data in [[], {'version': 2, 'hosts': []}, {'version': 1, 'hosts': 'invalid'},
                     {'version': 1, 'hosts': [{'host': 'spark', 'root': None}]}]:
            contents = json.dumps(data)
            (self.config / 'remote-hosts.json').write_text(contents)
            with self.assertRaises(ValueError):
                r.add_host(self.config, 'other', '~')
            self.assertEqual((self.config / 'remote-hosts.json').read_text(), contents)

    def test_a_folder_without_leading_slash_or_tilde_is_relative_to_home(self):
        for typed, saved in [('code/repos', '~/code/repos'), ('code/repos/', '~/code/repos'), ('code', '~/code'),
                             ('~', '~'), ('~/code', '~/code'), ('/srv/repos', '/srv/repos')]:
            r.add_host(self.config, 'spark', typed)
            self.assertEqual(r.hosts(self.config), [{'host': 'spark', 'root': saved}], typed)
        self.assertEqual(r.listing(self.config)[0]['root'], '/srv/repos')
        for bad in ('code/../x', './code', '~other/code', 'a\nb', ''):
            with self.assertRaises(ValueError, msg=repr(bad)):
                r.add_host(self.config, 'spark', bad)
        self.assertEqual(r.hosts(self.config), [{'host': 'spark', 'root': '/srv/repos'}])     # nichts überschrieben
        (self.config / 'remote-hosts.json').write_text(json.dumps({'version': 1, 'hosts': [{'host': 'spark', 'root': 'code/repos'}]}))
        self.assertEqual(r.hosts(self.config), [{'host': 'spark', 'root': '~/code/repos'}])    # auch von Hand geschrieben

    def test_quick_open_is_stored_only_when_on_listed_kept_when_the_folder_changes_and_validated(self):
        r.add_host(self.config, 'spark', '~/a')
        r.add_host(self.config, 'other', '~/b')
        r.set_quick_open(self.config, 'spark', True)
        self.assertEqual(json.loads((self.config / 'remote-hosts.json').read_text())['hosts'],
                         [{'host': 'spark', 'root': '~/a', 'quickOpen': True}, {'host': 'other', 'root': '~/b'}])
        self.assertEqual([(e['host'], e.get('quickOpen')) for e in r.listing(self.config)], [('spark', True), ('other', None)])
        r.add_host(self.config, 'spark', 'neu')                                               # anderer Ordner, gleicher Host
        self.assertEqual(r.hosts(self.config)[1], {'host': 'spark', 'root': '~/neu', 'quickOpen': True})
        r.set_quick_open(self.config, 'spark', False)
        r.set_quick_open(self.config, 'spark', False)                                         # nochmal: nichts passiert
        self.assertEqual(r.hosts(self.config), [{'host': 'other', 'root': '~/b'}, {'host': 'spark', 'root': '~/neu'}])
        with self.assertRaisesRegex(ValueError, 'nicht eingerichtet'):
            r.set_quick_open(self.config, 'unbekannt', True)
        for bad in ('ja', 1, None):
            (self.config / 'remote-hosts.json').write_text(json.dumps({'version': 1, 'hosts': [{'host': 'spark', 'root': '~', 'quickOpen': bad}]}))
            with self.assertRaisesRegex(ValueError, 'quickOpen'):
                r.hosts(self.config)

    def test_command_line_switches_quick_open_without_ssh(self):
        r.add_host(self.config, 'spark', '~')
        for mode, expected in (('on', True), ('off', None)):
            with patch.object(r.sys, 'argv', ['remote-hosts.py', 'quick', str(self.config), 'spark', mode]):
                r.main()
            self.assertEqual(r.listing(self.config)[0].get('quickOpen'), expected)

    def test_malformed_scan_protocol_never_becomes_a_successful_empty_snapshot(self):
        for result in [subprocess.CompletedProcess([], 0, stdout=b'banner only', stderr=b''),
                       subprocess.CompletedProcess([], 255, stdout=b'', stderr=b'SSH failed')]:
            with patch.object(r.subprocess, 'run', return_value=result):
                with self.assertRaises(ValueError):
                    r.scan('spark', '~')
        result = subprocess.CompletedProcess([], 3,
            stdout=b'VIBECODE_REMOTE_REPOS\0/repos/app/.git\0', stderr=b'Permission denied')
        with patch.object(r.subprocess, 'run', return_value=result):
            self.assertEqual(r.scan('spark', '~'), (['/repos/app'], True, []))

    def test_invalid_snapshot_is_not_silently_replaced_with_an_empty_inventory(self):
        r.add_host(self.config, 'spark', '~')
        for data in [[], {'version': 2, 'hosts': {}}, {'version': 1, 'hosts': []},
                     {'version': 1, 'hosts': {'spark': {'root': '~', 'paths': 'invalid'}}},
                     {'version': 1, 'hosts': {'spark': {'root': '~', 'paths': ['/repo\nother']}}},
                     {'version': 1, 'hosts': {'spark': {'root': '~', 'paths': [], 'sessions': [{'version': 1, 'name': 'x', 'paths': ['relativ']}]}}},
                     {'version': 1, 'hosts': {'spark': {'root': '~', 'paths': [], 'sessions': 'invalid'}}}]:
            contents = json.dumps(data)
            cache = self.config / 'remote-repositories.json'
            cache.write_text(contents)
            with patch.object(r, 'scan') as scan:
                with self.assertRaises(ValueError):
                    r.discover(self.config)
                scan.assert_not_called()
            self.assertEqual(cache.read_text(), contents)


    def test_remove_host_forgets_host_and_cache_but_only_that_host(self):
        r.add_host(self.config, 'spark', '~/p')
        r.add_host(self.config, 'other', '/srv')
        r.write_json(self.config / 'remote-repositories.json', {'version': 1, 'hosts': {
            'spark': {'root': '~/p', 'paths': ['/h/a']}, 'other': {'root': '/srv', 'paths': ['/srv/b']}}})
        r.remove_host(self.config, 'spark')
        self.assertEqual([entry['host'] for entry in r.hosts(self.config)], ['other'])
        self.assertEqual(list(r.snapshot(self.config)), ['other'])
        with self.assertRaisesRegex(ValueError, 'nicht eingerichtet'):
            r.remove_host(self.config, 'spark')

    def test_remove_host_never_replaces_a_corrupt_file(self):
        self.config.mkdir()
        (self.config / 'remote-hosts.json').write_text('{"version": 9}')
        with self.assertRaises(ValueError):
            r.remove_host(self.config, 'spark')
        self.assertEqual((self.config / 'remote-hosts.json').read_text(), '{"version": 9}')

    # --- geteilte Fenster: was andere eigene Macs gerade offen haben --------------------------------------------------------

    def window(self, remote_home, process, name='Demo', paths=None, **extra):
        """A shared-window file as the control terminal on the other Mac writes it, named after `process` (a real process)."""
        folder = remote_home / '.config' / 'vibecode-workspace' / 'remote' / 'share-sessions'
        folder.mkdir(parents=True, exist_ok=True)
        data = {'version': 1, 'name': name, 'paths': paths or ['/Users/example/example-api']}
        data.update(extra)
        (folder / f'{process.pid}.json').write_text(data if isinstance(data, str) else json.dumps(data))
        return process.pid

    def process(self, control=True):
        """A real process that looks like the control terminal in `ps` (or, with control=False, like something else)."""
        command = ['python3', '-c', 'import time; time.sleep(60)'] + (['remote.py', 'control'] if control else [])
        process = subprocess.Popen(command)
        self.addCleanup(lambda: (process.kill(), process.wait()))
        return process

    def test_scan_reads_only_windows_whose_control_terminal_is_still_running(self):
        home = self.base / 'server-home'
        repo = self.repo(home / 'projects' / 'example-api')
        live, other = self.process(), self.process()
        dead, not_ours = self.process(), self.process(control=False)
        dead.kill()
        dead.wait()
        self.window(home, live, name='Demo', paths=[repo, '/Users/example/example-web'])
        self.window(home, other, name='', paths=[repo])
        self.window(home, dead)                                    # crashed: its file stays behind
        self.window(home, not_ours)                                # a recycled pid that is something else
        folder = home / '.config' / 'vibecode-workspace' / 'remote' / 'share-sessions'
        (folder / 'notes.json').write_text(json.dumps({'version': 1, 'name': 'x', 'paths': ['/a']}))   # not a pid
        env, _capture = self.fake_ssh()
        with patch.dict(os.environ, {**env, 'HOME': str(home)}):
            paths, partial, sessions = r.scan('user@server', '~')
        self.assertEqual((paths, partial), ([repo], False))        # repositories are unaffected
        self.assertEqual(sorted(sessions, key=lambda s: s['name']), [
            {'name': '', 'paths': [repo]}, {'name': 'Demo', 'paths': [repo, '/Users/example/example-web']}])

    def test_scan_without_any_shared_window_returns_none_and_a_partial_scan_keeps_them(self):
        home = self.base / 'server-home'
        self.repo(home / 'app')
        env, _capture = self.fake_ssh()
        with patch.dict(os.environ, {**env, 'HOME': str(home)}):
            self.assertEqual(r.scan('server', '~')[2], [])
        marker = b'VIBECODE_SHARE_SESSIONS\0{"version": 1, "name": "Demo", "paths": ["/Users/example/example-api"]}\0'
        result = subprocess.CompletedProcess([], 3, stdout=b'banner' + marker + b'VIBECODE_REMOTE_REPOS\0/repos/app/.git\0', stderr=b'')
        with patch.object(r.subprocess, 'run', return_value=result):
            paths, partial, sessions = r.scan('server', '~')
        self.assertEqual((paths, partial, [s['name'] for s in sessions]), (['/repos/app'], True, ['Demo']))

    def test_a_shared_window_is_accepted_only_in_exactly_the_expected_shape(self):
        good = {'version': 1, 'name': 'Demo', 'paths': ['/Users/example/example-api']}
        parse = lambda *items: r.parse_sessions(b'VIBECODE_SHARE_SESSIONS\0' + b''.join(
            (item if isinstance(item, bytes) else json.dumps(item).encode()) + b'\0' for item in items))
        kept = {'name': 'Demo', 'paths': ['/Users/example/example-api']}          # the stored form has no version
        self.assertEqual(parse(good, {**good, 'name': '  Demo 2 '}), [kept, {**kept, 'name': 'Demo 2'}])
        self.assertEqual(parse({**good, 'paths': ['/a', '/a', '/b']}), [{**kept, 'paths': ['/a', '/b']}])
        for bad in [{**good, 'version': 2}, {**good, 'name': 7}, {**good, 'name': 'x' * 61}, {**good, 'name': 'a\nb'},
                    {**good, 'name': 'a\tb'}, {**good, 'paths': []}, {**good, 'paths': [f'/r/{n}' for n in range(21)]},
                    {**good, 'paths': ['relativ']}, {**good, 'paths': ['~/x']}, {**good, 'paths': ['/a/../b']},
                    {**good, 'paths': ['/a\nb']}, {**good, 'paths': 'x'}, [good], 'text',
                    b'{"version": 1, "name": "cut off', b'\xff\xfe', b'']:
            with self.subTest(bad=bad):
                self.assertEqual(parse(bad, good), [kept])         # the bad one is dropped, the good one next to it stays
        self.assertEqual(r.parse_sessions(b'no marker {"version": 1}'), [])
        self.assertEqual(len(parse(*[{**good, 'name': f'W{n}'} for n in range(80)])), r.MAX_SESSIONS)

    def test_discover_keeps_the_shared_windows_of_the_last_scan_and_forgets_them_when_the_host_is_unreachable(self):
        r.add_host(self.config, 'spark', '~')
        windows = [{'name': 'Demo', 'paths': ['/repos/app']}]
        with patch.object(r, 'scan', return_value=(['/repos/app'], False, windows)):
            r.discover(self.config)
        self.assertEqual(r.snapshot(self.config)['spark']['sessions'], windows)
        with patch.object(r, 'scan', return_value=(['/repos/app'], False, windows)):
            r.discover(self.config, cached=True)                  # a cached read never changes anything
        with patch.object(r, 'scan', side_effect=subprocess.TimeoutExpired('ssh', 15)):
            self.assertEqual(r.discover(self.config, output=io.StringIO()),
                [('app [SSH: spark]', 'vscode-remote://ssh-remote+spark/repos/app')])   # repositories stay …
        self.assertEqual(r.snapshot(self.config)['spark'], {'root': '~', 'paths': ['/repos/app'], 'sessions': []})   # … windows go
        with patch.object(r, 'scan', return_value=(['/repos/app'], False, [])):
            r.discover(self.config)
        self.assertEqual(r.snapshot(self.config)['spark']['sessions'], [])

    def test_a_cache_from_before_shared_windows_is_still_valid(self):
        r.add_host(self.config, 'spark', '~')
        r.write_json(self.config / 'remote-repositories.json', {'version': 1, 'hosts': {'spark': {'root': '~', 'paths': ['/repos/app']}}})
        self.assertEqual(r.shared(self.config), [])
        self.assertEqual(r.discover(self.config, cached=True), [('app [SSH: spark]', 'vscode-remote://ssh-remote+spark/repos/app')])

    def test_shared_lists_each_window_with_its_host_and_the_same_names_and_uris_as_discover(self):
        r.add_host(self.config, 'user@studio.example-tailnet.ts.net', '~')
        r.add_host(self.config, 'user@100.64.0.5', '/srv')
        r.write_json(self.config / 'remote-repositories.json', {'version': 1, 'hosts': {
            'user@studio.example-tailnet.ts.net': {'root': '~', 'paths': [], 'sessions': [
                {'name': 'Demo', 'paths': ["/Users/example/Repo 'ä' #1%", '/Users/example/example-web']},
                {'name': '', 'paths': ['/Users/example/example-docs', '/Users/example/example-api']},
                {'name': 'Demo', 'paths': ['/Users/example/example-api']}]},
            'user@100.64.0.5': {'root': '/srv', 'paths': [], 'sessions': [{'name': 'Demo', 'paths': ['/srv/app']}]},
            'gone': {'root': '~', 'paths': [], 'sessions': [{'name': 'Alt', 'paths': ['/x']}]}}})   # no longer configured
        studio = 'user@studio.example-tailnet.ts.net'
        self.assertEqual(r.shared(self.config), [
            ('Demo (studio)', "Repo 'ä' #1% [SSH: " + studio + ']', f"vscode-remote://ssh-remote+{studio}/Users/example/Repo%20'%C3%A4'%20%231%25"),
            ('Demo (studio)', f'example-web [SSH: {studio}]', f'vscode-remote://ssh-remote+{studio}/Users/example/example-web'),
            ('example-docs, example-api (studio)', f'example-docs [SSH: {studio}]', f'vscode-remote://ssh-remote+{studio}/Users/example/example-docs'),
            ('example-docs, example-api (studio)', f'example-api [SSH: {studio}]', f'vscode-remote://ssh-remote+{studio}/Users/example/example-api'),
            ('Demo (studio) 2', f'example-api [SSH: {studio}]', f'vscode-remote://ssh-remote+{studio}/Users/example/example-api'),
            ('Demo (100.64.0.5)', 'app [SSH: user@100.64.0.5]', 'vscode-remote://ssh-remote+user@100.64.0.5/srv/app')])
        # Dieselbe Adresse wie bei der Repository-Suche, damit der Launcher beide als ein Projekt kennt.
        self.assertEqual(r.project(studio, '/Users/example/example-api'), r.shared(self.config)[3][1:])

    def test_shared_names_hosts_in_full_when_their_short_names_clash_and_caps_long_labels(self):
        r.add_host(self.config, 'user@mac.example-a.net', '~')
        r.add_host(self.config, 'user@mac.example-b.net', '~')
        r.write_json(self.config / 'remote-repositories.json', {'version': 1, 'hosts': {
            'user@mac.example-a.net': {'root': '~', 'paths': [], 'sessions': [{'name': 'W', 'paths': ['/a']}]},
            'user@mac.example-b.net': {'root': '~', 'paths': [], 'sessions': [
                {'name': '', 'paths': [f'/r/{"x" * 10}{n}' for n in range(6)]}]}}})
        labels = sorted({row[0] for row in r.shared(self.config)})
        self.assertEqual(labels[0], 'W (mac.example-a.net)')
        self.assertTrue(labels[1].endswith('… (mac.example-b.net)'))
        self.assertLessEqual(len(labels[1]), 60 + len(' (mac.example-b.net)'))

    def test_sessions_command_prints_tab_separated_rows_without_connecting(self):
        r.add_host(self.config, 'spark', '~')
        r.write_json(self.config / 'remote-repositories.json', {'version': 1, 'hosts': {
            'spark': {'root': '~', 'paths': [], 'sessions': [{'name': 'Demo', 'paths': ['/repos/app']}]}}})
        script = Path(__file__).resolve().parents[1] / 'workspaces' / 'remote-hosts.py'
        no_ssh = self.base / 'bin' / 'ssh'
        no_ssh.parent.mkdir()
        no_ssh.write_text('#!/bin/sh\ntouch "$0.called"\nexit 1\n')
        no_ssh.chmod(0o755)
        env = {**os.environ, 'PATH': str(no_ssh.parent) + os.pathsep + os.environ['PATH']}
        done = subprocess.run(['python3', str(script), 'sessions', str(self.config)], capture_output=True, text=True, env=env)
        self.assertEqual((done.returncode, done.stdout), (0, 'Demo (spark)\tapp [SSH: spark]\tvscode-remote://ssh-remote+spark/repos/app\n'))
        self.assertFalse(Path(str(no_ssh) + '.called').exists())


if __name__ == '__main__':
    unittest.main()
