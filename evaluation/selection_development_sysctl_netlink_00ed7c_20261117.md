# Source-only sysctl and Netlink development selection — 2026-11-17

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`. Reviewed file hashes are in `source_snapshot_development_sysctl_netlink_00ed7c_20261117.json`. The six cases were selected from source declarations and registration paths before analyzer projection.

- `DEV-SYSCTL-TAINTED-001`, `DEV-SYSCTL-SYSRQ-001`, and `DEV-SYSCTL-THREADS-MAX-001` cover three distinct callbacks in the kernel sysctl base table.
- `DEV-NETLINK-AUDIT-INPUT-001`, `DEV-NETLINK-AUDIT-BIND-001`, and `DEV-NETLINK-AUDIT-UNBIND-001` cover the receive and multicast callbacks of the audit Netlink socket.

Source paths are conditional on configuration and successful initialization. No live sysctl entry, socket, or callback invocation was observed.
