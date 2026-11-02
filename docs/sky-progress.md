# sky 진행 기록 — S1/S2 검증과 C15/C17/C18 보완

현재 상태(2026-10-29): 물리 행 수정은 [독립 검수](evidence/physical-line-fix-review-20261029.txt)
`PASS_FOR_PHYSICAL_LINE_FIX_SCOPE`로 통과했다. 최신145PASS·전체색인·ABI 근거는
[현재 인계](sky-final-handoff.md)를 따른다. [개인 완료 기준 대조](sky-phase1-acceptance.md)는
충족27·증거 부족0·후속2·담당 밖1이며 [독립 검수](evidence/phase1-final-20261029/REVIEW.txt)를 통과했다.
[쉬운 제출 요약](sky-submission.md)을 준비했으며 커밋·push·팀 전달은 보류 중이다.
아래 날짜별 수치/대기 문장은 당시 이력이며 현재 미해결 상태와 구별한다.

갱신일: 2026-10-27. S1/S2, C17/C18/C15 및 세 수정 반영 전체 색인·비교는
독립 검수 통과다. S3 초기 제출은 10월26일 독립 검수에서 두 오류로 CHANGES_REQUIRED였다.
두 오류 수정·완료 기준별 증거 대조는 10월27일 독립 재검수에서
`PASS_FOR_SUBMITTED_FIX_SCOPE` 판정을 받았다. [검수 원문](evidence/s3-review-20261027.txt)과
[중간 제출 요약](sky-handoff.md), [작은 CLI 데모](sky-demo.md)를 저장소에서 확인할 수 있다.
sky HEAD는 `5535ba39d570fed05d0d5f7b635108a5f4cdba67`(C17)이며,
C18/C15를 보존한 로컬 작업 트리에 config.py/kbuild.py와 새 설정 시험을 보강했다.
이번에는 커밋·push하지 않았다.
**전체 GKI 분석 완료, 전체 누락률 측정 또는 실제 등록·접근 성공을 뜻하지 않는다.**

## 고정 입력과 검증 환경

- 수정 전 분석기: `376665d4387a49b6c187811d8eede74ad554d2f1`.
  원본 ZIP의 분석기 파일 28개가 이 커밋의 main/sky 내용과 일치했다.
- 커널: `6612ef9d0b09420469e261578372ab3cc9aa9cf1`, README 커밋 원본.
  `UPSTREAM_COMMIT_WITHOUT_TEAM_LOCAL_CHANGES`이며 **팀장님의 로컬 수정 13개는 미반영**이다.
  S2/C17 실행 전후 HEAD와 깨끗한 작업 트리를 확인했다. Pixel7 커널로 대체하지 않았다.
- WSL: 초기 S1/설정 실험은 Ubuntu-24.04, 실제 소스·Clang·C17은 Pixel7-Build.
  Python 3.12.3, tree-sitter 0.25.2, tree-sitter-c 0.24.1, ijson 3.4.0.post0.
  기존 격리 환경을 재사용하고 실제 import 경로를 기록했다.
- 작은 Clang 시험: Clang 17.0.2 (r487747c). Pixel7 툴체인만 사용했으며
  Pixel7 커널 소스나 실제 커널 전체 AST를 검증한 것은 아니다.

## 실행한 검증과 검수 결과

| 단계 | 실제 실행 결과 | 해석과 제한 |
|---|---|---|
| 초기 S1 기존 시험 | 58개 중 PASS 42, FAIL/ERROR 0, SKIP 16 | 실제 common 미확보로 14개, `GKI_TEST_CLANG` 미지정으로 2개 건너뜀. 58개 통과가 아님 |
| S1 mini | index → build-import → analyze → summary → explain → report 모두 종료 0; 후보 21개 | 정적 모델 결과이며 `BUILD_NOT_VERIFIED` |
| 별도 작은 Clang | 2개 PASS, FAIL/ERROR/SKIP 0 | 초기 건너뜀 중 2개를 별도로 확인. 당시 전체 58개를 다시 실행한 것은 아님 |
| `CONFIG_DISABLED` n/y | 후보 21개와 ID 유지, 대상 외 20개 전체 필드 동일 | disabled_ioctl 파일 선택 EXCLUDED→SELECTED, 등록 INTERFACE_EXCLUDED→CONDITIONAL. binding은 SOURCE_CANDIDATE 유지 |
| `CONFIG_EXTRA` n/y | 후보 21개와 두 분기 ID 유지, 대상 외 19개 전체 필드 동일 | 파일은 양쪽 SELECTED. live_ioctl 분기는 EXCLUDED_BY_CONFIG→SOURCE_CANDIDATE, NULL 분기는 NULL→EXCLUDED_BY_CONFIG |
| built-in/module | 후보 2개와 ID 유지, 예상한 모든 차이 확인 | FEATURE=m 고정, DEMO=y→m. IS_ENABLED는 양쪽 활성, IS_REACHABLE은 제외→활성. build.module false→true 및 MODULE_LOAD 조건 추가 |
| S2 README 실제 소스 | 기존 `test_real_source.py` 14개 PASS, FAIL/ERROR/SKIP 0 | 독립 검수 통과. 팀 로컬 수정 입력이나 전체 커널의 정확도 검증은 아님 |
| C17 수정 전 새 시험 | PASS 2, FAIL 4, ERROR/SKIP 0, 종료 1 | 네 실패 모두 기대 show 연결 대신 `fields=[]`인 assertion 실패 |
| C17 수정 후 동일 새 시험 | PASS 6, FAIL/ERROR/SKIP 0, 종료 0 | 기대값을 낮추거나 원본 시험을 바꾸지 않음 |
| C17 전체 회귀 | 기존 58 + 새 6 = **PASS 64**, FAIL/ERROR/SKIP 0, 종료 0 | 실제 소스 14개와 작은 Clang 2개 포함. 기존 58개는 수정본에서 한 번 실행 |
| C18 전체 회귀 | 기존 64 + 새 7 = **PASS 71**, FAIL/ERROR/SKIP 0 | 독립 검수 통과. 생성 open 본문·get/set 간접 호출은 미확인 |
| C15 전체 회귀 | 기존 71 + 새 7 = **PASS 78**, FAIL/ERROR/SKIP 0 | 독립 검수에서 78개도 재실행해 통과. 실제 소스 14개와 작은 Clang 2개 포함 |
| S3 초기 전체 회귀 | 기존 78 + 새 9 = **PASS 87**, FAIL/ERROR/SKIP 0 | 독립 재현됐으나 추가 반례 두 건으로 CHANGES_REQUIRED. 시험 통과와 기능 승인은 별도 |
| S3 검수 반영 후 | 기존 87 + 새 5 = **PASS 92**, FAIL/ERROR/SKIP 0 | 2026-10-27 독립 재실행도 92 PASS. 제출된 두 오류 보완 범위 통과 |

설정 실험은 각 실험에서 한 색인을 두 설정에 재사용하고 입력·결과를 보존했다.
저장 결과 검증은 정상 자료에서 종료 0, 메모리에서 한 필드를 변조한 자료에서
대상/필드를 표시하며 종료 1을 확인했다. 저장 파일은 변조하지 않았다.
SELECTED는 설정상 파일 선택, CONDITIONAL은 조건부 등록 경로이며 컴파일·등록 성공이 아니다.

## S2 전체 조사 기준선과 표본

수정 전 분석기로 Git 추적 파일 79,048개 중 현재 필터의 조사 대상 **61,721개**를
한 번 색인하고 범위 집계·23개 표본/22개 파일 검토를 완료했다. 독립 검수도 통과했다.

| 수치 | 단위 |
|---:|---|
| 402,370 | 객체 레코드; 지원 연산 테이블 밖의 구조체도 포함 |
| 21,715 | 지원 연산 필드 레코드; NULL 및 조건 분기 포함 |
| 304,022 | 함수 레코드 및 합성 함수; 전체 커널 고유 함수 수가 아님 |
| 6,191 | 지원 등록 API 호출 레코드; 등록 성공 횟수가 아님 |
| 544 | syscall 매크로 표현 레코드; native/compat 테이블 inventory가 아님 |
| 570 | syscall root 레코드; 위 544와 별도 단위이며 합산하지 않음 |
| 170,208 | 진단 레코드; 누락 수·취약점 수가 아님 |

구조체별 집계는 객체·연산 필드 수다. 관련 파일 수는 API·진단 reason별로 제공했다.
READ_ERROR/PARSE_ERROR가 0이어도 PARSED_WITH_ERRORS 파일 10,523개와 모델 한계가 남는다.
PARSED도 최종 진단 0개를 보장하지 않는다. 파일 파싱 상태를 정한 뒤 전역 레이아웃
진단이 추가될 수 있다. C15 통합 검수에서 PARSED인 a5xx_debugfs.c:84,
msm_debugfs.c:267–269, mtk_wed_debugfs.c:81의 POSITIONAL_LAYOUT_UNRESOLVED를 확인했다.

23개 표본의 판정은 확인된 누락 3건(C15/C17/C18), 미지원·추가 확인 필요 13건,
관련 패턴 없음 4건, 정상 대조군 3건이다. **전체 커널의 누락이 3개라는 뜻이 아니며
3/23을 전체 누락률로 사용할 수 없다.**

- C15: `CPUREGS_ATTR_RO`가 만드는 객체와 show 연결 누락. 제한된 보완으로 추출 확인, 독립 검수 통과.
- C17: 기존 `v9fs_attr_cache` 객체와 `caches_show` 함수는 있으나 show 연결 누락.
  아래 수정·검수 범위에서 해결했다.
- C18: `DEFINE_DEBUGFS_ATTRIBUTE`가 만드는 객체·연산 연결 누락. 직접 호출 지원 범위에서 수정·독립 검수 통과.
  get 콜백 `cma_debugfs_get`과 read 핸들러 `debugfs_attr_read`는 다르다.

S2 전체 색인/캐시는 **C17 수정 전 기준선**이며 수정 후 전체 결과로 표시하지 않는다.
기준 source_digest: `ad775a4318d24cfe0c23b53f9f9209e39255e143c358b6262bc3fa7bb6fef3e3`.
기준 extractor_digest: `a3b33f14798473078b32f3d800443d295dd323f78973d362764cf9ea9e212936`.
색인 SHA-256: `2f852cc1ffd94c7e79200bdc2226a1cf015a64432bc2e83844c4a8656bbcb6de`.
캐시 SHA-256: `c32c3f7342bc80a56685f9bf09ab6025e2ac54d8e5deca1896c3443e44d07a28`.
이 대용량 파일들은 로컬에 보존했으며 Git에 포함하지 않는다.

## C17 수정과 독립 검수

직접 초기화하는 스칼라 `struct kobj_attribute`에서 단일 식별자의
`__ATTR_RO(name)`을 `show=name_show`로 연결한다. 공백/여러 줄은 허용한다.
기존 객체에 필드·참조·macro 근거만 보강하며 ID·경로·조건·origin을 보존한다.
새 객체나 가짜 함수 본문은 생성하지 않는다. 실제 처리한 호출의 위치에 한해서만
`UNMODELED_INTERFACE_MACRO` 진단을 제거한다.

`fs/9p/v9fs.c:579`의 ID `80b39001b5d97179aefa6d22`는 유지됐다.
`fields=[]`에서 `show=caches_show`로 바뀌고 references와 macro가 보강됐으며
해당 진단 하나가 제거됐다. `CONFIG_9P_FSCACHE` 조건, 다른 4개 객체 및
나머지 모든 레코드는 동일했다. 이는 단일 실제 파일 파싱 전후 비교다.

새 시험 6개는 다른 이름의 작은 fixture, 조건/ID 보존, 여러 줄 및 함수 본문 부재,
직접 .show/.store/NULL, 비ASCII 앞부분과 같은 줄의 미처리 호출 진단,
부정 사례와 실제 v9fs 회귀를 포함한다.
다른 타입·포인터/배열·복합 인자·래퍼·사용자 재정의 매크로의 의미까지 지원하지 않는다.
공용 스키마와 기존 시험의 기대값은 변경하지 않았다.

작은 별도 캐시에서 수정 전 결과를 만든 뒤 수정본으로 재사용했을 때 새 연결이 나왔고,
캐시 없이 생성한 결과와 전체 dict가 같았다. 기존 무효화 로직으로 충분했다.
수정 후 extractor_digest: `e4618793e465b68ddd1e0468e2eebf058b5a7591b8e7ab096b6ab21c042e4b7c`.

2026-10-19 독립 검수는 위 지원 범위에서 통과했다. 검수자는 새 6개를 원본/수정본에
각각 실행하고 실제 파일 전후 결과를 재확인했다. 별도 다중 선언/#else 사례 및
index_tree → Analyzer.run 소비 단계도 확인했다. y/n/미지정 설정에서 후보 ID를
보존하고 미지정을 `GUARD_UNRESOLVED`로 남겼으며 실제 등록 성공으로 바꾸지 않았다.
전체 64개는 검수자가 재실행한 것이 아니라 CLI의 고유 시험 ID·로그·종료 코드를 대조했다.
독립 검수의 집계 검사 18개는 추가 분석기 시험 18개가 아니다.

검수된 파일 SHA-256:

- `src/gki_surface/source.py`: `3e0e69747a5a7270c8ed8e9064b9aad39694b57fc89426cc53547687e3664250`
- `tests/test_source_coverage.py`: `f7726b3acb8547750cdc4b682f07b1463c22f7ccda47503e7c93e836483764d4`

원본 29개를 포함한 이전 파일 503개와 C17 제출 산출물 80개의 해시 보존을 검수했다.
준비 단계 Git 오류와 결과 검증기의 Clang 개수 가정 오류는 로컬 이력에 남겼다.
후자는 정확한 두 Clang 시험 ID 검사로 고쳤으며 분석기나 시험 기대값을 바꾸지 않았다.
C17 업로드 때 시험 파일 Git mode를 일반 시험과 같은 `100644`로 정리했다.

## C18 보존과 C15 실행 결과

C18은 직접 `DEFINE_DEBUGFS_ATTRIBUTE` 호출에서 file_operations 객체와 open/release/
read/write/llseek 다섯 연산을 보존한다. owner는 메타데이터이며 여섯 번째 연산이 아니다.
`mm/cma_debug.c`에서 객체 5개·연산 25개가 추가됐고 get/set 원래 인자는 호출 기록에 남는다.
생성 open 본문과 get/set 간접 호출 경로는 모델링하지 않았다. SIGNED/XSIGNED, 래퍼,
사용자 재정의 및 지원 인자 규약 밖의 의미는 확정하지 않는다.

C15는 같은 파일의 선행·무조건·단일 `CPUREGS_ATTR_RO(_name, _field)` 정의 전체를
검토한 arm64 정의의 토큰과 대조한다. 일치하는 정의와 직접 호출에서만
`cpuregs_attr_<name>.show=<name>_show`를 만든다. 정의 없음/변경/중복/조건부/뒤쪽 정의,
관련 undef 및 로컬 __ATTR_RO 재정의는 추측하지 않는다. 일반 전처리기는 아니다.
정의 내부 주석이나 매개변수 표기 변경 등 검토 규약 밖의 형태도 미확인이다.

`arch/arm64/kernel/cpuinfo.c:277–279`의 midr_el1/revidr_el1/smidr_el1 세 객체와
show 연결이 추가됐다. C17+C18 시작 작업 트리와 비교해 기존 객체 12개와 함수·호출 등은
동일하고 해당 미지원 진단 3개만 제거됐다. 생성 show 함수의 본문은 추출하지 않았으며,
`if (info->reg_midr)`를 CONFIG 제외 조건으로 바꾸지 않았다.
작은 index→Analyzer 시험은 조건 제외/미지정과 HANDLER_TARGET_UNRESOLVED를 보존한다.
실제 v9fs.c와 cma_debug.c의 파싱 결과는 각 검수 통과 결과와 전체 동일하다.

수정 전 새 회귀 포함 20개는 PASS 14/FAIL 6, 수정 후 20개는 모두 PASS다.
최초 수정 후 새 fixture 행 번호를 한 줄 높게 쓴 시험 2개가 실패했으며,
fixture 실제 행을 독립 확인해 그 번호만 정정했다. 최초 시험·실패 로그를 보존했고,
정정한 동일 시험도 C18 기준에서 6개 실패함을 확인했다. 기존 13개 시험은 변경하지 않았다.
전체 78개 통과와 작은 캐시 무효화 확인은 `batch_c15_fullindex/A_DETAILS.txt` 및
`A_verification.json`, `suite.json`에 기록했다.

## 세 수정 반영 전체 색인

동일한 조사 대상 61,721개의 목록·해시·scope와 source_digest를 유지했다.
workers=2로 새 색인을 한 번 생성했으며 종료 0, 632.919초였다.
이 표의 왼쪽은 수정 전 S2, 오른쪽은 C15/C17/C18 누적 결과다.

| 단위 | S2 | 최종 | 차이 |
|---|---:|---:|---:|
| 객체 레코드 | 402,370 | 402,588 | +218 |
| 지원 연산 필드 | 21,715 | 22,869 | +1,154 |
| 함수 레코드 | 304,022 | 304,022 | 0 |
| syscall 매크로 표현 | 544 | 544 | 0 |
| syscall root | 570 | 570 | 0 |
| 지원 등록 API 호출 | 6,191 | 6,191 | 0 |
| 진단 레코드 | 170,208 | 169,914 | -294 |

중복 개수까지 보존하는 스트리밍 비교는 PASS였고 설명되지 않는 차이는 0개다.
C15 객체 3개/연산 3개, C18 객체 215개/연산 1,075개가 추가됐고,
C17은 기존 객체 76개에 show 연결 76개를 보강했다. 처리 위치의 매크로 진단
294개만 제거됐다. 기존 객체·필드·함수·호출의 설명되지 않는 손실은 없었다.
이번 실제 입력에서 새로 선별된 파일은 0개이며 파일 메타데이터 변경은 77개다.
기존 23개 표본의 C15/C17/C18을 새 색인에서 확인했고 나머지 20개는 모든 레코드가
같았다. 미지원/추가 확인 13개, 관련 패턴 없음 4개, 정상 대조군 3개 판정을 유지한다.
이 결과로 전체 누락률을 계산하거나 생성 함수 본문·간접 호출까지 해결했다고 보지 않는다.
2026-10-20 독립 검수는 전체 레코드 출현 개수와 입력 61,721개를 다시 대조하고,
변경 관련 소스 104개를 재파싱해 PASS 판정했다. 파일 메타데이터 변경 77개와
변경 관련 소스 파일 104개는 서로 다른 단위다.
저장소에 포함한 [검수 원문 사본](evidence/c15-fullindex-review.txt)과
[출처·SHA-256 요약](evidence/sky-review-20261027.json)을 확인할 수 있다.
원시 verification.json과 대형 비교 자료는 로컬 `codex_cli/batch_c15_fullindex_review/`에
보존했다. 이번 사본 준비가 GitHub 업로드 완료를 뜻하지는 않는다.

S2 원본 색인·캐시는 그대로 보존했다. 새 대용량 산출물의 로컬 ext4 경로:
`/home/sky/android-kernel/sky-source-after-c15-c17-c18-6612ef9d0b09/`.
`functions_latest.jsonl`, `syscalls_latest.jsonl`, `syscall_roots_latest.jsonl`은 각각
위의 서로 다른 레코드 단위다. syscall ABI 테이블 inventory나 고유 함수 목록이 아니다.
전체 비교 근거는 로컬 `batch_c15_fullindex/RESULT.txt`를 진입점으로 사용한다.
이 파일과 대용량 목록을 팀에 전달하거나 GitHub에 올렸다는 의미는 아니다.

10월 20일 전체 색인의 source_digest: `ad775a4318d24cfe0c23b53f9f9209e39255e143c358b6262bc3fa7bb6fef3e3`.
그 실행의 extractor_digest: `d49450c58d5ba36618ae8100b5baa25abbc4c8ecd4d61723f75d9452a2491474`.
source.py SHA-256: `afa85686714faa6b622ebf7094f769226824df7af713acc4637ba1d3ab0e2981`.
test_source_coverage.py SHA-256: `f291d0b498ce7a20085707b7b1f69e675831b0401a746d15be982c5946eff398`.
새 색인 SHA-256: `c3947e6569b235146b49da88122bb5554c2926f65782216b155e0efd69c45c59`.
새 캐시 SHA-256: `8518b0c6a4c1c26fe03adba877824ac1e0e053289f93e46c669c9100773bf57b`.

## 재현 방법

S3의 실제 argv·환경·입력·원시 로그·검증기와 제한 사항은 로컬
`codex_cli/batch_s3_config_kbuild/RESULT.txt`를 진입점으로 확인한다.
아래 공통 회귀 명령은 현재 92개를 실행한다. 과거 C17 단독 재현은 해당 클래스에 한정한다.

아래는 저장소 루트에서 실행하는 WSL bash 명령이다. 기존 고정 의존성 venv와
위 커밋의 깨끗한 커널 소스를 준비하고 실제 경로를 지정한다. 예시 경로의 공백은 인용한다.
새 설치·빌드·전체 색인은 필요하지 않다. 환경은 각 Python 프로세스에만 전달한다.

```bash
VENV_PY='/absolute/path/to/existing/venv/bin/python'
KERNEL='/home/sky/android-kernel/readme-common-6612ef9d0b09'
CLANG='/home/sky/android-kernel/pixel7/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang'
git -C "$KERNEL" rev-parse HEAD
git -C "$KERNEL" status --porcelain=v1 --untracked-files=all
"$CLANG" --version

# 전체 회귀: 현재 92개 PASS, SKIP 0. 실제 출력의 실행 수/skip을 확인한다.
env PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 \
  GKI_COMMON_ROOT="$KERNEL" GKI_TEST_CLANG="$CLANG" \
  "$VENV_PY" -B -m unittest discover -s tests -v

# C17 회귀만: 6개 PASS. 현재 파일 전체는 C17/C18/C15 20개다.
env PYTHONPATH="$PWD/src:$PWD/tests" PYTHONDONTWRITEBYTECODE=1 GKI_COMMON_ROOT="$KERNEL" \
  "$VENV_PY" -B -m unittest test_source_coverage.SourceCoverageTests -v

# 수정 전 누락 재현: 별도 미사용 경로에 기준 코드를 준비하고 같은 새 시험으로 검사한다.
# 예상: PASS 2, FAIL 4, ERROR/SKIP 0, 종료 1. 현재 작업 복사본은 되돌리지 않는다.
BASELINE_DIR='/absolute/path/to/new/baseline-worktree'
git worktree add --detach "$BASELINE_DIR" 376665d4387a49b6c187811d8eede74ad554d2f1
env PYTHONPATH="$BASELINE_DIR/src:$PWD/tests" PYTHONDONTWRITEBYTECODE=1 GKI_COMMON_ROOT="$KERNEL" \
  "$VENV_PY" -B -m unittest test_source_coverage.SourceCoverageTests -v
```

venv Python은 위 버전의 의존성을 사용해야 한다. 커널 경로나 Clang이 없으면 skip/error를
실제 성공과 구분한다. 위 예시는 재현 안내이며 실제 실행 명령·결과 기록과 구별한다.
과거 실행의 정확한 argv·환경·import 경로·원시 로그는 아래 로컬 근거에 보존돼 있다.

## 보존 근거와 남은 작업

아래 경로는 담당자의 작업 공간 `codex_cli/` 기준 로컬 근거이며 GitHub에 올라간 파일이 아니다.
이 문서만으로 팀원이 대용량 파일이나 원시 로그를 받았다고 보지 않는다.

- `S1_RESULT.txt`, `s1_clang/RESULT.txt`, `s1_config_disabled/validation/RESULT.txt`,
  `s1_config_extra/RESULT.txt`, `s1_module_context/RESULT.txt`.
- `s2_readme_tests/RESULT.txt`와 `s2_readme_tests_review/FEEDBACK.txt`.
- `s2_coverage_baseline/manifest.json`, `s2_coverage_review/FEEDBACK.txt`,
  `s2_coverage_followup/RESULT.txt`, `s2_coverage_followup_review/FEEDBACK.txt`.
- `s4_c17_fix/RESULT.txt`, `commands.jsonl`, `suite.json`, 실제 전후 파싱·캐시 비교와 해시 기록.
- `s4_c17_review/FEEDBACK.txt`, `verification.json` 및 독립 재현 로그.
- `s4_c18_fix/RESULT.txt`, `s4_c18_review/FEEDBACK.txt`.
- `batch_c15_fullindex/RESULT.txt`, `commands.jsonl`, `COMMANDS.txt`, `final_audit.json`.
- `batch_c15_fullindex_review/FEEDBACK.txt`, `verification.json`, `semantic_verification.json`.
- `batch_s3_config_kbuild/RESULT.txt`, 사전 기대표, 저장 결과 검증기, 실제 subset과 실행 로그.

sky의 남은 필수 증거는 부족한 계열의 실제 제외/미확인 사례,
native/compat ABI 목록 대조, 최종 코드 기준 전체 색인·집계 및 팀 제출 묶음이다.
생성 함수 본문·일반 간접 호출·범용 Make 해석은 명시적 한계이며 새 필수 목표로 추가하지 않는다.
최종 설정 기반 통합 분석과 touch의 실제 커널 빌드·Clang 검증은 별도 범위다.
팀 로컬 수정 13개의 확보·대조와 실제 빌드·등록·호출·접근 성공도 미확인이다.
커널 소스·venv·대용량 JSON·SQLite·로컬 실행 로그는 로컬에만 보존한다.

## S3 초기 설정/Kbuild 묶음 — 10월26일 독립 검수 CHANGES_REQUIRED

설정 판정표 128행, Kbuild 46개 기본 사례와 후속 경계 7개(총 53개),
실제 소스 6개 표본군의 21개 fragment를 확인했다. 이는 새 unittest 메서드 9개와
다른 단위다. 기존 78개를 포함한 전체 87개는 한 번 실행해 87 PASS, FAIL/ERROR/SKIP 0이었다.
같은 최종 새 시험 9개를 시작 스냅샷에 적용하면 5개 메서드에서 23개 assertion/subtest가
실패한다. 수정 전 누락·오류 재현이며 현재 코드의 실패가 아니다.

고정 kconfig.h를 복사한 작은 Clang -E 실험은 6개 y/m/n·built-in/module 조합의
60개 표현식을 대조했다. GNU make는 검토한 변수 대입과 no-op 목표만 있는 작은
fixture 5개로 재대입·append·y 우선순위를 확인했다. 실제 커널 Makefile을 빌드하지 않았다.

config.py는 주석 속 가짜 전처리 지시문을 무시하고, 파일 전체를 감싸는 선행 include
guard만 특수 처리한다. 기존 숫자 0/defined 및 fragment의 미지정 의미는 유지했다.
source.py, rules.py와 기존 C15/C17/C18 시험 20개는 그대로다.
Kbuild는 선택 경로와 built-in/module 가능성을 분리하며, 비활성 경로가 활성 문맥을
오염시키지 않게 했다. literal 재대입·공백 없는 연산자·obj-y 우선순위·composite의 -m
구성원·중첩 디렉터리를 보완했다. m 부모 아래 obj-y 파일은 모듈로 바꾸지 않으며,
obj-y 디렉터리 안의 obj-m 파일은 계속 탐색한다. 컴파일 옵션과 auxiliary 목표를
일반 객체의 composite 경로로 오인하지 않는다. GNU make 전체 해석기는 아니다.

실제 6파일 subset은 원래 source_root/파일 해시를 유지했고 파싱 결과로 파일 상태를
기록했다. 60개 후보 ID와 개수는 설정을 바꿔도 유지됐다. 파일 전체 제외와 콜백 제외,
MODULE_LOAD 필요 조건을 구별했다. C15 객체 3개·C18 객체 5개/연산 25개도 유지된다.
S3의 설정 비교 22쌍과 코드 전후 30쌍의 전체 중첩 차이를 보존했다.
저장 자료 검증은 종료 0, 메모리에서 direct-y의 module을 바꾼 경우 해당 사례/필드를
지목하며 종료 1이다. 저장 결과는 변조하지 않았다.

명확히 남는 한계: 실제 mm/Makefile의 $(mmu-y)/$(memory-hotplug-y) 등 비literal RHS와
루트 ARCH_CORE/ARCH_DRIVERS·SRCARCH 확장을 해석하지 않는다. CMA_DEBUGFS=n은
해당 전용 경로가 거짓이어도 대체 경로를 배제하지 못해 전체 파일 UNKNOWN이다.
uinput의 부모 제외 경계 입력과 cpuinfo의 상위 아키텍처 경로에도 UNKNOWN이 남는다.
Config는 Kconfig bool 유형을 입력받지 않으므로 fragment에서 없는 bool의 module 문맥을
거짓으로 확정하지 않는다. 이 점의 사전 기대 오류 한 항목은 원본과 정정본을 따로 보존했다.
이 한계들을 해결한 전체 S3/S4/S5 PASS라고 보고하지 않는다.

Config 변경으로 extractor_digest가 바뀌었다. 10월 20일 전체 색인과 캐시는 당시 코드의
고정 근거로 유지하며 digest를 고치지 않았다. 새 코드의 전체 재색인·회귀 비교는 다음 통합
단계에 필요하다. 이번에는 작은 fixture와 6파일 subset만 분석했으므로 전체 커널에서의
회귀 부재·최종 .config·Kbuild 유효성·컴파일/등록/접근 성공을 주장하지 않는다.

## S3 두 오류 수정과 1차 완료 기준 대조 — 제출 범위 독립 재검수 통과

검수 근거는 로컬 `codex_cli/batch_s3_config_kbuild_review/FEEDBACK.txt`다.
주석의 줄 연결 순서 때문에 활성 콜백을 제외한 회귀와, Kbuild include를 무시해
선택·모듈을 잘못 확정한 문제를 현재 미커밋 C15/C18/S3 상태 위에서 최소 수정했다.
공유 스키마·analysis.py·build.py·semantic.py·source.py 및 기존 시험은 바꾸지 않았다.

config.py는 backslash-newline을 먼저 연결하고 각 논리 행의 원래 물리 행 수를
유지한 뒤 주석과 조건을 처리한다. LF/CRLF의 활성 후보·ID·행·핸들러가 보존되고,
실제 #if 0 분기는 계속 제외된다. 일부 토큰/문자열 분할은 guard 함수만 검증했으며,
Tree-sitter 원시 바이트에서의 전체 객체 복원은 별도 한계로 남겼다.

Kbuild의 include/-include/sinclude는 실행하거나 포함 파일을 읽지 않는다.
영향받는 객체 목록은 UNKNOWN/module null로 남기고 지시문 위치·조건·경로식과
KBUILD_UNRESOLVED_INCLUDE 근거를 보존한다. 추가뿐 아니라 제거·모드 변경 가능성도
고려한다. 상위 경로에 불확실성을 전달하되 include 없는 형제와 기존 literal 사례는 유지한다.
누락·순환·외부/변수 경로도 같은 미해석 정책이다. GNU make 전체 해석기가 아니다.

최종 새 시험 5개를 시작 스냅샷에 적용하면 5개 메서드에서 21개 assertion/subtest가
실패하고 ERROR/SKIP는 0이다. 수정 후 같은 5개와 기존 87개를 합한 92개가 전부
PASS(31.019초)였다. 실제 common 14개와 작은 Clang 2개도 포함한다.
검수 fixture 3개의 작은 Clang -E/구문 검사와 5개 GNU make no-op oracle도 기록했다.
정상·제외 fixture 대조를 유지하며 검수 include 3개는 정확한 make 결과를 확정하지 않고
명시적인 미확인으로 바꿨다. 후보 원본은 모두 보존된다.

실제 여섯 파일·21개 fragment는 60개 후보 ID와 모든 분석 필드가 이전 검수 결과와
동일했다. 이 경로에서 우선하는 루트 Kbuild와 하위 Kbuild/Makefile에는 include가 없다.
루트 Makefile의 include를 근거로 모든 실제 결과를 일괄 UNKNOWN으로 바꾸지 않았다.
C15/C17/C18 결과와 native/compat 콜백·MODULE_LOAD 근거도 유지한다.
새 결과·명령·환경·원시 로그·작은 캐시 8개의 무효화/fresh 일치·저장 검증 정상0/
메모리 변조1은 `codex_cli/batch_s3_config_kbuild_fix/RESULT.txt`에서 찾을 수 있다.
초기 준비/보조 검증 스크립트의 실패·정정 이력도 보존했다.

`acceptance_matrix.csv`는 28개 기준에 기존/이번 근거를 연결한다. EVIDENCE_LINKED는
연결한 근거가 있다는 의미이며 독립 승인이나 완료율이 아니다. `GAPS.txt`에는 블록 장치,
socket/proto, configfs, sysctl, Netlink의 실제 제외/미확인 사례, 동적 대입의 이유별
실제 표본, ARM64 native/AArch32 compat ABI 목록 대조를 다음 묶음으로 권고했다.
이번 Analyzer.run 결과에는 ABI inventory가 없으며 CLI analyze가 이를 별도로 붙인다.
기존 syscall 표현 544개·root 570개를 ABI 테이블 entry 수로 해석하지 않는다.

계열 보완과 코드 안정 후 최종 전체 색인·집계·출현 개수 비교를 별도 수행한다.
이번에 이전 전수 색인/캐시를 갱신하거나 최신 결과로 재표기하지 않았다.
touch의 최종 빌드/compdb/AST는 OTHER_OWNER이며 현재 자료만으로 완료를 판단하지 않는다.
README 커밋 원본·팀 로컬 수정13개 미반영과 로컬 자료 공유 미확인 구분을 유지한다.
이번에 Git commit/push/PR/merge 및 외부 전송은 하지 않았다.

## 10월27일 독립 재검수와 이번 주 중간 제출 준비

독립 검수는 전체 92개 PASS/FAIL·ERROR·SKIP 0(약40.21초), 수정 전 동일 새5개에서
21개 assertion/subtest 실패, 실제6파일/21개 결과와 기존 반례8개의 전체 필드 일치를
재확인했다. Clang guard oracle16개, 보호1,740개/제출472개/프로젝트32개/커널 참조46개/
대형 산출물9개의 보존도 확인했다. 판정은 `PASS_FOR_SUBMITTED_FIX_SCOPE`다.
검수자의 CSV 앵커 처리 오류와 후속 정정 이력은 [검수 원문](evidence/s3-review-20261027.txt)에 있다.

이번 주 중간 제출은 최종 G09 인계와 분리한다. G02~G08, 최종 전체 색인·집계가
남아 있어도 검수된 현재 코드·시험·문서·작은 데모를 먼저 공유할 수 있다.
이번 준비에서는 분석기·기존 시험을 수정하거나 전체92개를 반복하지 않았다.
`docs/sky-demo.sh`로 기존 mini의 CLI16회와 환경/결과 검증을 새 폴더에서 실행했다.
세 설정 모두21개 후보, 파일 변경의 비대상20개/콜백 변경의 비대상19개 전체 필드 동일,
ID 보존을 확인했다. 이는 실제 common 전체 분석이 아닌 fixture 데모다.

공유용 검수 원문6개와 소형 JSON2개를 `docs/evidence/`에 두고 원본 SHA-256을 기록했다.
셸 재현과 검수 사본의 해시 유지를 위해 `.gitattributes`에 셸 및 `docs/evidence/`의 LF 규칙을 추가했다.
코드/시험·문서·작은 근거가 업로드 대상이며 원시 로그·커널·venv·대형 JSON/SQLite는
로컬에 보존한다. 실행 기록과 업로드 목록은 `codex_cli/sky_weekly_handoff_20261027/RESULT.txt`.
이 중간 제출 준비는 자체 확인이며, 커밋·push·팀 전달 완료를 뜻하지 않는다.

## S4 G02~G08 — 자체 검증 완료·독립 검수 대기 (2026-10-27)

직전 중간 제출본은 이후 `sky_weekly_handoff_review_20261027/FEEDBACK.txt`에서
PASS_FOR_INTERIM_HANDOFF를 받았다. 그 제출본의 코드·문서·작은 근거 43개는 이번
시작 스냅샷에 보존했으며, 당시 docs/evidence와 데모 결과의 의미를 바꾸지 않았다.
커밋·push·팀 수신 완료를 뜻하지 않는다.

이번에는 [S4 계열·ABI·동적 대입 근거](s4-remaining.md)와
[작은 검증 요약](evidence/s4-remaining-20261027.json)을 추가했다.
README 원본 커널(팀 로컬 수정 13개 미반영) 11개 C 파일·20개 fragment에서 후보
279개씩과 ID를 보존하고 모든 필드 차이를 검토했다. INET/NET=n에도 상위 Kbuild
변수 경로가 미해석되어 UNKNOWN이며, sysctl의 data=NULL과 handler/stub를 구분했다.
configfs의 직접 게이트는 USB_LIBCOMPOSITE다. 사전 예상 오류는 원본과 정정을 별도 보존했다.

syscalls.py의 multiline 선언 18개 누락과 알려진 ARM64 미정의 매크로 조건 판정을
최소 수정했다. native 327 선언/326 고유 번호, compat 448 선언/448 고유 번호다.
native 비제외 306개, compat y의 448개와 n의 0개는 실제 헤더 Clang 전처리와 일치했다.
compat 미지정은 reason으로 불확실성을 명시하며, 새 공용 상태값은 추가하지 않았다.
함수/매크로/root/ABI 선언은 다른 단위다. 부분 함수 연결은 최종 링크 검증이 아니다.

추가 시험 9개(작은 syscall 4개, 실제 계열 5개)를 포함한 전체 101개가
PASS, FAIL/ERROR/SKIP 0이었다. 기존 실제 14개와 작은 Clang 2개를 활성화했다.
새 CLI 데모는 기존 세 설정의 후보 전체 필드·summary와 일치했다.
저장 검증 종료 0/메모리 변조 종료 1을 확인했고, 실행·정정 이력도 남겼다.
원시 근거는 로컬 `codex_cli/batch_s4_remaining/RESULT.txt`와 같은 폴더의 manifest에 있다.

G02~G08은 이번 범위의 근거를 연결했으며 독립 승인 전이다. Kbuild 변수 확장,
C23 등록 매크로/함수 부분 입력, 동적 ops 복사의 구체 대상, ABI 활성 여부의 공용
상태 표현과 최종 링크는 한계/담당 경계로 남는다. analysis.py/model.py/build.py/
semantic.py는 수정하지 않았다. source/config/kbuild/rules도 직전 검수본 그대로다.
extractor_digest는 source/config/rules 기준이므로 이번 syscall 변경만으로 바뀌지 않는다.
현행 syscall 버전은 별도 파일 해시로 구분한다. G01/S5 최신 전체 색인·집계와
G09 최종 인계는 남으며, 전체 GKI 완료·빌드·전체 AST·커밋·push는 수행하지 않았다.

## S4 syscall F01/F02 보완 — 독립 재검수 대기 (2026-10-27)

`batch_s4_remaining_review/FEEDBACK.txt`의 판정은 CHANGES_REQUIRED였다.
기준 common의 전체 제출 수치와 계열 근거는 재현됐지만, 주석이 붙은 WANT 정의를
미정의로 오인하는 F01과 식별자 내부 줄 연결에 공백을 삽입하는 F02가 남아 있었다.
이번에는 syscalls.py와 기존 syscall 시험만 수정했으며 이전 미커밋 변경을 보존했다.

논리 행을 실제 순서대로 연결한 뒤 주석을 처리하고, 정의 여부와 숫자 치환식 해석을
분리했다. 물리 시작 행과 ID 정책, 정상 ARM64 native의 제외 21개를 유지한다.
새 4개 시험의 수정 전 실패 11건을 보존했고 수정 후 관련 8개 및 전체 105개가
PASS, FAIL/ERROR/SKIP 0이었다. 실제 커널 헤더 변형 4개와 정상 대조는
Clang 및 분석기 모두 동일한 native 306개로 확인됐다.

기준 common ABI 3개 결과는 각각 775개 선언·구현 후보를 포함한 전체 필드가 이전과
동일했다. 실제 헤더 oracle 4회와 기존 부분 색인 CLI 소비도 통과했다.
source/config/Kbuild/analysis 등과 기존 20개 계열 실험 입력·결과는 보존했으며 반복 생성하지 않았다.
공용 스키마·등록 의미·생산 Clang 호출·의존성 추가는 없다. 이전 검수 사본/데모/대형
산출물과 원본 커널도 보존했다. S3를 다시 시작하거나 S5 전체 색인을 진행하지 않았다.

[보완 설명](s4-remaining.md#f01f02-검수-보완--독립-재검수-대기)과
[새 근거](evidence/s4-fix-20261027.json)를 함께 읽는다. 원시 자료는 로컬
`codex_cli/batch_s4_remaining_fix/RESULT.txt`와 같은 폴더에 있다.
G07은 보완 자체 검증 후 독립 재검수 대기이며 G01/G09 및 다른 담당의 빌드/AST는 남는다.
기존 문서/JSON의 과거 버전을 새 결과로 덮어쓰지 않았고 커밋·push·외부 전송은 하지 않았다.

## S4 승인 및 S5 최신 전체 결과 — 독립 검수 대기 (2026-10-27)

S4 F01/F02는 [독립 검수](evidence/s4-fix-review-20261027.txt)에서 PASS_FOR_S4_FIX_SCOPE를 받았다.
위 CHANGES_REQUIRED/재검수 대기 문단은 당시 이력이며 현재 미해결 판정이 아니다.
최신 105 PASS 근거를 코드·입력 해시로 재사용했다. 이번에는 분석기·시험을 수정하지 않았다.
[최종 인계](sky-final-handoff.md)와 [S5 수치·해시](evidence/s5-final-20261027.json)를 기준으로 읽는다.
G01: 새 전체 색인 한 번, 전수 중복 보존 비교·구버전/신버전 소스 재계산과 최신 집계 자체 완료.
61,721 조사 파일, 객체 402,588, 지원 연산 필드 22,869. PARSED에 후속 layout 진단이 남을 수 있다.
775 ABI 선언과 전체 함수 후보 연결을 분리 확인했고 새 공유 환경 설치·데모·집계 재현도 확인했다.
G09: 인계 자료 준비 완료, 실제 업로드·팀 전달·수신 확인 미완료. S5 독립 검수를 기다린다.
README 원본이며 팀 로컬 수정 13개 미반영. 실제 빌드/전체 AST/등록·접근 성공은 별도다.


## S0~S5 재검토 오류 보완 — 자체 검증 완료, 독립 검수 대기 (2026-10-28)

위 S5 대기 표기는 당시 이력이다. 이후 S5 독립 검수는 입력·보존·전후 비교 범위에서 통과했다.
추가 재검토로 R-A01 주석/문자열 오탐, R-A02 signed/unsigned 계산, R-A03 식별자 토큰 오류가 확인됐다.
source.py/config.py 최소 수정 및 새17개를 포함한 전체122개가 PASS, FAIL/ERROR/SKIP0이다.
이번 실패/정정 및 중간 색인은 보존했고 최종 코드로 전체 색인·10종 전수 대조·ABI를 갱신했다.
정상 S4 20설정·작은 CLI 데모와 기존23표본, C15/C17/C18 연결을 확인했다.
현재 경로·수치·한계는 [최신 인계](sky-final-handoff.md)와 [근거](evidence/overall-fix-20261028.json)를 따른다.
원시 보고서는 로컬 codex_cli/batch_s0_s5_fix/RESULT.txt다. 이전105 PASS를 이번122개 실행으로 혼동하지 않는다.
팀13수정, 최종설정 전체분석, 실제 빌드/전체AST, R-B01 공용 버전계약, 실제 팀 전달은 남는다.
이번 결과는 독립 검수 전이며 커밋·push·PR·merge·외부 전송하지 않았다.


## 인수 주석 R-A01-F01 — 자체 검증 완료, 독립 재검수 대기 (2026-10-29)

직전 독립 검수는 기존 성과를 인정하고 인수 주석 추가 오류1건을 요구했다.
source.py의 토큰 경계·호출 위치별 진단을 보완하고 기존 코드는 보존했다.
첫 전수 비교에서 정상 숫자 이름 후보 손실을 확인해 결합 계약을 보완했고 실패 이력을 보존했다.
최종 전체122+새12=134PASS, 실패/오류/skip0. 실제 common 매크로 Clang 대조와 작은 CLI 데모 PASS.
최신 생성기로 새 전체 색인과 ABI를 만들고 직전 최종본과 비교했다.
직접 호출 audit에서는 st.c:4607의 구/신 공통 폼피드 물리 행 누락1건이 발견됐다.
FAIL을 보존했고 source/config 행 계약 보완을 후속 미완료로 남겼다. 전체 누락0건 주장은 하지 않는다.
[현재 인계](sky-final-handoff.md)와 [새 근거](evidence/argument-fix-20261029.json)를 따른다.
원본·기존 보고서·실패 이력은 유지하며, 팀13수정/최종설정 전체분석/빌드·전체AST·실기기·팀 전달은 남는다.
커밋·push·PR·merge·외부 전송은 하지 않았다. 이번 결과는 독립 재검수 전이다.


## 물리 행 OBS-PHYSICAL-LINE-01 — 독립 검수 통과 (2026-10-29)

위 인수 주석 묶음은 [직전 독립 검수](evidence/physical-line-fix-prior-review-20261029.txt)에서 통과했다.
이번에는 특수 공백으로 생긴 후보 누락·guard 오판을 source/config/syscalls에서 보완했다.
145PASS/FAIL·ERROR·SKIP0,18개 전처리·소비자 대조와21후보×3설정 데모 PASS.
실제 변경은 st.c 한 파일이다. 기존33개 레코드(대입11·호출11·함수9·객체2)는 guard만 교정됐고 기존 ID/행/byte offset/비guard 필드는 보존됐다. dev_attr_defined 객체1개/show 연산1개가 복구되어 파일 객체 수만1 증가했다. 진단·syscall·root·include·layout 및 다른 파일의 모든 레코드는 동일하다.
전체 입력61721개 동일, 직접호출4744개 대응 PASS, ABI775개 모든필드 동일.
현재 수치·해시·남은 범위는 [최신 인계](sky-final-handoff.md)와 [근거](evidence/physical-line-fix-20261029.json)를 따른다.
이전 실패 이력은 보존했다. 단독CR은 명시적 미지원이며 최종설정/빌드·전체AST/팀13수정/팀전달은 남는다.
물리 행 수정은 최신 독립 검수에서 승인됐다. 새 개인 기준 대조·문서 변경은 독립 검수 대기다.
이번에는 문서/근거 연결만 갱신했고 커밋·push·PR·merge·외부 전송은 하지 않았다.
