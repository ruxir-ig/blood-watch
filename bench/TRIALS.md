# Trials: fewer terminal bytes for scrolling logs

Measured on 2026-12-28/29 with `watch` from procps-ng 4.0.8. Each number is the bytes sent for 19
updates after the first screen. `python3 bench/traffic.py` repeats the comparison.

The main workload is a log of 16 similar lines that moves up one line per run, without a header, on 24
rows and 90 columns. The full log and the containers are from a scratch corpus at 80 columns, so their
numbers differ a little from those of `traffic.py`.

| Trial | Main | Main, `-d` | Full-screen log | Containers | 16 counters | Kept |
|---|---:|---:|---:|---:|---:|---|
| system `watch` | 1,653 | 3,264 | 1,037 | 2,372 | 2,140 | |
| 0. Cells that changed | 7,551 | 8,863 | 23,978 | 1,833 | 1,608 | start |
| 1. Delete and insert lines | 1,558 | 2,528 | 1,227 | 1,833 | 1,608 | yes |
| 2. Remember the cursor, shorter moves, scroll with a newline at the bottom | 1,539 | 2,364 | 1,056 | 1,818 | 1,591 | yes |
| 3. Output processing off, so a newline only moves down | 1,520 | 2,324 | 1,037 | 1,415 | 1,021 | yes |
| 4. Skip blanks on blank cells | 1,520 | 2,432 | 1,037 | 1,407 | 1,021 | with 7 |
| 5. Find moved lines that also changed | 1,520 | 2,432 | 1,037 | 875 | 1,021 | yes |
| 6. Trial 3 with `CSI S` instead of the newline | 1,406 | 2,216 | 1,075 | 1,415 | 1,021 | no |
| 7. Count highlight switches when crossing a gap | 1,520 | 2,324 | 1,037 | 875 | 1,021 | yes |
| 8. Spaces instead of an erase for one or two cells | 1,520 | 2,324 | 1,037 | 875 | 1,021 | no |

- A scroll region was not built: setting, scrolling and resetting it takes more bytes than deleting a
  line, by about 89 to 80 per update on the main workload.
- Trial 4 alone made the main workload with `-d` worse. Trial 7 fixed that.
- Trial 6 saves 6 bytes per update, only without a header and when the log does not fill the screen. The
  Linux console has no `CSI S` in its terminfo entry and would show wrong text.
- Trial 8 saved less than 0.1% in total and leaves spaces in copied text.

The search for moved lines compares at most about 256,000 bytes and rows, and at least one line in each
direction. Beyond that it only finds shorter moves. On 60 by 250 cells of random text an update took
about 1 to 4 ms of CPU time, up from 1 to 3 ms before these trials.
