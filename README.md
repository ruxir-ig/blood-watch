# blood-watch

Runs a command again and again and shows its latest output. It can highlight what
changed since the previous run, and exit when something changes. For Linux, written
in [Blood](https://github.com/anomalyco/blood).

## Examples

```sh
blood-watch nvidia-smi                      # every 2 seconds
blood-watch -d -n 1 docker ps               # every second, highlight changes
blood-watch -n 0.5 -t cat /proc/loadavg     # twice a second, no header
blood-watch sh -c 'ls | wc -l'              # pipes and globs need a shell
blood-watch -g -n 5 git ls-remote origin && echo "someone pushed"
blood-watch -e -n 10 curl -fsS localhost:8080/health   # until it fails
blood-watch -n 60 --count 5 uptime > uptime.log
```

Press Ctrl+C to stop.

## Options

| Option | Meaning |
|---|---|
| `-n`, `--interval SECONDS` | Pause between runs, 0.1 or more. The default is 2. |
| `-d`, `--differences` | Highlight the characters that changed since the previous run. |
| `-g`, `--chgexit` | Exit when the output differs from the previous run. |
| `-e`, `--errexit` | Exit when the command fails, with its status. |
| `-t`, `--no-title` | Hide the header. |
| `--count N` | Stop after N runs. |
| `-h`, `--help` | Show the help. |

Options go before the command. Everything after it belongs to the command, so
`blood-watch ls -l` works. Put `--` in front of a command that starts with a dash.

## Behavior

- **No second shell.** Your own shell expands the command line first, as for any program:
  `blood-watch echo $HOME` and `blood-watch ls *` receive the expanded words, once. blood-watch
  then passes those words on byte for byte, so `blood-watch printf '%s\n' '$HOME'` prints a
  literal `$HOME`. To expand something on every run, quote it for a shell of its own:
  `blood-watch sh -c 'ls *.log'`.
- **Runs never overlap.** The pause starts when the command exits. The previous output
  stays on screen while a slow command runs.
- **Only changed rows are sent** to the terminal. A resize redraws the last output
  without running the command again.
- **After `-g`, `-e` or `--count`** the last output stays on the normal screen. After
  Ctrl+C the terminal is as it was before.
- **When standard output is a file or a pipe**, each run's output is written unchanged,
  with no header. A missing final newline is added.
- **Nothing is left running.** On exit, the command and its process group get SIGTERM, and
  SIGKILL half a second later. Background processes that a finished command left in its
  group are killed too. A daemon that starts its own session survives.

| Exit status | Meaning |
|---|---|
| status of the last run | `--count` was reached, or `-e` saw a failure |
| 0 | `-g` saw a change |
| 124 | `--count` was reached with `-g`, and nothing changed |
| 126, 127 | the command can't be run, or wasn't found |
| 128 + N | signal N ended blood-watch, such as 130 for Ctrl+C |
| 141 | the reader of the output went away |
| 1, 2 | system error, wrong usage |

## Limitations

- Colors and other escape sequences in the output are removed on a terminal.
- Long lines are cut at the edge, and output below the last row isn't shown. There is
  no scrolling. `-g` still compares all of it.
- Only the first 16 MiB of each run are kept and compared.
- The command has no terminal and no input: standard input is `/dev/null`. It can't ask
  for a password, so use `sudo blood-watch command` instead of `blood-watch sudo command`.
- If blood-watch itself is killed with SIGKILL, it can't restore the terminal or stop the
  command. `reset` repairs the terminal.
- Emoji made of several characters may take a different width than expected.

## Build and test

Building needs Blood 0.0.25 and Clang. The tests also need Python 3.11 or later.

```sh
make build    # writes ./blood-watch
make test     # unit tests in src/, then tests of the program in tests/
```

`BLOOD_JOBS` is 2 unless you set it.
