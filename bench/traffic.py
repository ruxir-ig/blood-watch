"""Terminal bytes sent by ./blood-watch and the system watch for the same changing output.

Usage: python3 bench/traffic.py [blood-watch binary...]
Both run without a header at 0.1 s. Counts cover 19 updates after the first screen. This only counts
bytes: the tests check what the screen shows.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import pty
from random import Random
import select
import subprocess
import sys
import tempfile
import termios
import time

UPDATES = 19
WORDS = 'connection accepted worker request handled in ms cache miss for key retry queue flushed 200 404'.split()


def entry(i):
    random = Random(i)
    text = ' '.join(random.choice(WORDS) for _ in range(random.randrange(4, 10)))
    return f'12:{i // 60:02}:{i % 60:02} {text}'[:78].rstrip()


def worker(i, queue=0):
    return f'worker-{i:02}  pid {1120 + i:04}  queue {queue:03}  cpu {i + 1:02}%  memory {512 + i:04} MiB  status ready'


def containers(n):
    ids = [i for i in range(14) if not (n >= 5 and i == 3 or n >= 9 and i == 8 or n < 12 and i == 1)]
    return [f'{i * 7919:06x}  image-{i:<4}  Up {n + i:>2} seconds  service-{i}' for i in ids]


# The rows of a terminal with 90 columns, and the lines of run n.
WORKLOADS = {
    'similar log, 16 of 24 rows': (24, lambda n: [worker(i + n) for i in range(16)]),
    'similar log, newest first': (24, lambda n: [worker(UPDATES - n + i) for i in range(16)]),
    'log, 16 of 24 rows': (24, lambda n: [entry(i + n) for i in range(16)]),
    'log, all 24 rows': (24, lambda n: [entry(i + n) for i in range(24)]),
    'log, 3 lines per run': (24, lambda n: [entry(i + 3 * n) for i in range(24)]),
    'log, newest first': (24, lambda n: [entry(100 + n - i) for i in range(20)]),
    'log above a footer': (24, lambda n: [entry(i + n) for i in range(16)] + ['', 'ctrl+c to stop']),
    'container list': (24, containers),
    'one counter': (24, lambda n: [worker(i, n if i == 8 else 0) for i in range(16)]),
    'sixteen counters': (24, lambda n: [worker(i, n) for i in range(16)]),
    'nothing in common': (24, lambda n: [entry(100 * n + i) for i in range(20)]),
}


def measure(command, rows, lines):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for n in range(UPDATES + 1):
            (tmp / str(n)).write_text(''.join(line + '\n' for line in lines(n)))
        runs = tmp / 'runs'
        script = f'n=$(wc -c < {runs}); cat {tmp}/$n; printf x >> {runs}'
        runs.touch()
        master, slave = pty.openpty()
        termios.tcsetwinsize(slave, (rows, 90))
        env = dict(os.environ, TERM='xterm-256color', LC_ALL='C.UTF-8')
        p = subprocess.Popen([*command, 'sh', '-c', script], stdin=slave, stdout=slave, stderr=slave,
                             env=env, start_new_session=True)
        total, first, seen = 0, 0, 0
        try:
            end = time.monotonic() + 10
            while seen <= UPDATES:
                assert time.monotonic() < end, command
                done = runs.stat().st_size
                # The next run is 100 ms away, so everything read in this time is from this one.
                until = time.monotonic() + (.04 if done > seen else .001)
                while (left := until - time.monotonic()) > 0:
                    if select.select([master], [], [], left)[0]:
                        total += len(os.read(master, 65536))
                if done > seen:
                    assert done == seen + 1, 'the machine is too busy'
                    seen = done
                    first = first or total
        finally:
            p.kill()
            p.wait()
            os.close(master)
            os.close(slave)
        return total - first


def main():
    here = Path(__file__).resolve().parent.parent
    tools = {'watch': ['watch', '-x']} | {b: [b] for b in sys.argv[1:] or [str(here / 'blood-watch')]}
    jobs = {(name, flag, tool): ([*command, *flag, '-n', '0.1', '-t'], *work)
            for name, work in WORKLOADS.items() for flag in ((), ('-d',)) for tool, command in tools.items()}
    with ThreadPoolExecutor(8) as pool:
        sent = dict(zip(jobs, pool.map(lambda job: measure(*job), jobs.values())))
    print(f'{"":32}' + ''.join(f'{Path(tool).name:>13}' for tool in tools))
    for name in WORKLOADS:
        for flag in ((), ('-d',)):
            print(f'{" ".join((name, *flag)):32}' + ''.join(f'{sent[name, flag, tool]:>13,}' for tool in tools))


if __name__ == '__main__':
    main()
