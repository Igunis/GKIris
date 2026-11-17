# Source-only anonymous FD development selection — 2026-11-17

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`, with reviewed file hashes in `source_snapshot_00ed7c_20261117.json`. The three cases were selected from source operation tables and syscall FD-creation paths before analyzer projection.

- `DEV-FD-EVENTFD-WRITE-001`: eventfd write.
- `DEV-FD-SIGNALFD-READ-001`: signalfd read.
- `DEV-FD-SIGNALFD-POLL-001`: signalfd poll.

The signalfd cases share a creation path but have different operations. These labels record source paths, not final linkage or runtime success.
