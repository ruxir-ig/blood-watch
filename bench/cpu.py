"""CPU time and memory of ./blood-watch and the system watch themselves, without their commands.

Usage: python3 bench/cpu.py [blood-watch binary...]
Shows the median of 3 rounds: microseconds of CPU time per update, kernel time included, and resident
KiB at the end. CPU time depends on the clock speed, so compare only numbers from the same run.
"""
import os
from pathlib import Path
import pty
from random import Random
import select
from statistics import median
import subprocess
import sys
import tempfile
import termios
import time

from traffic import worker

UPDATES = 15
RANDOM = Random(1)
WIDE = [''.join(RANDOM.choice('abcdefghij 0123456789') for _ in range(245)) for _ in range(80)]

# The size of the terminal, and the lines of run n.
WORKLOADS = {
    'log, 24x90': (24, 90, lambda n: [worker(i + n) for i in range(16)]),
    'log, 24x90 -d': (24, 90, lambda n: [worker(i + n) for i in range(16)]),
    'fixed, 24x90': (24, 90, lambda n: [worker(i) for i in range(16)]),
    'counters, 24x90': (24, 90, lambda n: [worker(i, n) for i in range(16)]),
    'log, 60x250': (60, 250, lambda n: WIDE[n:n + 60]),
    'counters, 60x250': (60, 250, lambda n: [f'{n:03} {line[:240]}' for line in WIDE[:60]]),
}


def measure(command, rows, cols, lines):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for n in range(UPDATES + 5):
            (tmp / str(n)).write_text(''.join(line + '\n' for line in lines(n)))
        runs = tmp / 'runs'
        runs.touch()
        script = f'read n < {tmp}/n; cat {tmp}/$n; echo $((n + 1)) > {tmp}/n; printf x >> {runs}'
        (tmp / 'n').write_text('0\n')
        master, slave = pty.openpty()
        termios.tcsetwinsize(slave, (rows, cols))
        p = subprocess.Popen([*command, '-t', '-n0.1', 'sh', '-c', script], stdin=slave, stdout=slave,
                             stderr=slave, env=dict(os.environ, TERM='xterm-256color', LC_ALL='C.UTF-8'),
                             start_new_session=True)
        proc = Path(f'/proc/{p.pid}')
        def used():
            return int((proc / 'schedstat').read_text().split()[0]) / 1000
        try:
            start = None
            end = time.monotonic() + 15
            while (done := runs.stat().st_size) <= UPDATES:
                assert time.monotonic() < end, command
                while select.select([master], [], [], .01)[0]:
                    os.read(master, 65536)
                if start is None and done:
                    start = (done, used())
            spent = (used() - start[1]) / (done - start[0])
            memory = int((proc / 'smaps_rollup').read_text().split('Rss:')[1].split()[0])
        finally:
            p.kill()
            p.wait()
            os.close(master)
            os.close(slave)
        return spent, memory


def main():
    here = Path(__file__).resolve().parent.parent
    tools = {'watch': ['watch', '-x']} | {b: [b] for b in sys.argv[1:] or [str(here / 'blood-watch')]}
    print(f'{"":20}' + ''.join(f'{Path(tool).name:>22}' for tool in tools))
    for name, work in WORKLOADS.items():
        flags = ['-d'] if name.endswith('-d') else []
        found = {tool: [] for tool in tools}
        for _ in range(3):
            for tool, command in tools.items():
                found[tool].append(measure([*command, *flags], *work))
        medians = [[median(values) for values in zip(*found[tool])] for tool in tools]
        print(f'{name:20}' + ''.join(f'{spent:>9.0f} us {memory:>6,.0f} KiB' for spent, memory in medians))


if __name__ == '__main__':
    main()
