# 현재 GKI 소스·`vmlinux` 1차 완료 감사 — 2026-11-18

사용자가 1차 완료 범위를 실제 기기 검증에서 **다운로드한 GKI 소스와 제공된 `vmlinux`까지**로 한정했다. 대상은 `android_gki_kernel/common` HEAD `00ed7c2479b4cbaa697060c41f683f2e3666edea`, 현재 최종 `.config`, 재생성 컴파일 DB, 같은 빌드의 `vmlinux`·`System.map`·모듈이다. 이 범위의 기계 판정은 [`audit.json`](../output/static-completion-20261118/audit.json)의 8개 항목 모두 `PASS`다.

| 완료 기준 | 현재 입력의 확인 결과 | 근거 |
| --- | --- | --- |
| 소스·빌드 입력 | 소스 61,721개 파일 해시 불일치 0, 추출기·`.config`·컴파일 DB·`vmlinux`·`System.map` 해시 일치 | `output/verification-20261118-ast-v11/preflight.json`, `output/verification-20261117/full-ast-review-v2/final-input-verification.json` |
| 전체 AST·분석 | 2,868/2,868개 Clang 명령 `OK`, 정식 병합 `VALID`, 누락 입력 0. 전체 분석 후보 24,177개·소스 syscall 항목 775개 | `ast-full-merged/merge-report.json`, `gki-analysis-full-ast-v2.json` |
| 모듈·빌트인 | 모듈 TU 164/164, 모듈 필드 재배치·BTF 오프셋·AST 연결 335/335, 빌트인 핸들러 `System.map` 심볼 5,020개 | `linkage-attested-full-v2.json` |
| syscall ELF | ARM64 native·AArch32 compat 각 451개, 합계 902/902개 슬롯 대상 주소가 `vmlinux`·`System.map`과 일치 | `syscall-link-full-v2.json` |
| 고정 수작업 평가 | 기존 45건 소스·핸들러·경로 45/45 일치. 독립 빌드 holdout 10건 소스·핸들러·빌드 10/10, 경로 판정 9/9·보류 1. 새 블록 holdout 2건 경로 판정 1/1·보류 1 | `output/verification-20261117/full-ast-review-v2/` |
| 최신 코드·패키지 | 최신 `tests` 418개, `baselines` 9개, `evaluation` 23개 통과. wheel v11의 AST 생성기와 현재 분석기 소스 해시 일치. 수정한 위치 기록은 실제 GKI 문제 TU 3개에서 확인 | `output/static-completion-20261118/*.log`, `output/verification-20261117/ast-location-fixed-v11/verification.json` |

대용량 결과와 출처 증거는 `output/verification-20261117/`에 보존한다. 전체 병합 AST는 파일명 위치 수정 **이전**에 생성됐으나, 현재 분석기는 동일 컴파일 단위·선언 줄·객체명·구조체가 맞는 사실만 보수적으로 연결해 이를 처리한다. 현재 wheel의 AST 생성기는 문제 TU 3개에서 정확한 C 경로를 기록했다. 최신 생성기로 전체 2,868개를 재실행했다고 주장하지 않는다. 이를 선택적으로 확인하던 캠페인은 `output/verification-20261118-ast-v11/campaign-status.json`에 `STOPPED_EXPLORATORY`로 기록돼 있다. 완료 증거에 포함하지 않은 부분 AST·전처리 파일은 2026-11-19 정리했고, 상태 기록과 사전 입력 검증만 남겼다.

이 완료 판정은 **지원하는 정적 패턴과 해당 빌드에 한정**된다. 색인의 `PARSED_WITH_ERRORS` 10,409개와 분석 결과의 `bounded_graph_truncated=true`는 모델이 해석하지 못한 범위를 드러낸다. `UNKNOWN`을 부재나 실행 불가로 해석하지 않는다. ELF 심볼·필드 연결은 기기 배치, 모듈 로드, 런타임 등록, 접근 성공을 증명하지 않는다. 실제 기기 수집·System/Radio 주체·접근제어 검증은 사용자가 이번 완료 범위에서 제외했다. 과거 별도 환경의 `resolve_btfids` 실패 원인도 당시 원본 로그가 없어 여전히 미확정이며, 현재 빌드·`vmlinux`의 성공으로 소급 확정하지 않는다.
