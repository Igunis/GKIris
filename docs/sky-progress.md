# sky 진행 기록 — S1/S2 검증과 C17 수정

기록일: 2026-10-19. S1/S2의 실행·보존 기록과 C17 독립 검수에 근거한 요약이다.
이번 공유 범위는 `source.py`의 C17 수정, 새 회귀 시험, 이 문서다.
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

23개 표본의 판정은 확인된 누락 3건(C15/C17/C18), 미지원·추가 확인 필요 13건,
관련 패턴 없음 4건, 정상 대조군 3건이다. **전체 커널의 누락이 3개라는 뜻이 아니며
3/23을 전체 누락률로 사용할 수 없다.**

- C15: `CPUREGS_ATTR_RO`가 만드는 객체와 show 연결 누락. 아직 미수정.
- C17: 기존 `v9fs_attr_cache` 객체와 `caches_show` 함수는 있으나 show 연결 누락.
  아래 수정·검수 범위에서 해결했다.
- C18: `DEFINE_DEBUGFS_ATTRIBUTE`가 만드는 객체·연산 연결 누락. 아직 미수정.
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
이 업로드에서는 시험 파일 Git mode만 일반 시험과 같은 `100644`로 정리한다.

## 재현 방법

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

# 전체 회귀: 기록 당시 64개 PASS, SKIP 0. 실제 출력의 실행 수/skip을 확인한다.
env PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 \
  GKI_COMMON_ROOT="$KERNEL" GKI_TEST_CLANG="$CLANG" \
  "$VENV_PY" -B -m unittest discover -s tests -v

# C17 새 회귀만: 기록 당시 6개 PASS.
env PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 GKI_COMMON_ROOT="$KERNEL" \
  "$VENV_PY" -B -m unittest discover -s tests -p test_source_coverage.py -v

# 수정 전 누락 재현: 별도 미사용 경로에 기준 코드를 준비하고 같은 새 시험으로 검사한다.
# 예상: PASS 2, FAIL 4, ERROR/SKIP 0, 종료 1. 현재 작업 복사본은 되돌리지 않는다.
BASELINE_DIR='/absolute/path/to/new/baseline-worktree'
git worktree add --detach "$BASELINE_DIR" 376665d4387a49b6c187811d8eede74ad554d2f1
env PYTHONPATH="$BASELINE_DIR/src" PYTHONDONTWRITEBYTECODE=1 GKI_COMMON_ROOT="$KERNEL" \
  "$VENV_PY" -B -m unittest discover -s tests -p test_source_coverage.py -v
```

venv Python은 위 버전의 의존성을 사용해야 한다. 커널 경로나 Clang이 없으면 skip/error를
실제 성공과 구분한다. 새로운 재현 명령 예시는 이번 업로드 중 다시 실행한 결과가 아니다.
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

남은 범위는 C15/C18 수정, 미지원 계열 추가 검증, S3 설정/Kbuild 작업,
최종 설정 기반 전체 분석, native/compat syscall 테이블 inventory, 실제 커널 Clang 검증이다.
수정 후 전체 색인 비교는 아직 수행하지 않았으며 별도 산출물로 진행해야 한다.
팀 로컬 수정 13개의 확보·대조와 실제 빌드·등록·호출·접근 성공도 미확인이다.
커널 소스·venv·대용량 JSON·SQLite·로컬 실행 로그는 이번 공유에 포함하지 않는다.
