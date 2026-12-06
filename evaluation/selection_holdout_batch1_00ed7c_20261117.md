# 보류 평가 사례 선정 기록 1 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 소스 정의·연산 객체·Makefile·생성 또는 등록 경로에서 세 사례를 선정했다. 선정과 라벨 작성 중 해당 분석 결과는 보지 않았다. 파일 해시는 `source_snapshot_holdout_batch1_00ed7c_20261117.json`에 고정했다.

- `HOLD-ANONFD-TIMERFD-READ-001`: `timerfd_create`를 거치는 `timerfd_fops.read`.
- `HOLD-BLOCK-VFS-READ-001`: 특수 블록 inode에 대입되는 `def_blk_fops.read_iter`.
- `HOLD-SOCKET-INET-BIND-001`: PF_INET stream/TCP 분기로 선택되는 `inet_stream_ops.bind`.

라벨은 소스 구조와 조건부 경로를 기록한다. 최종 링크·장치 존재·실행 중 연산 성공은 확인하지 않았다. 이후 결과 투영과 수정 중에도 선정 라벨을 유지한다.
