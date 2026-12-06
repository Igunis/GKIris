# 보류 평가 사례 선정 기록 2 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 소스 정의·연산 객체 또는 속성·Makefile·생성 또는 등록 경로에서 다섯 사례를 선정했다. 선정과 라벨 작성 중 해당 분석 결과는 보지 않았다. 파일 해시는 `source_snapshot_holdout_batch2_00ed7c_20261117.json`에 고정했다.

- `HOLD-IOCTL-USERFAULTFD-001`: `userfaultfd_fops.unlocked_ioctl`과 시스템 콜 생성 경로.
- `HOLD-PROC-SOFTIRQS-001`: `/proc/softirqs`의 single-show 콜백.
- `HOLD-SYSFS-DEVICE-ONLINE-STORE-001`: 조건부 device online 속성의 store 콜백.
- `HOLD-SYSCTL-OOPS-BACKTRACE-001`: `CONFIG_SMP` 조건이 있는 커널 sysctl 처리 함수.
- `HOLD-NETLINK-NLCTRL-DUMP-001`: nlctrl GETFAMILY dump 콜백.

라벨은 소스 구조만 기록한다. 빌드 동일성·실행 중 등록·호출 성공은 확인하지 않았다. 이후 결과 투영과 수정 중에도 선정 라벨을 유지한다.
