# 작은 CLI 데모와 실제 소스 시험 재현

> 현재 안내(2026-10-29): 개인 완료 기준 검수 통과, 기존 전체 시험 145개 통과. [쉬운 제출 요약](sky-submission.md).
> 아래 92개·105개 시험 수와 후속 작업 문장은 각 날짜의 역사 기록이다. 현재 판정은 [기술 인계](sky-final-handoff.md)를 따른다.

WSL의 **프로젝트 루트**에서 실행한다. mini는 저장소에 포함한 시험용 커널 모형이다.
실제 GKI 전체 결과가 아니다. 새 UI·웹서버·커널 빌드·AST가 필요하지 않다.

## 1. Python과 출력 경로 선택

이미 고정 의존성을 설치한 가상환경의 Python을 사용한다. 이번 확인 환경은 Python 3.12.3,
tree-sitter 0.25.2, tree-sitter-c 0.24.1, ijson 3.4.0.post0이다.
가상환경이 없다면 기존 [설치 안내](phase1-analyzer.md#설치와-시험)에 따라 `pyproject.toml`의
의존성을 설치한다. 이번 묶음에서는 새 설치를 시험하지 않았다.

```bash
# 프로젝트 루트에서 두 경로를 자신의 환경에 맞게 지정한다.
PYTHON='/absolute/path/to/venv/bin/python'
OUT="$PWD/output/sky-demo-20261027"
env PYTHON="$PYTHON" OUT="$OUT" bash docs/sky-demo.sh
```

스크립트는 OUT이 이미 존재하면 종료 2로 거부한다. 새 경로를 선택하며 기존 결과를 지우지 않는다.
모든 공백 경로를 인용한다. `python -m gki_surface.cli`는 `gki-surface`의 동일 CLI 진입점이며,
스크립트가 이 저장소의 `src`를 `PYTHONPATH`로 지정해 다른 설치본을 가져오지 않는다.
실제 import 위치와 버전은 `logs/environment.stdout.log`에 남는다.

## 2. 실행하는 명령과 설정

[sky-demo.sh](sky-demo.sh)는 mini를 OUT/input에 복사하고 색인을 한 번 생성한다.
기준과 두 변형을 **같은 소스·같은 색인**에 적용한다. 두 변형은 각각 기준에서 한 줄만 바뀐다.

| 실행 | 기준과의 차이 | 관찰 대상 |
|---|---|---|
| base | 원래 final.config | CONFIG_DISABLED=n, CONFIG_EXTRA=n |
| file_on | CONFIG_DISABLED=y 한 줄 | disabled.c의 파일 선택 |
| callback_on | CONFIG_EXTRA=y 한 줄 | interfaces.c 안 compat_ioctl의 두 분기 |

CONFIG_DEMO/CONFIG_COMPAT/CONFIG_REGISTER=y와 나머지 설정은 유지한다. config.h는 변경하지 않는다.
`--config-kind final`은 **fixture의 완전 설정 가정**이며 없는 값은 n이다.
실제 커널 최종 `.config`나 빌드 성공을 뜻하지 않는다. 세 실행 모두 `BUILD_NOT_VERIFIED`다.

핵심 CLI 호출은 다음과 같다. 전체 기록은 스크립트가 자동으로 남긴다.

```bash
# 스크립트 안에서 실행하는 순서. 재현은 위의 스크립트 호출을 사용한다.
"$PYTHON" -B -m gki_surface.cli index --source "$OUT/input" --workers 1 --output "$OUT/index.json"
"$PYTHON" -B -m gki_surface.cli build-import --source "$OUT/input" \
  --config "$OUT/configs/base.config" --config-kind final --target sky-mini-demo --output "$OUT/base/build.json"
"$PYTHON" -B -m gki_surface.cli analyze --index "$OUT/index.json" --build "$OUT/base/build.json" --output "$OUT/base/analysis.json"
"$PYTHON" -B -m gki_surface.cli summary --analysis "$OUT/base/analysis.json"
"$PYTHON" -B -m gki_surface.cli explain --analysis "$OUT/base/analysis.json" --handler disabled_ioctl
"$PYTHON" -B -m gki_surface.cli report --analysis "$OUT/base/analysis.json" --output "$OUT/base/report.md"
```

file_on과 callback_on에도 build-import부터 report까지 실행한다. callback_on의 explain은
`--handler live_ioctl`을 사용하므로 같은 핸들러를 쓰는 다른 후보도 함께 출력될 수 있다.
대상은 object=`demo_fops`, operation=`compat_ioctl`로 구분한다.

## 3. 확인한 결과와 읽는 방법

2026-10-27 실행: CLI 16회 모두 종료 0. 환경 기록과 결과 검증도 종료 0.
각 설정에서 후보 **21개**, ID 중복/추가/삭제 없음.

| 대상 | base | 설정을 바꾼 결과 |
|---|---|---|
| disabled_ioctl의 binding | SOURCE_CANDIDATE | file_on에서도 동일 |
| disabled_ioctl의 파일 | EXCLUDED | file_on: SELECTED |
| disabled_ioctl의 등록 판정 | INTERFACE_EXCLUDED | file_on: CONDITIONAL |
| demo_fops.compat_ioctl = live_ioctl | EXCLUDED_BY_CONFIG | callback_on: SOURCE_CANDIDATE |
| demo_fops.compat_ioctl = NULL | NULL | callback_on: EXCLUDED_BY_CONFIG |

파일 선택과 콜백 분기는 다른 축이다. `interfaces.c`는 두 설정 모두 SELECTED다.
파일 변경 비교에서는 대상 외 20개, 분기 변경 비교에서는 대상 외 19개 후보의 전체 필드가 같았다.
CONDITIONAL은 정적 조건부 경로이며 실행·등록 성공이 아니다.

dispatch 그룹 수는 base/file_on/callback_on 순서로 17/17/18이었다.
file_on은 기존 연산 그룹에 후보가 더해질 수 있어 그룹 수가 꼭 증가하지 않는다.
그룹 수와 후보 수를 혼동하지 않는다. mini에는 실제 syscall ABI 테이블이 없어
`syscalls=0`이며 실제 GKI syscall이 0개라는 의미가 아니다.

먼저 `verification.json`의 PASS·대상 ID/상태·비대상 동일성을 보고,
각 설정 폴더의 `report.md`와 `analysis.json`을 읽는다.
`logs/*.stdout.log`, `*.stderr.log`, `*.exit.txt`가 원시 실행 결과다.
`*.command.sh`는 인용된 실제 명령, `*.argv.bin`은 NUL로 구분된 실제 인자이며 cwd도 기록한다.
검증 assertion 또는 CLI가 실패하면 스크립트가 0이 아닌 종료 코드로 멈춘다.
Git에 넣지 않는 상세 결과 대신 저장소에는 [실행 요약](evidence/sky-demo-20261027.json)을 함께 둔다.

## 4. 실제 common이 있을 때만 기존 14개 시험 실행

아래는 mini와 별도다. README 커밋 원본의 검증을 재현한다. **팀 로컬 수정 13개 미반영**이다.
팀의 수정본을 되돌리지 말고 원본용 별도 경로를 선택한다.

```bash
set -euo pipefail
PYTHON='/absolute/path/to/venv/bin/python'
COMMON='/absolute/path/to/readme-common-6612ef9d0b09'
REAL_OUT="$PWD/output/sky-real-tests-20261027"
test -d "$COMMON" || { printf 'common 없음: 실제 시험 미실행\n' >&2; exit 2; }
test ! -e "$REAL_OUT" || { printf '새 결과 경로를 선택하세요\n' >&2; exit 2; }
mkdir -p "$(dirname "$REAL_OUT")"
mkdir "$REAL_OUT"
git -C "$COMMON" rev-parse HEAD | tee "$REAL_OUT/head.txt"
test "$(cat "$REAL_OUT/head.txt")" = '6612ef9d0b09420469e261578372ab3cc9aa9cf1'
git -C "$COMMON" status --porcelain=v1 --untracked-files=all > "$REAL_OUT/status.txt"
test ! -s "$REAL_OUT/status.txt" || { printf '수정된 입력: 원본 재현과 구분해야 합니다\n' >&2; exit 2; }
env PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 GKI_COMMON_ROOT="$COMMON" \
  "$PYTHON" -B -m unittest discover -s tests -p test_real_source.py -v 2>&1 | tee "$REAL_OUT/tests.log"
grep -Eq '^Ran 14 tests in ' "$REAL_OUT/tests.log"
if grep -Eiq 'skipped|skip=' "$REAL_OUT/tests.log"; then
  printf '건너뛴 시험이 있습니다. 14개 통과로 보고하지 마세요.\n' >&2
  exit 2
fi
```

`GKI_COMMON_ROOT`는 이 시험 프로세스에만 지정한다. 실제 출력의 실행 14개와 skip 0을 확인한다.
입력이 없거나 시험이 skip되면 성공이 아니다. 최종 `.config`/compdb/전체 색인은 이 14개의
필수 조건이 아니다. 시험이 자체 fragment를 사용한다.

실제 표본에는 Binder misc/ioctl, eventfd 생성, socket/proto, block native/compat,
procfs show, Netlink, configfs, sysfs, sysctl, nvram 제외 및 uinput 모듈 경로가 있다.
최근 독립 검수의 전체 92개에는 이 14개와 **작은 Clang fixture 2개**가 포함됐고 모두 통과했다.
이번 주간 준비에서는 그 전체 시험이나 실제 14개를 재실행하지 않았다.
작은 Clang 시험은 `GKI_TEST_CLANG`과 Clang 17.0.2를 사용한 별도 시험이며,
Binder/eventfd/socket 실제 커널 TU 또는 전체 커널 AST 검증을 대신하지 않는다.

남은 계열·ABI 증거와 최종 전체 비교는 [중간 제출 요약](sky-handoff.md)의 후속 작업이다.

## S5 새 공유 환경 확인 (2026-10-27)

위 주간 준비 당시의 새 설치 미실행/92개 시험은 과거 기록이다. 이후 최신 독립 검수는
105 PASS / FAIL·ERROR·SKIP 0이며 S5에서는 해시로 재사용했다.
S5는 기존 venv와 별도로 ext4에 공유 트리·새 venv를 만들고 `pip install .`을 실제 수행했다.
설치본 import/코드 해시를 확인한 후 이 문서의 demo를 한 번 실행했다.
CLI 16회와 환경/검증 모두 종료 0, 세 설정 각 21개 후보의 전체 필드와 summary가 기존과 같았다.
[최종 인계](sky-final-handoff.md)에 실제 환경·대형 결과 위치·새 집계 명령을 기록했다.
공유 자료 준비와 실제 팀 전달은 구분하며, 전체 GKI 분석 완료 의미는 아니다.
