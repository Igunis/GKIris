# Source-only socket development selection — 2026-11-17

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`, with reviewed file hashes in `source_snapshot_00ed7c_20261117.json`. The three cases were selected from PF_INET operation tables and protocol switches before analyzer projection.

- `DEV-SOCKET-INET-STREAM-ACCEPT-001`: TCP stream accept.
- `DEV-SOCKET-INET-DGRAM-SEND-001`: UDP datagram sendmsg.
- `DEV-SOCKET-INET-RAW-RECV-001`: raw wildcard protocol recvmsg.

The source labels do not attest socket creation, caller permission, or successful runtime operations.
