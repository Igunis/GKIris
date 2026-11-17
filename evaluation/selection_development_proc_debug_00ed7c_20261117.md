# Source-only procfs/debugfs development selection — 2026-11-17

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`, with reviewed file hashes in `source_snapshot_development_proc_debug_00ed7c_20261117.json`. The three cases were selected from two proc_create_single calls and one debugfs_create_file call before analyzer projection.

- `DEV-PROC-UPTIME-001`: `/proc/uptime` show callback.
- `DEV-PROC-MEMINFO-001`: `/proc/meminfo` show callback.
- `DEV-DEBUGFS-KPROBES-ENABLED-READ-001`: debugfs `kprobes/enabled` read callback.

The source labels do not attest live entries, mount state, or successful reads.
