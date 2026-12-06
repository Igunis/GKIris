# 시스템 콜 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. native·compat 시스템 콜 테이블과 구현·Makefile을 읽고 세 사례를 골랐다. 선정과 라벨 작성 중 해당 후보의 분석 결과는 보지 않았다. 파일 해시는 `source_snapshot_00ed7c_20261117.json`에 있다.

- `ADD-SYSCALL-MEMFD-NATIVE-001`: native 279번, 개발 사례.
- `ADD-SYSCALL-IOURING-COMPAT-001`: compat 425번, 개발 사례.
- `HOLD-SYSCALL-OPENAT2-COMPAT-001`: compat 437번, 보류 사례. 이후 수정 중에도 라벨을 유지한다.

라벨은 소스 테이블의 항목과 처리 함수 표현식만 확인한다. 최종 바이너리 연결·빌드 동일성·실행 결과는 별도 검증 대상이다. 당시 시스템 콜 계열의 최소 표본 수를 채우기 위해 기존 개발 사례 두 건에 이 세 건을 추가했다.
