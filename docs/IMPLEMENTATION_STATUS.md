# 구현 완료 추적

사용자 목표는 모든 미구현·TODO 해결이다. 체크박스 제거가 아닌 실행 증거로 완료를 판정한다. `main`의 README·TODO, 현재 인계 브랜치의 구현, 독립 평가 규약, 상위 디렉터리의 v4 프로젝트 계획과 최신 세션 인계를 함께 대조했다. 과거 실패 기록과 범위 제외는 구현 완료로 바꾸지 않는다.

| ID | 요구사항과 근거 | 현재 상태 | 완료를 입증할 증거 |
| --- | --- | --- | --- |
| I01 | 동일 소스·설정·DB·산출물 계약, 전체 소스 색인 | 61,721파일 전체 색인·후보 분석·사후 해시 대조 완료. 정식 빌드/AST 실행 출처 검증은 I02에 남음 | `verification-final.json`: 소스 불일치 0, 추출기/설정/DB/제공 산출물 해시 일치 |
| I02 | 전체 AST 실행·재개·결합·최종 Analyzer | 4/2,868 TU 확인. 전체 소스+대표 AST 분석은 완료, 전체 AST 실행·정식 결합은 미완료 | 전체 명령별 결과, 정식 결합, 전체 분석 및 자원 기록 |
| I03 | `devlist[index]`→지역 별칭→`f_op` 연결 (`evaluation/known_gaps.md`) | 지원 패턴 구현·회귀 검증 완료 | [구현·검증 범위](../evaluation/known_gaps.md), `tests/test_array_flow.py` 16개 포함 최신 총 423개 통과 |
| I04 | syscall·제공 드라이버/모듈 전체 인벤토리, 바이너리와 연결 상태 | `inventory` CLI와 실제 산출물 목록 완료. TU-모듈-인터페이스·현재 바이너리 syscall 심볼 연결은 별도 | `inventory-final.json`: TU 2,868·산출물 2,410·패키지/경로별 모듈 근거 1,476, 진단 0 |
| I05 | 독립 평가 9계열×최소5건, 계열별 holdout, 새 소스 스냅샷 | pilot/development 13건, Binder 스냅샷 불일치 | 비교 전 고정된 소스 검토·라벨·스냅샷, 기준선 및 통합 분석 비교 |
| I06 | 후보에 독립적인 기기 수집, 실제 주체 자격 | `collect` CLI·원시 명령 기록·`/dev`/모듈/기기 식별·수집기 자격 표본 구현. 경로 상위 디렉터리 메타데이터와 `/sys/kernel/notes` GNU build ID를 추가했다. 명령 timeout 뒤 종료 확인도 2초로 제한하고 미확인은 저널에 남긴다. 실제 AVD·System·Radio 검증 미완료 | [수집 도구 범위와 실행](runtime-collector.md), `output/runtime-20261106/` |
| I07 | 정상 probe 명세·C 실행기·주체 어댑터·타임아웃·정리 | 제한된 `openat`·`getpid` 명세, C 실행기, ADB shell 배포·실행·정리, 실행 위치 자격·원시 errno 기록과 모의/로컬 시험을 추가했다. NDK r23 arm64-v8a 교차 빌드와 ELF 로더를 확인하고 지연된 장치 FD 정리에도 alarm 제한이 적용됨을 호스트 시험으로 확인했다. `vmlinux`와 기기 GNU build ID의 일치·불일치·미확인을 구분한다. 실제 기기와 System·Radio 어댑터는 미완료 | [probe 절차와 한계](runtime-probes.md), shell 장치3개+syscall1개 실제 시연, 실제 서비스 문맥 검증 |
| I08 | 직접 open의 DAC·SELinux 지원 모델, 예측과 관측 분리 | 관측 전 `probe-predict`를 고정하고 경로별 소유자 mode, SELinux enforcement, seccomp mode의 보수적 모델을 구현했다. ACL·SELinux allow 규칙·seccomp 필터 본문 및 실제 정책 대조는 미완료 | [예측 범위](runtime-probes.md), 지원 범위의 허용·거부·미확인·분석 오류 시험과 실제 정책/문맥 대조 |
| I09 | 주체별 조회·설명·정적/동적 불일치·CSV/HTML | `probe-report` JSON·CSV·정적 HTML 초안 구현. catalog·snapshot·고정 예측·run 해시와 원시 stdout/stderr 파일의 크기·SHA-256을 대조하고 정적 연결, 기기 존재, 예측, 관측을 분리한다. 원시 파일이 누락·변경된 관측의 접근제어 비교는 보류한다. 실제 기기/서비스 보고서는 미완료 | [보고서 절차](runtime-probes.md), 실제 입력부터 보고서까지 재실행 및 원시 관측 검토 |
| I10 | 패키지·명령·예제·재현·전체 시험 및 최종 완료 감사 | 2026-11-15 전체 423개 통과(`tests` 393, `baselines` 9, `evaluation` 21). 최신 wheel 별도 설치·소스 일치·CLI 합성 입력 검증; 실제 기기·최종 완료 감사 남음 | `output/release-prep-20261115/`의 시험·설치·합성 결과와 [최신 인계](SESSION_CONTEXT_20261113.md) |
| H01 | 과거 `resolve_btfids` 실패의 실제 원인 (TODO touch 1) | 당시 원시 로그 없음; 새 빌드 성공과 별개 | 당시 명령·입력·첫 오류 로그와 재현 대조; 없으면 원인 미확정 유지 |

v4의 제외 범위(퍼징·exploit, 임의 ioctl 탐색, 모든 함수의 도달 가능성 증명, 범용 OEM 빌드 시스템 등)는 이 목표로 새로 추가하지 않는다. 지원하지 않은 자료를 `UNKNOWN`으로 남기는 계약은 유지한다. Rust/assembly 전체 의미론이나 전체 GNU make 구현을 TODO로 오인하지 않는다.

사용자는 실기기를 아직 선정하지 않았고 Android Studio의 Pixel 7 프로필 AVD를 향후 후보로 제시했다. 우선 PC의 정적 분석을 진행하고 수집·시험 도구는 AVD 검증을 준비한다. AVD의 이름만으로 Pixel 7 하드웨어나 현재 ARM64 빌드와 동일하다고 간주하지 않으며 실제 ABI·커널·빌드 대응을 확인한다. 기기/AVD·서비스·정책 자료가 필요한 실증은 미완료로 남긴다. 평가에 개발자가 이미 본 결과를 정답으로 사용하거나 같은 개발 사례를 독립 holdout으로 다시 이름 붙이지 않는다. 과거 문서의 팀 공유·commit 절차를 위해 임의로 메시지 전송이나 push를 수행하지 않는다.

현재 생성 위치는 `output/implementation-20261106-LQn0x3/`다. 전체 색인은 61,721개 파일, 411,904개 객체이며 실행 시간 3:05.91, 최대 RSS 3,443,932 KiB였다. 로그·캐시·색인을 보관했다. 모든 요구사항의 완료가 검증될 때까지 목표는 활성 상태로 유지한다.

전체 후보 분석은 `analysis-final.json`, 보고서는 `report-final.md`다. 후보 24,105개·소스 syscall 테이블 항목 775개이며 실행 시간 37.56초, 최대 RSS 8,069,888 KiB였다. 등록 호출 6,099/6,099개, 그래프 상태 10,557개를 처리했고 새 자원 상한에 걸린 후보는 0개다. 기존 함수/객체 깊이·경로 수 제한은 여전히 도달했으며 `bounded_graph_truncated=true`다. 이 결과는 전체 AST 확인이나 runtime 사용 가능성의 완료를 뜻하지 않는다.
