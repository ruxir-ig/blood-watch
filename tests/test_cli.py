"""Black-box tests for ./blood-watch, or for the binary in BLOOD_WATCH_BIN. Needs Python 3.11."""
import fcntl
import os
from pathlib import Path
import pty
from random import Random
import re
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unicodedata
import unittest
import uuid

HERE = Path(__file__).resolve().parent
BIN = os.environ.get("BLOOD_WATCH_BIN", str(HERE.parent / "blood-watch"))
PYTHON = sys.executable
ENTER, LEAVE = b"\033[?1049h", b"\033[?1049l"
HIDE, SHOW = b"\033[?25l", b"\033[?25h"
PIPE = subprocess.PIPE


def setUpModule():
    # A background job starts with SIGINT ignored, and blood-watch keeps ignored signals ignored.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    for n in (signal.SIGQUIT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(n, signal.SIG_DFL)


def controlling_terminal():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def screen(data, height=24, cols=80):
    """Replay cursor and line moves, line erasure and SGR in the alternate screen."""
    rows = {}
    row = col = 1
    reverse = False
    for part in re.split(r'(\033\[[0-?]*[ -/]*[@-~]|\033M)', data.decode(errors='replace')):
        if part == '\033M':
            row -= 1
            continue
        if part.startswith('\033['):
            if part.startswith('\033[?'):
                continue
            args = [int(n or 0) for n in part[2:-1].split(';')]
            op = part[-1]
            if op in 'Hf':
                row, col = args[0] or 1, (args + [1])[1] or 1
            elif op in 'ML':
                # Rows from the cursor on move up into deleted lines, or down after inserted ones.
                by = (args[0] or 1) * (1 if op == 'M' else -1)
                rows = {r if r < row else r - by: line for r, line in rows.items()
                        if r < row or row <= r - by <= height}
                if col != 1:
                    col = None  # Terminals differ about the column, so drawing here must fail.
            elif op in '@P':
                # The rest of the row moves right around blanks, or left over deleted characters.
                line = rows.setdefault(row, [])
                by = args[0] or 1
                if op == 'P':
                    del line[col - 1:col - 1 + by]
                else:
                    line[col - 1:] = [(' ', reverse)] * by + line[col - 1:]
                    del line[cols:]
            elif op == 'G':
                col = args[0] or 1
            elif op == 'A':
                row -= args[0] or 1
            elif op == 'B':
                row += args[0] or 1
            elif op == 'C':
                col = min(cols, col + (args[0] or 1))
            elif op == 'D':
                col = max(1, col - (args[0] or 1))
            elif op == 'J' and args[0] == 2:
                rows.clear()
            elif op == 'K':
                del rows.setdefault(row, [])[0 if args[0] == 2 else col - 1:]
            elif op == 'm':
                for n in args:
                    if n in (0, 7, 27):
                        reverse = n == 7
            continue
        for ch in part:
            if ch == '\r':
                col = 1
            elif ch == '\b':
                col = max(1, col - 1)
            elif ch == '\n' and row == height:
                rows = {r - 1: line for r, line in rows.items() if r > 1}
            elif ch == '\n':
                row += 1
            elif unicodedata.combining(ch):
                line = rows[row]
                last = max(i for i in range(min(col, len(line))) if line[i][0])
                line[last] = (line[last][0] + ch, line[last][1])
            elif ch.isprintable():
                width = 2 if unicodedata.east_asian_width(ch) in 'WF' else 1
                line = rows.setdefault(row, [])
                while len(line) < col - 1 + width:
                    line.append((' ', False))
                # The second column of a wide character is empty.
                line[col - 1:col - 1 + width] = [(ch, reverse)] + [('', reverse)] * (width - 1)
                col = min(cols, col + width)
    return {r: (''.join(c for c, _ in line).rstrip(), [v for _, v in line])
            for r, line in rows.items()}


class CLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / 'runs'
        self.tag = uuid.uuid4().hex
        self.addCleanup(self.kill_leftovers)

    def kill_leftovers(self):
        # A command can be in a separate session, even after its parent dies.
        marker = b'WATCH_TEST=' + self.tag.encode()
        for env in Path('/proc').glob('[0-9]*/environ'):
            try:
                if marker in env.read_bytes().split(b'\0'):
                    os.kill(int(env.parent.name), signal.SIGKILL)
            except OSError:
                pass

    def start(self, *args, tty=False, size=(8, 80)):
        if tty:
            self.master, slave = pty.openpty()
            for fd in (self.master, slave):
                self.addCleanup(os.close, fd)
            self.slave = slave
            termios.tcsetwinsize(slave, size)
            self.attrs = termios.tcgetattr(slave)
            self.data = b''
        p = subprocess.Popen([BIN, *args], stdin=slave if tty else PIPE,
                             stdout=slave if tty else PIPE, stderr=slave if tty else PIPE,
                             env=dict(os.environ, WATCH_TEST=self.tag, RUN_LOG=str(self.log)),
                             start_new_session=not tty,
                             preexec_fn=controlling_terminal if tty else None)

        def cleanup():
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait(timeout=1)
            for stream in (p.stdin, p.stdout, p.stderr):
                if stream:
                    stream.close()
        self.addCleanup(cleanup)
        self.p = p
        return p

    def run_cli(self, *args, status=0, input=None):
        p = self.start(*args)
        out, err = p.communicate(input, timeout=4)
        self.assertEqual(p.returncode, status, err[:300])
        return out, err

    def until(self, condition, timeout=2):
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() >= end:
                self.fail(f"deadline expired, terminal tail {getattr(self, 'data', b'')[-300:]!r}")
            if hasattr(self, 'master'):
                self.read_tty(.02)
            else:
                time.sleep(.02)

    def read_tty(self, delay):
        if select.select([self.master], [], [], delay)[0]:
            self.data += os.read(self.master, 65536)
            self.assertLess(len(self.data), 2**20)
            return True
        return False

    def finish(self, status=0, replay=None):
        self.until(lambda: self.p.poll() is not None)
        self.until(lambda: not self.read_tty(0))
        self.assertEqual(self.p.returncode, status, self.data[-300:])
        self.assertEqual(termios.tcgetattr(self.slave), self.attrs)
        before, sep, after = self.data.partition(LEAVE)
        self.assertTrue(sep and ENTER in before and HIDE in before)
        self.assertGreater(self.data.rfind(SHOW), self.data.rfind(HIDE))
        self.assertNotIn(ENTER, after)
        if replay:
            self.assertIn(replay, after)
        return screen(before, *termios.tcgetwinsize(self.slave)), before, after

    def lines(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_help_and_usage(self):
        for flag in ('-h', '--help'):
            out, err = self.run_cli(flag)
            self.assertIn(b'usage', out.lower())
            self.assertFalse(err)
        for args in [(), ('--',), ('-z', 'true'), ('--bogus', 'true'), ('-n',),
                     ('--count',), ('--count=0', 'true'), ('--count', '-1', 'true'),
                     ('--count=1.5', 'true'), ('--interval=0.09', 'true'),
                     ('-nNaN', 'true'), ('-n', '1x', 'true'), ('--interval=', 'true')]:
            with self.subTest(args=args):
                out, err = self.run_cli(*args, status=2)
                self.assertFalse(out)
                self.assertTrue(err.strip())

    def test_argv_and_path(self):
        for prefix in [(), ('--',)]:
            out, _ = self.run_cli('--count', '1', *prefix, 'printf', '<%s>\n',
                                  '$HOME;', '*', '', 'a b', '-l', '--count', '--')
            self.assertEqual(out, b'<$HOME;>\n<*>\n<>\n<a b>\n<-l>\n<--count>\n<-->\n')

    def test_exec_errors(self):
        missing = 'missing-' + self.tag
        _, err = self.run_cli('--count=1', missing, status=127)
        self.assertIn(missing.encode(), err)
        self.log.write_text('echo oops')
        self.run_cli('--count=1', str(self.log), status=126)

    def test_bytes_and_streams(self):
        code = """import os
assert os.path.samefile('/proc/self/fd/0', '/dev/null')
assert not os.read(0, 1)
os.write(1,b'A')
os.write(2,bytes([0,255,27]))
os.write(1,b'B')"""
        self.assertEqual(self.run_cli('-dt', '-n0.1', '--count=2', PYTHON, '-c', code,
                                      input=b'ignored'), (b'A\0\xff\033B\n' * 2, b''))
        self.assertEqual(self.run_cli('--count=1', 'true'), (b'', b''))

    def test_large_output(self):
        out, err = self.run_cli('--count=1', PYTHON, '-c',
                                'import os; os.write(1,bytes(range(256))*12288)')
        self.assertFalse(err)
        self.assertEqual(len(out), 3145729)
        self.assertTrue(out == bytes(range(256)) * 12288 + b'\n')

    def test_status_and_precedence(self):
        code = 'if test -e "$RUN_LOG"; then echo two; exit 9; fi; touch "$RUN_LOG"; echo one'
        for flags, status, expected in [(('-eg',), 9, b'one\ntwo\n'),
                                        (('-dg',), 0, b'one\ntwo\n'),
                                        ((), 9, b'one\ntwo\n')]:
            self.log = self.log.with_name('runs-' + str(flags))
            out, _ = self.run_cli(*flags, '--count=2', '-n0.1',
                                  'sh', '-c', code, status=status)
            self.assertEqual(out, expected)
        for flags, status, n in [(('--errexit',), 7, 1), ((), 7, 2), (('--chgexit',), 124, 2)]:
            out, _ = self.run_cli(*flags, '--count=2', '--interval', '0.1',
                                  'sh', '-c', 'echo same; exit 7', status=status)
            self.assertEqual(out, b'same\n' * n)
        self.run_cli('--count=1', 'sh', '-c', 'kill -TERM $$', status=143)

    def test_recovery_after_failure(self):
        code = 'if test -e "$RUN_LOG"; then echo ok; else touch "$RUN_LOG"; exit 6; fi'
        out, _ = self.run_cli('-n0.1', '--count=2', 'sh', '-c', code)
        self.assertEqual(out, b'ok\n')

    def test_interval_after_completion(self):
        code = """import os,time
with open(os.environ['RUN_LOG'],'a',buffering=1) as f:
    print('start',time.monotonic(),file=f)
    time.sleep(.3)
    print('end',time.monotonic(),file=f)"""
        self.run_cli('-dn0.2', '--count=2', PYTHON, '-c', code)
        events = [line.split() for line in self.lines()]
        self.assertEqual([e for e, _ in events], ['start', 'end'] * 2)
        self.assertGreaterEqual(float(events[2][1]) - float(events[1][1]), .18)
        self.run_cli('--interval=60', '--count=1', 'true')

    def test_flush_and_closed_pipe(self):
        p = self.start('-n0.1', 'echo', 'ready')
        self.assertTrue(select.select([p.stdout], [], [], 2)[0])
        self.assertEqual(os.read(p.stdout.fileno(), 6), b'ready\n')
        p.stdout.close()
        _, err = p.communicate(timeout=2)
        self.assertFalse(err)

    def test_header_and_errexit(self):
        self.start('-e', 'sh', '-c', 'echo visible; exit 8', tty=True)
        rows, raw, _ = self.finish(8, b'visible')
        self.assertRegex(rows[1][0], r'Every 2(?:\.0+)?s: sh -c .*visible')
        self.assertIn('exit 8', rows[1][0])
        self.assertFalse(rows.get(2, ('',))[0])
        self.assertEqual(rows[3][0], 'visible')

    def test_clipping_tabs_and_controls(self):
        payload = 'a\tb\n123456789界BAD\n\033[31mred\033[0m\x07!\nHIDDEN'
        self.start('--no-title', '--count=1', 'printf', '%s', payload, tty=True, size=(3, 10))
        rows, raw, _ = self.finish(replay=b'red')
        self.assertEqual([rows[i][0] for i in range(1, 4)], ['a       b', '123456789', 'red!'])
        for token in (b'BAD', b'HIDDEN', b'\033[31m', b'\x07'):
            self.assertNotIn(token, raw)

    def test_stable_rows(self):
        self.start('-t', '-n0.1', '--count=3', 'sh', '-c',
                   'echo run >> "$RUN_LOG"; echo unchanged', tty=True)
        _, raw, _ = self.finish(replay=b'unchanged')
        self.assertEqual(len(self.lines()), 3)
        self.assertEqual(raw.count(b'unchanged'), 1)

    def test_partial_row_updates(self):
        code = """if test -e "$RUN_LOG"; then n=10; else touch "$RUN_LOG"; n=09; fi
for tag in build queue tests; do echo "$tag $n passed"; done"""
        self.start('-t', '-n0.1', '--count=2', 'sh', '-c', code, tty=True)
        rows, raw, _ = self.finish()
        self.assertEqual([rows[i][0] for i in range(1, 4)],
                         ['build 10 passed', 'queue 10 passed', 'tests 10 passed'])
        self.assertEqual(raw.count(b'passed'), 3)
        update = raw.rsplit(b'passed', 1)[1].split(b'\033[?7h', 1)[0]
        self.assertEqual(update.count(b'10'), 3)
        self.assertLess(len(update), 24)

    def play(self, frames, *args, size=(8, 30)):
        """Shows each frame once and returns the final screen and the bytes that led to it."""
        self.log.with_name('frames').mkdir(exist_ok=True)
        for i, frame in enumerate(frames, 1):
            (self.log.with_name('frames') / str(i)).write_text(frame)
        code = 'echo x >> "$RUN_LOG"; cat "$(dirname "$RUN_LOG")/frames/$(wc -l < "$RUN_LOG")"'
        self.start('-t', '-n0.1', f'--count={len(frames)}', *args, 'sh', '-c', code, tty=True, size=size)
        rows, raw, _ = self.finish()
        return rows, raw

    # Counters, a longer and a shorter row, wide, joined and uncertain characters, and moved rows.
    FRAMES = [
        'a 08 of 20\nb 08\n界 1 x\né 1\n🚀 1 up\ne\u0301 1\ntail\n',
        'a 09 of 21\nb 09\n界 2 x\né 2\n🚀 2 up\ne\u0301 2\ntail\n',
        'a 10 of 21\nb 10 longer\nab 2 x\né 10\n🚀 3\ne 3\n\n',
        'a 10\nb 11\n世 3 y\nb\n🚀🚀 3\ne\u0301\ntail\nlast\n',
        'new\na 10\nb 12\n世界 3\n\nb 🚀 3\n1234567890123456789012345678901\nlast\n',
        'new\na 11\nb 12\n界世 3\n\nc 🚀 3\n1234567890123456789012345678921\nlost\n',
    ]

    def test_updates_end_like_a_fresh_screen(self):
        rows, _ = self.play(self.FRAMES)
        want = [line[:30] for line in self.FRAMES[-1].splitlines()]
        self.assertEqual([rows.get(i, ('',))[0] for i in range(1, 9)], want)
        self.assertFalse(any(any(marks) for _, marks in rows.values()))

    def test_highlights_follow_updates(self):
        rows, _ = self.play(self.FRAMES, '-d')
        want = [line[:30] for line in self.FRAMES[-1].splitlines()]
        self.assertEqual([rows.get(i, ('',))[0] for i in range(1, 9)], want)
        marked = {row: [i for i, on in enumerate(marks) if on] for row, (_, marks) in rows.items()}
        self.assertEqual({row: at for row, at in marked.items() if at},
                         {2: [3], 4: [0, 1, 2, 3], 6: [0], 7: [29], 8: [1]})

    def test_highlighted_update_is_short(self):
        rows, raw = self.play([f'worker {n} is running\n' * 4 for n in (1, 2, 3)], '-d')
        self.assertEqual([rows[i][0] for i in range(1, 5)], ['worker 3 is running'] * 4)
        self.assertEqual([i for i, on in enumerate(rows[4][1]) if on], [7])
        self.assertEqual(raw.count(b'running'), 4)

    def test_log_lines_are_sent_once(self):
        log = [f'{i:02} ' + 'entry' * (i % 4 + 1) for i in range(40)]
        frames = ['\n'.join(log[i:i + 7]) + '\n' for i in range(12)]
        for args, height in ((), 7), ((), 9), (('-d',), 9):
            with self.subTest(args=args, height=height):
                self.log.unlink(missing_ok=True)
                rows, raw = self.play(frames, *args, size=(height, 30))
                self.assertEqual([rows[i][0] for i in range(1, 8)], log[11:18])
                self.assertEqual(raw.count(b'17 '), 0 if args else 1)
                self.assertLess(len(raw), 1200 if args else 500)

    def test_similar_lines_scroll_both_ways(self):
        def rows(first):
            return [f'worker-{i:02}  pid {1120 + i}  queue 000  cpu {i + 1:02}%  memory {512 + i:04} MiB  status ready'
                    for i in range(first, first + 16)]
        up = [rows(n) for n in range(13)]
        for name, frames in ('up', up), ('down', up[::-1]):
            for args, limit in ((), 2600), (('-d',), 3600):
                with self.subTest(name, args=args):
                    self.log.unlink(missing_ok=True)
                    shown, raw = self.play(['\n'.join(f) + '\n' for f in frames], *args, size=(24, 90))
                    self.assertEqual([shown[i][0] for i in range(1, 17)], frames[-1])
                    self.assertLess(len(raw), limit)

    def test_moved_lines_end_like_a_fresh_screen(self):
        random = Random(4)
        def line():
            return ''.join(random.choice('ab 01é界') for _ in range(random.randrange(24)))
        rows = [line() for _ in range(8)]
        frames = []
        for _ in range(16):
            start, end = sorted(random.sample(range(9), 2))
            by = random.randrange(1, 3)
            part = rows[start:end]
            part = part[by:] + [line()] * by if random.random() < .5 else [line()] * by + part[:-by]
            rows = (rows[:start] + part + rows[end:])[:8]
            frames.append('\n'.join(rows) + '\n')
        for args in (), ('-d',):
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                shown, _ = self.play(frames, *args, size=(8, 24))
                self.assertEqual([shown.get(i, ('',))[0] for i in range(1, 9)],
                                 [(row + [''])[0].rstrip() for row in [r.splitlines() for r in rows]])

    def test_rest_of_a_row_moves_sideways(self):
        def rows(jobs, percent):
            return [f'● {jobs} jobs are running on every worker', f'{percent}% of the backup is done, please wait']
        frames = [rows(9, 98), rows(10, 99), rows(11, 100), rows(9, 7)]
        for args in (), ('-d',):
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                shown, raw = self.play(['\n'.join(f) + '\n' for f in frames], *args, size=(4, 34))
                self.assertEqual([shown[1][0], shown[2][0]], [row[:34].rstrip() for row in frames[-1]])
                if not args:
                    self.assertEqual(raw.count(b'running'), 1)
                    self.assertEqual(raw.count(b'backup'), 1)

    def test_log_with_header(self):
        self.start('-n0.1', '--count=6', 'sh', '-c',
                   'echo x >> "$RUN_LOG"; n=$(wc -l < "$RUN_LOG"); seq -f "a long log line %g" $n $((n+9))',
                   tty=True, size=(8, 40))
        rows, raw, _ = self.finish()
        self.assertRegex(rows[1][0], r'^Every 0\.1s: sh -c .*\d\d:\d\d:\d\d$')
        self.assertEqual([rows.get(i, ('',))[0] for i in range(2, 9)],
                         [''] + [f'a long log line {i}' for i in range(6, 12)])
        self.assertLessEqual(raw.count(b'a long log line'), 6 + 5)

    def test_update_after_resize(self):
        code = 'echo x >> "$RUN_LOG"; printf "abcdefgh %03d tail\\n" $(wc -l < "$RUN_LOG")'
        self.start('-t', '-n0.1', '--count=9', 'sh', '-c', code, tty=True, size=(3, 40))
        self.until(lambda: len(self.lines()) >= 3)
        termios.tcsetwinsize(self.slave, (3, 12))
        self.p.send_signal(signal.SIGWINCH)
        rows, _, _ = self.finish()
        self.assertEqual(rows[1][0], 'abcdefgh 009')

    def test_mixed_row_updates(self):
        # A clipped row, two different positions, a shortened line and a blank.
        code = r"""if test -e "$RUN_LOG"; then
  printf 'abcde9\nabcde9\nXbcYe6\nold\n\nlast\n'
else
  touch "$RUN_LOG"
  printf 'abcde8\nabcde8\nabcde6\nolder\nclear\nlast\n'
fi"""
        self.start('-t', '-n0.1', '--count=2', 'sh', '-c', code, tty=True, size=(6, 6))
        rows, raw, _ = self.finish()
        self.assertEqual([rows[i][0] for i in range(1, 7)],
                         ['abcde9', 'abcde9', 'XbcYe6', 'old', '', 'last'])
        self.assertEqual(raw.count(b'last'), 1)

    def test_combining_character_at_edge(self):
        self.start('-t', '--count=1', 'printf', '%s', 'abcde\u0301tail', tty=True, size=(2, 5))
        _, raw, _ = self.finish()
        self.assertIn('abcde\u0301'.encode(), raw)
        self.assertNotIn(b'tail', raw)

    def test_wide_character_fits(self):
        self.start('-t', '--count=1', 'echo', '12345678界X', tty=True, size=(3, 10))
        rows, _, _ = self.finish()
        self.assertEqual(rows[1][0], '12345678界')
        self.assertFalse(rows.get(2, ('',))[0])

    def test_redraw_and_highlight(self):
        code = 'echo stable; if test -e "$RUN_LOG"; then echo aXc; else touch "$RUN_LOG"; echo abc; fi'
        self.start('-t', '--differences', '-n', '0.1', '--count=3', 'sh', '-c', code, tty=True)
        rows, raw, _ = self.finish(replay=b'aXc')
        self.assertEqual(raw.count(b'stable'), 1)
        self.assertEqual(rows[2][0], 'aXc')
        highlighted = screen(raw[:raw.index(b'X') + 1])
        self.assertEqual(highlighted[2][1][:3], [False, True, False])
        self.assertEqual(rows[2][1][:3], [False] * 3)

    def test_change_below_screen(self):
        code = 'echo top; echo x >> "$RUN_LOG"; cat "$RUN_LOG"'
        self.start('-tg', '-n0.1', '--count=5', 'sh', '-c', code, tty=True, size=(1, 30))
        self.finish(replay=b'top')
        self.assertEqual(len(self.lines()), 2)

    def test_resize(self):
        for slow in (False, True):
            with self.subTest(slow=slow):
                self.log = self.log.with_suffix('.slow' if slow else '.idle')
                code = 'echo run >> "$RUN_LOG"; if test $(wc -l < "$RUN_LOG") -gt 1; then sleep 60; fi; echo first; echo revealed'
                self.start('-t', '-n0.1' if slow else '-n60', 'sh', '-c', code,
                           tty=True, size=(1, 20))
                count = 2 if slow else 1
                self.until(lambda: b'first' in self.data and len(self.lines()) >= count)
                self.assertNotIn(b'revealed', self.data)
                offset = len(self.data)
                termios.tcsetwinsize(self.slave, (4, 30))
                self.until(lambda: b'revealed' in self.data[offset:])
                self.assertIn(b'first', self.data[offset:])
                self.assertEqual(len(self.lines()), count)
                self.p.send_signal(signal.SIGHUP)
                self.finish(129)

    def test_interrupt_tree(self):
        for ctrl_c in (True, False):
            with self.subTest(ctrl_c=ctrl_c):
                self.log = self.log.with_suffix('.int' if ctrl_c else '.term')
                code = 'sleep 60 & echo $$ $! > "$RUN_LOG"; wait'
                self.start('sh', '-c', code, tty=True)
                self.until(lambda: self.lines() and HIDE in self.data)
                pids = self.lines()[0].split()
                if ctrl_c:
                    os.write(self.master, b'\x03')
                else:
                    self.p.terminate()
                self.finish(130 if ctrl_c else 143)
                self.until(lambda: all(not Path('/proc', pid).exists() for pid in pids))

    def test_term_during_interval(self):
        p = self.start('-n60', 'echo', 'ready')
        self.assertTrue(select.select([p.stdout], [], [], 2)[0])
        self.assertEqual(os.read(p.stdout.fileno(), 6), b'ready\n')
        p.terminate()
        self.assertEqual(p.wait(timeout=2), 143)

    def test_ctrl_c_no_replay(self):
        self.start('-tn60', 'echo', 'marker', tty=True)
        self.until(lambda: b'marker' in self.data)
        os.write(self.master, b'\x03')
        _, _, after = self.finish(130)
        self.assertNotIn(b'marker', after)

    def test_background_pipe_holder(self):
        code = 'sleep 60 & echo $! > "$RUN_LOG"; echo done'
        out, _ = self.run_cli('--count=1', 'sh', '-c', code)
        self.assertEqual(out, b'done\n')
        pid = self.lines()[0]
        self.until(lambda: not Path('/proc', pid).exists())

    def test_arguments_are_bytes(self):
        out, _ = self.run_cli('--count=1', 'printf', '%s', b'\xff\xfe')
        self.assertEqual(out, b'\xff\xfe\n')

    def test_command_ignoring_term_is_killed(self):
        p = self.start('sh', '-c', 'trap "" TERM; echo $$ > "$RUN_LOG"; while :; do sleep 1; done')
        self.until(self.lines)
        p.terminate()
        self.assertEqual(p.wait(timeout=3), 143)
        self.assertFalse(Path('/proc', self.lines()[0]).exists())

    def test_detached_daemon_does_not_hold_the_run(self):
        code = 'setsid sh -c \'echo $$ > "$RUN_LOG"; exec sleep 60\' & while ! test -s "$RUN_LOG"; do :; done; echo done'
        out, _ = self.run_cli('--count=1', 'sh', '-c', code)
        self.assertEqual(out, b'done\n')
        self.assertTrue(Path('/proc', self.lines()[0]).exists())

    def test_term_while_nobody_reads(self):
        p = self.start('--count=1', 'head', '-c', '3000000', '/dev/zero')
        self.assertTrue(select.select([p.stdout], [], [], 2)[0])
        time.sleep(.2)
        p.terminate()
        self.assertEqual(p.wait(timeout=2), 143)

    def test_nohup(self):
        p = subprocess.Popen(['nohup', BIN, '-n0.1', 'sh', '-c', 'echo x >> "$RUN_LOG"'],
                             stdout=PIPE, stderr=subprocess.DEVNULL,
                             env=dict(os.environ, WATCH_TEST=self.tag, RUN_LOG=str(self.log)))
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait, 2)
        self.addCleanup(p.kill)
        self.until(self.lines)
        p.send_signal(signal.SIGHUP)
        seen = len(self.lines())
        self.until(lambda: len(self.lines()) > seen + 1)

    def test_suspend_and_resume(self):
        self.start('-t', '-n60', 'echo', 'marker', tty=True)
        self.until(lambda: b'marker' in self.data)
        os.write(self.master, b'\x1a')
        stat = Path('/proc', str(self.p.pid), 'stat')
        self.until(lambda: stat.read_text().rsplit(')', 1)[1].split()[0] == 'T')
        self.until(lambda: LEAVE in self.data)
        self.assertEqual(termios.tcgetattr(self.slave), self.attrs)
        offset = len(self.data)
        self.p.send_signal(signal.SIGCONT)
        self.until(lambda: b'marker' in self.data[offset:])
        self.assertIn(ENTER, self.data[offset:])
        self.p.terminate()
        self.until(lambda: self.p.poll() is not None)
        self.assertEqual(self.p.returncode, 143)
        self.assertEqual(termios.tcgetattr(self.slave), self.attrs)
