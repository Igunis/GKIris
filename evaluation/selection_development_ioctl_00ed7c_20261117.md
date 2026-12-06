# ioctl 개발 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 분석 결과를 조회하기 전에 inotify·tun·USB accessory의 소스에서 세 콜백을 골랐다. 파일 해시는 `source_snapshot_development_ioctl_00ed7c_20261117.json`에 있다.

- `DEV-IOCTL-INOTIFY-001`: `inotify_init1`의 익명 FD 생성 경로.
- `DEV-IOCTL-TUN-001`: 모듈 초기화 중 tun misc 장치 등록.
- `DEV-IOCTL-USB-ACCESSORY-001`: 함수 인스턴스 할당 뒤 accessory misc 장치 등록.

실행 중 장치 생성이나 `ioctl` 호출 성공은 확인하지 않았다.
