# sky 주간 중간 제출본

2026-10-27 작성. 이번 주 공유를 위한 **검수된 현재 코드와 재현 가능한 작은 데모**다.
전체 1차 완료를 기다리지 않고 현재 결과를 공유한다. 아직 commit/push하지 않았다.

분석기는 사용자 공간 인터페이스의 소스 후보, 설정 조건, 핸들러와 등록 근거를 구분한다.
후보를 찾았다는 것과 실제 컴파일·등록·접근 성공은 다르다.

## 바로 실행하기

[CLI 데모 안내](sky-demo.md)에 따라 기존 Python 환경과 새 출력 경로를 선택하고
`bash docs/sky-demo.sh`를 실행한다. 커널 소스나 Clang 없이 저장소의 mini fixture로
index → build-import → analyze → summary → explain → report를 확인할 수 있다.
같은 안내에 실제 common이 있는 팀원을 위한 기존 14개 시험 명령도 있다.

## 완료된 범위와 근거

| 단계 | 확인된 결과 | 범위 |
|---|---|---|
| S1 기본 실행·설정 대조 | CLI 파이프라인과 파일/콜백/모듈 문맥 비교. 이번 mini 데모도 세 설정 모두 후보 21개 | 초기 58개 시험은 42 PASS/16 SKIP였다. 이후 실제 소스와 작은 Clang을 확보해 검증했다 |
| S2 실제 소스·조사 기준선 | 실제 common 시험 14개, 조사 파일 61,721개와 23개 표본 검수 통과 | 23개 표본은 전체 누락률의 분모가 아니다 |
| S4 중 C15/C17/C18 | 매크로가 만드는 객체 및 show/open/read 등 연결 보강. 그 버전의 전수 비교 검수 통과 | 생성 함수 본문·get/set 간접 호출까지 복원한 것은 아니다 |
| S3 보완 | CPP 줄 연결 주석 오류와 Kbuild include의 잘못된 확정 수정. 독립 92 PASS, FAIL/ERROR/SKIP 0 | `PASS_FOR_SUBMITTED_FIX_SCOPE`. 범용 CPP/Make 전체 지원 승인이 아니다 |
| 이번 중간 인계 | 공유용 문서·검수 원문·작은 데모·업로드 목록 준비 | 이번 문서/데모는 자체 실행 확인. 아직 팀 업로드·수신 완료는 아니다 |

S3 독립 검수는 실제 소스 6개/21개 fragment, 각 60개 후보의 전체 필드 일치,
기존 반례·대조 8개, Clang guard oracle 16개, 기존 자료 보존도 확인했다.
이번 문서 준비에서 92개 전체 시험을 다시 실행하지 않았다.

저장소 안에서 확인할 수 있는 근거:

- [S2 실제 14개 시험 검수](evidence/s2-real-review.txt), [S2 조사 범위 검수](evidence/s2-coverage-review.txt)
- [C17 검수](evidence/c17-review.txt), [C18 검수](evidence/c18-review.txt), [C15·세 수정 전수 비교 검수](evidence/c15-fullindex-review.txt)
- [S3 보완 독립 검수](evidence/s3-review-20261027.txt)
- [출처·SHA-256과 검수 요약](evidence/sky-review-20261027.json), [이번 데모 요약](evidence/sky-demo-20261027.json)

검수 원문은 당시 기록이다. 원문의 “다음 작업 미실행”과 브랜치/파일 해시는 그 시점에
해당한다. 현재 진행 상태는 이 문서와 [상세 진행 기록](sky-progress.md)을 기준으로 읽는다.

## 입력과 버전

- 분석기: `sky`, 기준 HEAD `5535ba39d570fed05d0d5f7b635108a5f4cdba67` 위의 검수된 미커밋 변경.
  준비 시작 시 프로젝트 32개 파일이 마지막 검수 입력 해시와 일치했다.
- 실제 커널: README 원본 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`.
  **팀장님의 로컬 수정 13개는 미반영**이다. Pixel7 커널로 대체하지 않았다.
- WSL Pixel7-Build, Python 3.12.3, tree-sitter 0.25.2, tree-sitter-c 0.24.1, ijson 3.4.0.post0.
  작은 Clang fixture의 기존 검증 버전은 Clang 17.0.2이다. mini 데모는 Clang을 사용하지 않는다.
- 현재 extractor digest:
  `73cefd1efddb8045c2d69f06a41b2a019943a26d987f00fc47b18bc4c322407f`.

10월20일 C15/C17/C18 전체 색인의 extractor digest는
`d49450c58d5ba36618ae8100b5baa25abbc4c8ecd4d61723f75d9452a2491474`다.
그 실행에서 객체 402,588개, 지원 연산 필드 22,869개, 함수 레코드 304,022개,
syscall 매크로 표현 544개, syscall root 570개, 진단 169,914개였다.
각각 다른 레코드 단위이며 고유 함수나 ABI entry 수로 바꾸거나 합산하지 않는다.
**현재 코드로 전체 색인을 갱신한 결과가 아니다.** PARSED도 최종 진단 0을 뜻하지 않는다.

## 남은 작업

- S4: 블록 장치·socket/proto·configfs·sysctl·Netlink의 실제 제외/미확인 사례,
  ARM64 native/AArch32 compat ABI 테이블 대조, 동적 대입의 이유별 실제 사례 조회.
  정상 사례가 있는 계열도 해당 부족분은 남는다. 대부분 증거 보완이며 모두 새 기능 개발은 아니다.
- S5: 코드가 안정된 뒤 최종 전체 색인·집계·출현 개수 회귀 비교와 최종 인계 묶음.
- touch: 동일 실행 출처의 빌드/최종 `.config`/compdb/실제 커널 TU·전체 AST.
  현재 완료 여부를 추측하지 않으며 sky 개인 완료의 선행 조건으로 추가하지 않는다.
  통합 시 소스 수정 상태·해시·설정·아키텍처·스키마를 먼저 대조한다.

GAPS의 최종 인계 순서는 유지한다. 이번 주 중간 제출은 먼저 준비하며,
최종 색인 완료까지 공유를 미루지 않는다. 모든 UNKNOWN을 0으로 만들거나 생성 함수 본문,
일반 points-to·weak alias·최종 링크 전체 복원을 새 sky 필수 목표로 추가하지 않는다.

## 공유할 것과 로컬에 남길 것

코드·시험·이 문서와 데모 스크립트·작은 검수 근거를 업로드 대상으로 준비했다.
새 `tests/test_config_kbuild.py`, `tests/test_config_kbuild_regressions.py`도 포함한다.
커널 소스·venv·대용량 JSON/SQLite·빌드 산출물·대형 원시 로그는 포함하지 않는다.

원시 근거는 담당자의 작업 공간 `codex_cli/` 아래 기존 각 단계 폴더와
`sky_weekly_handoff_20261027/`에 보존했다. 대형 색인 경로/해시는 그곳의 manifest에 있다.
이 로컬 자료를 팀원이 이미 받았다는 의미는 아니다. 저장소에 함께 넣는 검수 사본의
출처와 해시, 코드/시험 해시는 위 작은 JSON에서 확인할 수 있다. 업로드는 별도 요청 후 진행한다.
