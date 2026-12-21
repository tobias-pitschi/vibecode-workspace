#!/usr/bin/env python3
"""Codex in a VibeCode terminal that continues on its own after a usage limit.

Called by the launcher instead of `codex` (local Codex terminals only), with Codex's own arguments:
    codex-auto-resume.py --dangerously-bypass-approvals-and-sandbox [-- PROMPT]

Switch off (no file `codex-auto-resume` in the VibeCode config folder): exec codex, exactly as before.
Switch on: Codex runs as a child. The wrapper finds this terminal's session file ($CODEX_HOME/sessions/…/rollout-*.jsonl, matched
by folder and start time, never `--last`), reads what Codex appends, and when Codex records a usage limit it waits for the reset
time Codex wrote down (`resets_at`). Then it ends the stuck Codex and starts `codex resume <id> "<PROMPT>"` in the same terminal.
Any new turn after the limit (e.g. you typed on) cancels the wait. At most three continuations in a row.
The 5-hour limit and the weekly limit are told apart by the window Codex records (`window_minutes`): after the weekly limit Codex only
continues when the switch says so (file content `weekly`), and then waits until that reset, days if need be.
"""
import datetime
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

PROMPT = 'Setze die bisherige Aufgabe fort.'
MAX_WAIT = 24 * 3600          # 5-hour limit: never wait longer than this
MAX_WEEKLY_WAIT = 8 * 86400   # weekly limit (only with `weekly`)
WEEK_MINUTES = 24 * 60        # a window of a day or more counts as the weekly limit
MAX_RESUMES = 3               # continuations in a row without a prompt of your own
FALLBACK_WAIT = 30 * 60       # limit seen, but no reset time recorded
RESCAN_EVERY = 30             # look for a newer session of this folder (e.g. /new inside Codex)


def env_seconds(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


POLL = env_seconds('VIBECODE_CODEX_POLL', 5)
SLACK = env_seconds('VIBECODE_CODEX_RESUME_SLACK', 60)   # resume a minute after the recorded reset


def flag_file():
    return Path(os.environ.get('VIBECODE_CONFIG_DIR') or Path.home() / '.config/vibecode-workspace') / 'codex-auto-resume'


def mode():
    """None = off, 'hourly' = only after the 5-hour limit, 'weekly' = after both."""
    try:
        return 'weekly' if flag_file().read_text(encoding='utf-8').strip() == 'weekly' else 'hourly'
    except OSError:
        return None


def enabled(kind='hourly'):
    current = mode()
    return current == 'weekly' or (current == 'hourly' and kind != 'weekly')


def codex_home():
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser()


def timestamp(record):
    try:
        return datetime.datetime.fromisoformat(str(record['timestamp']).replace('Z', '+00:00')).timestamp()
    except (KeyError, ValueError):
        return None


def session_meta(path):
    """(id, cwd) from the first line of a rollout file, or (None, None)."""
    try:
        with path.open(encoding='utf-8') as f:
            record = json.loads(f.readline())
        payload = record.get('payload') or {}
        if record.get('type') == 'session_meta' and isinstance(payload.get('id'), str):
            return payload['id'], os.path.realpath(payload.get('cwd') or '')
    except (OSError, ValueError, AttributeError):
        pass
    return None, None


def windows(rate_limits):
    return [w for w in (rate_limits.get('primary'), rate_limits.get('secondary'))
            if isinstance(w, dict) and isinstance(w.get('resets_at'), (int, float))]


def limit_hit(rate_limits):
    return bool(rate_limits.get('rate_limit_reached_type')) or any((w.get('used_percent') or 0) >= 100 for w in windows(rate_limits))


def limit_kind(window):
    return 'weekly' if (window.get('window_minutes') or 0) >= WEEK_MINUTES else 'hourly'


def reset_time(rate_limits, now):
    """(when Codex may be used again, 'hourly' | 'weekly'): the latest reset of a full window, else the next reset, else a fallback."""
    found = windows(rate_limits or {})
    full = [w for w in found if (w.get('used_percent') or 0) >= 100]
    if full:
        window = max(full, key=lambda w: w['resets_at'])
    else:
        upcoming = [w for w in found if w['resets_at'] > now]
        if not upcoming:
            return now + FALLBACK_WAIT, 'hourly'
        window = min(upcoming, key=lambda w: w['resets_at'])
    return window['resets_at'], limit_kind(window)


class Session:
    """The Codex session of this terminal and what its rollout file says about a usage limit."""

    def __init__(self, home, cwd, since):
        self.home, self.cwd, self.since = home, cwd, since
        self.path = self.id = None
        self.offset = 0
        self.rate_limits = {}
        self.reset_at = None          # set while a continuation is pending
        self.kind = 'hourly'          # which limit it waits for
        self.resumes = 0
        self.resumed_at = 0
        self.last_scan = 0

    def candidates(self, now):
        days = {datetime.date.fromtimestamp(t) for t in (self.since, now, now - 86400)}
        for day in days:
            yield from (self.home / 'sessions' / f'{day:%Y/%m/%d}').glob('rollout-*.jsonl')
        if self.path:
            yield self.path

    def rescan(self, now):
        self.last_scan = now
        best = None
        for path in set(self.candidates(now)):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime < self.since or (best and mtime <= best[0]):
                continue
            session_id, cwd = session_meta(path)
            if session_id and cwd == self.cwd:
                best = (mtime, path, session_id)
        if best and best[1] != self.path:
            self.path, self.id, self.offset, self.reset_at = best[1], best[2], 0, None

    def poll(self, now):
        if self.path is None or now - self.last_scan >= RESCAN_EVERY:
            self.rescan(now)
        if self.path is None:
            return
        try:
            with self.path.open('rb') as f:
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return
        complete = data[:data.rfind(b'\n') + 1]
        self.offset += len(complete)
        for line in complete.splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                self.handle(record, now)

    def handle(self, record, now):
        when = timestamp(record)
        if when is not None and when < self.since:
            return                                    # older history of a resumed session
        payload = record.get('payload') if isinstance(record.get('payload'), dict) else {}
        kind = payload.get('type')
        if kind == 'token_count' and isinstance(payload.get('rate_limits'), dict):
            self.rate_limits = payload['rate_limits']
            if limit_hit(self.rate_limits):
                self.hit(now)
        elif kind in ('error', 'stream_error') and 'usage_limit' in json.dumps(payload).lower().replace(' ', '_'):
            self.hit(now)
        elif kind == 'task_started':
            self.reset_at = None                      # Codex works again: nothing to continue
            # Our own continuation starts a turn within seconds; a turn later on means you were back, so the count starts over.
            if (when or now) - self.resumed_at > 300:
                self.resumes = 0

    def hit(self, now):
        reset, self.kind = reset_time(self.rate_limits, now)
        longest = MAX_WEEKLY_WAIT if self.kind == 'weekly' else MAX_WAIT
        self.reset_at = reset if reset - now <= longest and self.resumes < MAX_RESUMES and enabled(self.kind) else None

    def due(self, now):
        return self.reset_at is not None and self.id is not None and now >= self.reset_at + SLACK


def stop(child):
    child.terminate()
    try:
        child.wait(10)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    if sys.stdin.isatty():
        subprocess.run(['stty', 'sane'], check=False)


def supervise(args):
    flags = args[:args.index('--')] if '--' in args else list(args)
    session = Session(codex_home(), os.path.realpath(os.getcwd()), time.time())
    argv = ['codex', *args]
    child = None

    def end(signum, _frame):
        if child and child.poll() is None:
            child.terminate()
        sys.exit(128 + signum)

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGHUP, end)
    while True:
        child = subprocess.Popen(argv)
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C belongs to Codex, not to the wrapper
        while child.poll() is None:
            time.sleep(POLL)
            now = time.time()
            session.poll(now)
            if session.due(now) and enabled(session.kind):
                break
        else:
            return child.returncode
        stop(child)
        session.resumes += 1
        session.reset_at, session.resumed_at = None, time.time()
        limit = 'Wochenlimit' if session.kind == 'weekly' else '5-Stunden-Limit'
        print(f'\nVibeCode: Codex-{limit} zurückgesetzt, setze die Sitzung {session.id} fort …', flush=True)
        argv = ['codex', 'resume', *flags, session.id, PROMPT]


def main(args):
    if mode() is None:
        os.execvp('codex', ['codex', *args])
    return supervise(args)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
