# 소켓 개발 사례 선정 기록 — 2026-11-17

입력은 GKI `common`의 깨끗한 체크아웃 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이다. 분석 결과 조회 전에 PF_INET 연산 객체와 프로토콜 분기에서 세 사례를 골랐다. 파일 해시는 `source_snapshot_00ed7c_20261117.json`에 있다.

- `DEV-SOCKET-INET-STREAM-ACCEPT-001`: TCP stream의 `accept`.
- `DEV-SOCKET-INET-DGRAM-SEND-001`: UDP datagram의 `sendmsg`.
- `DEV-SOCKET-INET-RAW-RECV-001`: raw wildcard 프로토콜의 `recvmsg`.

소켓 생성·호출자 권한·실행 중 연산 성공은 확인하지 않았다.
