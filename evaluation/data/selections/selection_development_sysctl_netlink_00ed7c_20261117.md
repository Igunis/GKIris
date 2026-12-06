# sysctl·Netlink 개발 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 분석 결과 조회 전에 소스 선언과 등록 경로에서 여섯 사례를 골랐다. 파일 해시는 `source_snapshot_development_sysctl_netlink_00ed7c_20261117.json`에 있다.

- `DEV-SYSCTL-TAINTED-001`, `DEV-SYSCTL-SYSRQ-001`, `DEV-SYSCTL-THREADS-MAX-001`: 커널 sysctl 기본 테이블의 서로 다른 콜백 세 건.
- `DEV-NETLINK-AUDIT-INPUT-001`, `DEV-NETLINK-AUDIT-BIND-001`, `DEV-NETLINK-AUDIT-UNBIND-001`: audit Netlink 소켓의 수신·multicast 콜백 세 건.

소스 경로는 설정과 초기화 성공에 종속된다. 실행 중 sysctl 항목·소켓·콜백 호출은 확인하지 않았다.
