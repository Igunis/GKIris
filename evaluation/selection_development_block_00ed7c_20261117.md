# Source-only block development selection — 2026-11-17

The input is the clean GKI `common` checkout at `00ed7c2479b4cbaa697060c41f683f2e3666edea`. Three actual `block_device_operations` tables were selected from loop, ramdisk, and zram source before projecting analyzer output or changing the block callback rule. This complements the earlier `def_blk_fops` case, which is a VFS `file_operations` table. Source file hashes are in `source_snapshot_development_block_00ed7c_20261117.json`.

- `DEV-BLOCK-LOOP-IOCTL-001`: loop disk `ioctl`.
- `DEV-BLOCK-BRD-SUBMIT-001`: ramdisk `submit_bio`, declared in `include/linux/blkdev.h` but absent from the analyzer's current callback set.
- `DEV-BLOCK-ZRAM-OPEN-001`: zram disk `open`, with module load and disk creation conditions.

These labels record source structure and conditional registration paths. They do not attest actual disk creation, final linkage, or successful runtime dispatch.
