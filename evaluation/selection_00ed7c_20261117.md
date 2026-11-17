# Source-only syscall case selection — 2026-11-17

The selected input is the user's clean `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`. Cases were chosen from the two syscall table headers and corresponding implementation/Makefile source lines. The analyzer's predictions for these three locators were not inspected while selecting and labeling them. Source file hashes are in `source_snapshot_00ed7c_20261117.json`.

- `ADD-SYSCALL-MEMFD-NATIVE-001`: native entry 279, development.
- `ADD-SYSCALL-IOURING-COMPAT-001`: compat entry 425, development.
- `HOLD-SYSCALL-OPENAT2-COMPAT-001`: compat entry 437, holdout. Keep this label frozen during subsequent model changes.

The labels cover source table presence and the named handler expression. They leave final binary linkage, build identity, and runtime behavior unverified. These three cases complete only the syscall group's minimum count and holdout count when combined with the two historical development cases; the other eight groups still need new source-reviewed cases.
