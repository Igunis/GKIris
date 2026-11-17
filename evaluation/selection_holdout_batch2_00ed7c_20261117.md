# Source-only holdout selection — 2026-11-17, batch 2

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`. These targets were selected and labeled from source definitions, operation or attribute tables, Makefiles, and source creation or registration paths. The analyzer's output for the selected locators was not inspected before freezing the cases. Reviewed file hashes are in `source_snapshot_holdout_batch2_00ed7c_20261117.json`.

- `HOLD-IOCTL-USERFAULTFD-001`: `userfaultfd_fops.unlocked_ioctl` and its syscall creation path.
- `HOLD-PROC-SOFTIRQS-001`: `/proc/softirqs` single-show callback.
- `HOLD-SYSFS-DEVICE-ONLINE-STORE-001`: conditional device online attribute store callback.
- `HOLD-SYSCTL-OOPS-BACKTRACE-001`: CONFIG_SMP-gated kernel sysctl handler.
- `HOLD-NETLINK-NLCTRL-DUMP-001`: nlctrl GETFAMILY dump callback.

The labels record source structure only. Build identity, runtime registration, and successful dispatch remain unverified. Keep the labels frozen when projecting analyzer output and during subsequent fixes.
