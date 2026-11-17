# Source-only sysfs/configfs development selection — 2026-11-17

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`, with reviewed file hashes in `source_snapshot_development_sys_config_00ed7c_20261117.json`. These cases were selected from attribute declarations, creation calls, and a configfs subsystem before analyzer projection.

- `DEV-SYSFS-UEVENT-STORE-001`: device uevent store callback.
- `DEV-SYSFS-REMOVABLE-SHOW-001`: conditional device removable show callback.
- `DEV-CONFIGFS-GADGETS-MAKE-001`: USB gadget group creation callback.

The source labels do not attest runtime registration, mount state, permissions, or successful callback invocation.
