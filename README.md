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

![Nineteen one-line scrolls used 1,520 bytes in blood-watch and 1,653 in watch.](docs/benchmark.png)

When a log advances by one line, most of the previous frame is still on screen. The renderer can move the matching rows and fill in the gaps. It compares the cost in terminal bytes with editing individual cells and sends the shorter sequence. It tracks the cursor across frames and resets its position after a resize. The search for matching rows is bounded.

On this laptop, 19 one-line scrolls cost 1,520 bytes, down from 7,551 for the [previous build](https://github.com/ruxir-ig/blood-watch/tree/16caa8ca406f977f5a253f169100d61c835bb266). That’s 8% fewer update bytes than procps-ng watch 4.0.8. Including the first paint, the totals were 2,696 bytes for this build and 2,913 for stock watch.

| Workload | Stock | Previous | Current | Rounds |
|---|---:|---:|---:|---:|
| Log, one row up | 1,653 B | 7,551 B | 1,520 B | 6 |
| Log, two rows up | 3,154 B | 7,672 B | 2,907 B | 2 |
| Log, one row down | 1,976 B | 7,551 B | 1,547 B | 2 |
| Log, one row up with `-d` | 3,264 B | 8,863 B | 2,324 B | 2 |
| One counter | 267 B | 153 B | 46 B | 2 |
| 16 counters | 2,140 B | 1,608 B | 1,021 B | 2 |
| No changes | 0 B | 0 B | 0 B | 2 |
| 16 counters with `-d` | 2,719 B | 1,945 B | 1,291 B | 2 |

Each row shows median bytes after the first paint. One round runs stock, previous and current once each. The primary test used every possible ordering. The other rows used two opposite orders. Stock watch ran with `-x`. All three ran a 16-line ASCII command with `-n 0.1 -t` in a 90×24 pseudo-terminal with `TERM=xterm-256color`. Each session checked the text of all 20 frames in libvterm and verified terminal settings after exit.

See [the eight renderer trials](bench/TRIALS.md) for the alternatives. The renderer remembers its cursor position between frames. If another process writes to the same terminal, resize it to force a repaint. Large screens limit how far the program searches for matching rows. These results measure terminal traffic. A smaller update can take more CPU to plan. Terminals configured for double-width ambiguous characters may position some changes incorrectly.

The host ran CachyOS, Linux 7.4 and Blood 0.0.25 on a Core i7-13620H with the balanced profile on AC power.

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
