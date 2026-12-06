# sysfs·configfs 개발 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 분석 결과 조회 전에 속성 선언·생성 호출·configfs subsystem에서 세 사례를 골랐다. 파일 해시는 `source_snapshot_development_sys_config_00ed7c_20261117.json`에 있다.

- `DEV-SYSFS-UEVENT-STORE-001`: device uevent의 store 콜백.
- `DEV-SYSFS-REMOVABLE-SHOW-001`: 조건부 device removable의 show 콜백.
- `DEV-CONFIGFS-GADGETS-MAKE-001`: USB gadget group 생성 콜백.

실행 중 등록·마운트·접근 권한·콜백 호출은 확인하지 않았다.
