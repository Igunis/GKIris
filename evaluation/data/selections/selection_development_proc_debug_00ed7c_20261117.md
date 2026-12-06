# procfs·debugfs 개발 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 분석 결과 조회 전에 `proc_create_single` 호출 두 건과 `debugfs_create_file` 호출 한 건에서 사례를 골랐다. 파일 해시는 `source_snapshot_development_proc_debug_00ed7c_20261117.json`에 있다.

- `DEV-PROC-UPTIME-001`: `/proc/uptime`의 show 콜백.
- `DEV-PROC-MEMINFO-001`: `/proc/meminfo`의 show 콜백.
- `DEV-DEBUGFS-KPROBES-ENABLED-READ-001`: debugfs `kprobes/enabled`의 read 콜백.

실행 중 항목 존재·마운트 상태·읽기 성공은 확인하지 않았다.
