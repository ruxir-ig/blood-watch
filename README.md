# blood-watch

Run a command on a timer, highlight changes, or stop as soon as the output changes. Use `--count` for a fixed number of samples, even in a script.

```sh
make build
./blood-watch -n 0.5 -d --count 10 cat /proc/loadavg
```

Build on Linux with Blood 0.0.25, Clang and Make. Run `make test` with Python 3.11 or newer. `BLOOD_JOBS` defaults to 2.

## Three ways to use it

```sh
# Wait for a change in the working tree, checking at most 30 times
./blood-watch -g --count 30 git status --porcelain

# Capture five samples as plain text
./blood-watch -n 1 --count 5 uptime > uptime.log

# Re-evaluate a pipeline on every run
./blood-watch sh -c 'ls | wc -l'
```

Arguments pass directly to the command. Your shell expands `*` and `$HOME` once before the watcher starts. To expand them again each time, use `sh -c` as above. Put watcher options first. Everything after the command belongs to it. Use `--` before a command name that starts with a dash.

| Option | What happens |
|---|---|
| `-n`, `--interval SECONDS` | Wait after each command finishes. Default 2 seconds, minimum 0.1. Runs never overlap. |
| `-d`, `--differences` | Highlight characters that changed since the last run. |
| `-g`, `--chgexit` | Stop when the captured output changes. |
| `-e`, `--errexit` | Stop on the first command failure. |
| `-t`, `--no-title` | Hide the header. |
| `--count N` | Stop after N runs. |
| `-h`, `--help` | Print usage. |

## How much does a redraw cost?

![blood-watch. 86.2% less CPU on a 60 × 250 scrolling log. Median watcher cpu per refresh. Current Blood 405 µs, Previous Blood 2,945 µs. Excludes the command. System watch used 2,852 µs. 6 pairs  /  15 updates each.](docs/benchmark.png)

On a 60-row, 250-column scrolling log, CPU time per refresh fell **86.2%** from the previous Blood version. The watcher reuses buffers and checks moved rows without copying a screen for every possible shift.

| Workload | Stock | Before | After | Rounds |
|---|---:|---:|---:|---:|
| Log, 60 × 250 | 2,852.1 | 2,944.8 | 405.4 | 6 |
| Log, 24 × 90 | 666.1 | 985.5 | 332.6 | 6 |
| Counters, 60 × 250 | 3,287.6 | 1,676.7 | 825.8 | 6 |

Times are microseconds of watcher CPU per update, excluding the command. Stock is procps-ng `watch -x`. Each of six orders runs 15 updates per program. Try `python3 bench/cpu.py` to measure locally.

### Bytes sent to the terminal

| Workload | Stock | Before | After | Rounds |
|---|---:|---:|---:|---:|
| Log, one row up | 1,653 | 1,520 | 1,520 | 6 |
| Log, two rows up | 3,154 | 2,907 | 2,907 | 2 |
| Log, one row down | 1,976 | 1,547 | 1,547 | 2 |
| Log, one row up with `-d` | 3,264 | 2,324 | 2,324 | 2 |
| One counter | 267 | 46 | 46 | 2 |
| 16 counters | 2,140 | 1,021 | 1,021 | 2 |
| No change | 0 | 0 | 0 | 2 |
| 16 counters with `-d` | 2,719 | 1,291 | 1,291 | 2 |

Each run used 19 updates after the first frame, a 24 × 90 terminal and a 100 ms interval. All 1,200 frames across 60 sessions matched the expected visible text in libvterm. In the first row, 1,330 of the 1,520 bytes are new text. Both Blood versions already sent the same amount.

A complete screen of random text can use slightly more bytes than before. Large command outputs can use substantially more memory than system `watch` because Blood retains the captured output.

Measurements include the [starting build](https://github.com/ruxir-ig/blood-watch/tree/638dfae49f90a94c8a758ec31477275275a31227) and the updated build on a Core i7-13620H running CachyOS and Blood 0.0.25. See [five optimization rounds](bench/rounds.md) for the changes and rejected experiments.

## Screen and process behavior

- The last frame stays visible while the command runs. Resizing redraws that frame. Ctrl+C restores the previous screen. A planned stop with `--count`, `-e` or `-g` leaves the last result visible.
- The terminal view strips escape sequences and clips long lines and extra rows. Some combined emoji may occupy unexpected widths. `-g` compares even the hidden content, up to the 16 MiB capture limit per run.
- When stdout is redirected, each run prints without a header. A missing final newline is added.
- The child has no terminal and reads from `/dev/null`. Interactive prompts will fail. On shutdown the watcher signals the command’s process group with SIGTERM, then SIGKILL after half a second. A process that starts its own session can survive. Killing the watcher itself with SIGKILL prevents cleanup. Use `stty sane` or `reset` to restore echo and newline handling.

| Exit code | Meaning |
|---|---|
| Last command’s status | `--count` completed or `-e` detected a failure |
| 0 | `-g` saw a change |
| 124 | `-g` reached the count limit without a change |
| 126 or 127 | Cannot execute the command or cannot find it |
| 128 + signal | Interrupted, including 130 for Ctrl+C |
| 141 | Output reader closed the pipe |
| 1 or 2 | System error or bad usage |

[Measurement details](docs/measurements.json) · [Blood compiler](https://github.com/anomalyco/blood)
