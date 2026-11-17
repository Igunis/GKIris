# Source-only ioctl development selection — 2026-11-17

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`, with reviewed file hashes in `source_snapshot_development_ioctl_00ed7c_20261117.json`. These three callbacks were selected from inotify, tun, and USB accessory source before analyzer projection.

- `DEV-IOCTL-INOTIFY-001`: anonymous FD creation through inotify_init1.
- `DEV-IOCTL-TUN-001`: tun misc device registration at module initialization.
- `DEV-IOCTL-USB-ACCESSORY-001`: accessory misc registration after function instance allocation.

The source path labels do not attest runtime device creation or successful ioctl dispatch.
