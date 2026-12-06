# 익명 FD 개발 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 분석 결과를 조회하기 전에 연산 객체와 시스템 콜의 FD 생성 경로에서 세 사례를 골랐다. 파일 해시는 `source_snapshot_00ed7c_20261117.json`에 있다.

- `DEV-FD-EVENTFD-WRITE-001`: eventfd의 `write`.
- `DEV-FD-SIGNALFD-READ-001`: signalfd의 `read`.
- `DEV-FD-SIGNALFD-POLL-001`: signalfd의 `poll`.

signalfd 두 사례는 생성 경로를 공유하지만 연산이 다르다. 최종 링크와 실행 성공은 이 라벨의 검증 범위에 없다.
