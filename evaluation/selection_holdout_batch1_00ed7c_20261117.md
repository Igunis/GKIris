# Source-only holdout selection — 2026-11-17, batch 1

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`. These three targets were selected from source definitions, operation tables, Makefiles, and source creation or registration paths. The analyzer's output for these locators was not inspected during selection or labeling. File hashes are frozen in `source_snapshot_holdout_batch1_00ed7c_20261117.json`.

- `HOLD-ANONFD-TIMERFD-READ-001`: `timerfd_fops.read` reached through `timerfd_create`.
- `HOLD-BLOCK-VFS-READ-001`: `def_blk_fops.read_iter` assigned to a special block inode.
- `HOLD-SOCKET-INET-BIND-001`: `inet_stream_ops.bind` selected through the PF_INET stream/TCP protocol switch.

The labels describe source structure and conditional paths. They do not attest final binary linkage, device existence, or successful runtime operations. Keep the labels frozen when projecting analyzer output and during subsequent fixes.
