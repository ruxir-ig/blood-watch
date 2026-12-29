# Five rounds on CPU time, memory and traffic

Measured on 2026-12-29 on a Core i7-13620H with Linux 7.4, Blood 0.0.25 and `watch` from procps-ng
4.0.8. The start is commit 638dfae. Each round builds on what the round before kept. Earlier trials are
in [TRIALS.md](TRIALS.md).

| Per update | `watch` | Start | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Log, 24x90: thousand instructions | 878 | 1,569 | 1,385 | 144 | 153 | 114 | 112 |
| Log, 60x250: thousand instructions | 9,829 | 10,254 | 10,075 | 493 | 532 | 423 | 420 |
| New screen, 60x250: thousand instructions | 13,361 | 22,815 | 22,630 | 3,310 | 3,875 | 2,944 | 2,941 |
| Log, 60x250: CPU time in µs | 3,044 | 3,015 | 2,725 | 422 | 427 | 382 | 359 |
| Fixed output, 24x90: CPU time in µs | | 878 | 256 | 244 | 238 | 240 | 250 |
| Resident memory, log 24x90: KiB | 3,460 | 4,632 | 2,476 | 2,460 | 2,464 | 2,468 | 2,468 |
| Main log, 19 updates: bytes | 1,653 | 1,520 | 1,520 | 1,520 | 1,520 | 1,520 | 1,520 |
| JSON status, 19 updates: bytes | 4,645 | 3,897 | 3,897 | 3,897 | 3,223 | 3,223 | 3,223 |

## How it was measured

- Instructions are user-space ones of the watcher alone, from `perf_event_open`. They repeat within about
  1%. CPU time includes the kernel and comes from `/proc/PID/schedstat`. It moves with the clock speed,
  by up to three times between runs, so only compare numbers of one run. `bench/cpu.py` measures CPU time
  and memory in the same way. It gave 1,394 to 377 µs for the log at 24x90, and 3,366 to 453 µs at 60x250.
- Medians of 6 interleaved runs of 25 updates, each on a performance core.
- Bytes come from 35 workloads, each with and without `-d`: the ones in `bench/traffic.py` and similar
  ones, `/proc/meminfo`, `/proc/interrupts`, `ps`, `free`, `/proc/net/dev`, windows on a real
  `pacman.log`, `ls -l` and `systemctl list-units`, and made-up tables, status lines and JSON.
- Correctness: every cell of random sessions checked in libvterm, and the same bytes in kitty's own
  terminal engine. They cover moved lines, text that moves sideways, wide and joined characters, tabs,
  `-d` and screens from 3x5 to 30x132. The final build passed 24 sessions with 1,440 screens. The header,
  `-d`, a resize, Ctrl+Z with `fg` and Ctrl+C were tried in tmux, and `stty -a` was the same afterwards.

## 1. Starting the command

Bottleneck: 394 `mprotect` and 197 `madvise` calls in three runs. `provide { std.mem.Arena }` around the
C strings for `posix_spawnp` maps 1 MiB in steps of 16 KiB, and its bookkeeping keeps 2 MiB in use.

- Kept: the arguments and the environment are copied once, with `strdup`. Output is read straight into
  its buffer instead of through a zeroed 64 KiB one. `waitid` is only called after a SIGCHLD.
- System calls per run on a terminal: 221 to 28. CPU time with fixed output: 71% less. Memory: 47% less.

## 2. Finding moved lines

Bottleneck: every possible shift compared every row byte by byte, twice, and each try copied all rows.

- Kept: shifts that can't save more than the best one so far are skipped, bytes are compared 32 at a
  time, moved rows are numbers instead of copies, rows of printable ASCII need no list of cells, a try
  stops when it gets longer than the best, and cursor moves build no strings.
- Log, 24x90: 90% fewer instructions than after round 1. Log, 60x250: 95% fewer. Same bytes, except that
  shifts saving less than 1/64 of the changes are no longer tried.
- The search now goes four times as far on huge screens.

## 3. Fewer bytes

| Variant | Bytes, all workloads | Kept |
|---|---:|---|
| Tabs to cross gaps | -1.2% | no |
| Repeat character (`CSI b`) | first screens only | no |
| Matching moved lines by cell with `-d` | -0.05% | no |
| Insert and delete characters (`CSI @`, `CSI P`) | -0.5% | yes |

- Tabs saved 19 bytes on the main log, up to 13% on tables. With tab stops every 4 columns, all 20
  screens were wrong. `watch` and the current build got all 20 right.
- Repeats would have saved 39 of 268 bytes on the first screen of a list of progress bars and nothing in
  its updates. The Linux console, tmux and Konsole don't list the sequence in terminfo.
- Inserting and deleting characters moves the rest of a row when a number gets longer or shorter. JSON
  status: 17% fewer bytes. Status lines: 14% fewer. Costs about 6% more instructions on a log.

## 4. Turning output into rows

Bottleneck: a string for each column of any row with colors, highlights or characters outside ASCII.

| Building 18 rows: instructions | Before | After |
|---|---:|---:|
| Colored output | 417,066 | 40,254 |
| Highlights | 737,580 | 118,977 |
| Other characters | 427,978 | 156,747 |

- Kept: text is cleaned and measured as bytes, and runs of cells are copied at once.
- Taken back later: the search counted what a move down would blank. That skipped moves that did pay off,
  see [the correction](#correction-lines-that-move-down).
- Rejected: keeping the cells of each row for later tries. 0.5% fewer instructions for more code.

## 5. Startup, memory and large output

| Variant | Result | Kept |
|---|---|---|
| Link-time optimization | 3% faster start, no clear gain per update, needs LLD | no |
| Optimize for size | 76 KiB less memory, up to 65% more instructions | no |
| Static musl build | needs a musl sysroot, not measured | no |
| Return memory to the system after large output | 7 MB output: 59% less memory, 58% more CPU time | no |
| Fill the buffer of an old output again | 7 MB output: 24% less memory, 9% less CPU time | yes |

One run of `true` takes 0.96 ms instead of 1.19 ms, all from round 1. `--help` still takes 0.67 ms.

## Correction: lines that move down

Commits 7abf530 and 994881b, rounds 4 and 5, sent far too much when similar lines moved down. An
independent check found it. 19 updates, 24x90, 16 rows like `worker-07  pid 1127  ...`, one new row on top:

| Bytes | `watch` | Start | Rounds 1-3 | Rounds 4-5 | Fixed |
|---|---:|---:|---:|---:|---:|
| Newest line first | 1,976 | 1,547 | 1,547 | 7,133 | 1,547 |
| Newest line first, `-d` | 3,668 | 2,353 | 2,353 | 8,203 | 2,353 |

- Cause: round 4 charged a move down for the text it blanks, about 70 bytes here. The gain only counted
  the 4 digits that differ in each row, not the cursor moves between them, so the move was never tried.
- Why it was missed: the workload with the newest line first had lines with little in common.
- Fix: the charge is gone. Moves are tried and compared by the bytes they really take, as before.
- 12,000 generated screens, with lines moved up, down, in, out and around in seven kinds of text: 3,925,773
  bytes at the start, 3,908,422 after round 5, 3,755,077 fixed, the same as after round 3. Round 5 was
  more than 10% worse than the start on 934 of them, the fix on 45.
- The charge did help in places: lines of random text with new ones between them now take 77,899 bytes
  instead of 70,545 (79,509 at the start).
- Cost: thousand instructions per update went from 112 to 138 for the log at 24x90 (1,569 at the start) and
  from 422 to 466 at 60x250 (10,242). A new 60x250 screen stays at 2,900. The tables above show the rounds
  as they were measured, without this fix.
- Two tests now cover similar lines that move up and down. Both fail without the fix. 18 more random
  sessions with 1,080 screens were right in libvterm and kitty.

## What is left

- Main log: 1,330 of the 1,520 bytes are the text of the new lines. The other 10 per update delete a line
  and move the cursor. `CSI S` would save 6 of them, but not on every terminal (see TRIALS.md).
- Startup: an empty C program takes 0.60 ms, so 0.07 ms of `--help` is ours.
- CPU time: a bare C loop that starts the command, reads it, waits and writes 78 bytes took 138 µs per
  update where round 4 took 192. The rest is mostly the kernel starting a process.
- Memory: 2.0 MB of the 2.5 MB are shared pages of the C library and loader. The C loop needs 1.9 MB.
- These are limits of this design on this computer, not proofs that nothing smaller exists.

## What got worse

- A completely new 60x250 screen of random text takes 0.4% more bytes (14,823 to 14,888), and `ps` took
  2,194 instead of 2,184.
- 45 of the 12,000 generated screens take over 10% more bytes than at the start, the worst 1,301 instead
  of 846. All screens together take 4% less.
- Large output still needs memory: 19 MB for 7 MB of output, where `watch` stays at 3.5 MB.
- The binary grew from 303 to 307 KB.
