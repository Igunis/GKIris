# 블록 장치 개발 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 분석 결과 조회와 블록 콜백 규칙 변경에 앞서 loop·ramdisk·zram의 `block_device_operations` 세 객체를 선정했다. 앞서 선정한 `def_blk_fops`는 VFS `file_operations`이므로 별도 사례다. 파일 해시는 `source_snapshot_development_block_00ed7c_20261117.json`에 있다.

- `DEV-BLOCK-LOOP-IOCTL-001`: loop 장치의 `ioctl`.
- `DEV-BLOCK-BRD-SUBMIT-001`: ramdisk의 `submit_bio`. `include/linux/blkdev.h`에 선언돼 있으나 당시 분석기의 콜백 목록에는 없었다.
- `DEV-BLOCK-ZRAM-OPEN-001`: 모듈 로드와 디스크 생성 조건이 있는 zram의 `open`.

라벨은 소스 구조와 조건부 등록 경로를 기록한다. 실제 디스크 생성·최종 링크·실행 중 호출은 확인하지 않았다.
