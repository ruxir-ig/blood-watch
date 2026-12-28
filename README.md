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

![One counter over 19 updates used 153 bytes in blood-watch and 267 bytes in watch.](docs/benchmark.png)

When a counter changes from `008` to `009`, `blood-watch` can send just the new digit and its position. This works for fixed-width, plain ASCII rows. The renderer tracks highlighting and wide characters. Where terminal widths are uncertain, it redraws the rest of the line from a known position.

| Changes in a 16-row display | blood-watch | procps-ng watch 4.0.8 |
|---|---:|---:|
| No changes | 0 B | 0 B |
| One counter | 153 B | 267 B |
| All 16 counters | 1,608 B | 2,140 B |

The table gives median bytes sent over 19 updates after the first frame. One counter took 43% fewer bytes than stock watch. Including the first frame, the totals were 1,345 and 1,527 bytes respectively. The display updated about every 102 ms in both programs. The Blood process used more resident memory.

I ran eight pairs per case in a 90×24 pseudo-terminal with `TERM=xterm-256color`, on CachyOS with a Core i7-13620H. Both programs ran the same 16-line ASCII command directly with `-n 0.1 -t`. Stock watch also used `-x`. After timing, I replayed the output in libvterm and checked all 16 rows of every frame. All 960 frames matched. The byte counts measure terminal traffic before compression.

Two extra pairs per scenario showed where this helps. With `-d` and all 16 counters changing, the port sent 1,945 bytes against 2,719 for stock watch. A scrolling log went the other way, with 7,551 bytes against 1,653. If the entire display shifts up one line on each refresh, stock watch can scroll more efficiently. Terminals configured for double-width ambiguous characters may position some changes incorrectly.

## Screen and process behavior

- The last frame stays visible while the command runs. Resizing redraws that frame. Ctrl+C restores the previous screen. A planned stop with `--count`, `-e` or `-g` leaves the last result visible.
- The terminal view strips escape sequences and clips long lines and extra rows. Some combined emoji may occupy unexpected widths. `-g` compares even the hidden content, up to the 16 MiB capture limit per run.
- When stdout is redirected, each run prints without a header. A missing final newline is added.
- The child has no terminal and reads from `/dev/null`. Interactive prompts will fail. On shutdown the watcher signals the command’s process group with SIGTERM, then SIGKILL after half a second. A process that starts its own session can survive. Killing the watcher itself with SIGKILL prevents cleanup. Use `reset` if the terminal needs repair.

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
