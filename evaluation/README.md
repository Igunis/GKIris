# Evaluation Design and Validation Data

English | [한국어](#한국어)

This directory contains fixed evaluation inputs, manual-review records, and scripts that compare
GKIris output with evidence read independently from source code, configuration files, and build
artifacts.

## Directory layout

| Path | Contents |
| --- | --- |
| `data/cases/` | Development, pilot, and holdout case labels |
| `data/gold/` | Frozen expected results used for scoring |
| `data/snapshots/` | Source revisions and reviewed file hashes |
| `data/selections/` | Case-selection notes and sampling rationale |
| `data/manual_review/` | Source-first and blinded manual-review records |
| `checks/` | Standalone checks for saved full-kernel analyses |
| `tests/` | Regression tests and small synthetic fixtures |
| Top-level Python modules | Shared validation, projection, comparison, and performance tools |

## Purpose and evaluation unit

Analyzer output cannot serve as its own ground truth because missing candidates and incorrect
links would remain hidden. The evaluation data therefore records cases that were selected and
reviewed separately from the analyzer output.

The evaluation unit is `interface target × operation × ABI`. If the same handler is used by
different targets, each target is recorded as a separate case.

## Case selection

Source cases use GKI `common` commit
`00ed7c2479b4cbaa697060c41f683f2e3666edea`, with hashes for the reviewed files. Object names,
operations, handlers, and registration paths were fixed by reading the source before comparing
the analyzer output. Files in `data/selections/` record selection dates and reasons, while files
in `data/snapshots/` record the source HEAD and reviewed file hashes.

The three cases in `data/cases/pilot_cases.json` test the record format and are excluded from
independent performance totals.

On 2026-11-17, 45 development and holdout cases were fixed before comparison. The set covers nine
interface families: system calls; file and anonymous-file-descriptor operations; ioctl; block
devices; sockets; procfs and debugfs; sysfs and configfs; sysctl; and Netlink. Each family contains
at least five cases and one holdout case. A holdout case used to change a rule is retained for
regression testing but is not counted again as independent post-change performance.

## Judgment criteria

| Item | Required evidence | `UNKNOWN` condition |
| --- | --- | --- |
| Source candidate | File, line, and hash of the original declaration or creation call | The syntax is absent or the input snapshot differs |
| Handler | Link between an object's operation field and its function | An alias or macro link cannot be resolved |
| Build inclusion | Final `.config`, compilation command, or an artifact from the same build | Only a configuration fragment is available, or artifact provenance differs |
| Registration path | Creation or registration call and its source conditions | A call or condition remains unresolved |
| Runtime | Raw probe observation from the corresponding device | Device, build, or execution-principal evidence is missing |

`validate_cases.py` checks the case format, file hashes, and cited source lines. It does not prove
the semantic meaning of the cited source. `project_analysis.py` projects saved analyzer output onto
exact case locations. When a file hash differs or multiple candidates match, it reports `UNKNOWN`
instead of guessing. `compare.py` reports judgment coverage separately from agreement. Agreement
on these selected cases must not be interpreted as whole-kernel recall.

## Validation results

- In GKI 5.10 and Motorola 13 trees with final `.config` files, 20 manually reviewed samples
  matched the reported file and callback states in 20/20 cases. Four conditional registration
  paths were also confirmed in the source. Four unresolved registration paths were not scored as
  negative ground truth. The records are in
  [`config_status_audit.json`](data/manual_review/config_status_audit.json), and the check is
  implemented by `checks/check_status_audit.py`.
- Thirty literal `file_operations.unlocked_ioctl` definitions selected first from `drivers/` and
  `fs/` were found in both the saved and current Kbuild-based results in 30/30 cases. The initial
  set, which included an out-of-scope `arch/x86/` case, remains recorded separately at 19/20.
  See
  [`source_first_holdout_in_scope.json`](data/manual_review/source_first_holdout_in_scope.json) and
  `checks/check_source_first_holdout.py`.
- Twenty-four file-operation candidates selected first from analyzer output were reviewed against
  the original C initializers after their handlers and states were hidden. Object, field, and
  function links matched in 24/24 cases. The source records are
  [`output_first_blind_sheet.json`](data/manual_review/output_first_blind_sheet.json),
  [`output_first_source_review.json`](data/manual_review/output_first_source_review.json), and
  `checks/check_output_first_blind.py`.
- On 2026-12-04, four literal assignments from each of GKI 6.12, Motorola 13, OnePlus 11, and
  Xiaomi 14 were fixed source-first across `read`, `write`, `mmap`, and `unlocked_ioctl`. After
  fixing file hashes, object names, fields, functions, and lines, the saved analysis found each of
  the 16/16 cases exactly once. No rule was changed to fit this result. See
  [`expanded_source_holdout.json`](data/manual_review/expanded_source_holdout.json) and
  `checks/check_expanded_source_holdout.py`.
- In ten fixed GKI 6.1 build holdout cases, source, function, and build-inclusion judgments matched
  in 10/10 cases. Registration was initially judged and matched in 9/9 cases, with one case left
  unknown. After the block-device rule was changed using that case, all ten paths became
  judgeable, but the revised 10/10 result is not counted as independent holdout performance. The
  evidence is in `data/gold/holdout_build_gold_00ed7c_20261117.json` and
  `run_build_holdout.py`.
- `checks/check_compiled_selection.py` compares 2,868 real GKI 6.1 compilation commands with Kbuild
  classification. It fails if a compilation unit with a matching hash is classified as
  `EXCLUDED`.
- The small public-surface gold set contains three manually identified `/dev`, procfs, or debugfs
  paths and two `_IOR` or `_IOW` ioctl commands. File hashes and expected results are stored in
  `data/gold/public_surface_gold.json`; `tests/test_public_surface.py` performs the comparison.
- A separate GKI 6.12 case fixes five wrapper or helper ioctl commands for
  `surface_aggregator_cdev` and its `miscdevice.nodename` path. When the original source is
  available, `tests/test_real_public_surface.py` verifies both SHA-256 hashes before recomputing
  command argument flow and `/dev/surface/aggregator`. The record is
  [`gki16_surface_aggregator.json`](data/manual_review/gki16_surface_aggregator.json).
- `performance_gate.py` checks cold and warm index equivalence, full parser-cache hits on the warm
  run, in-memory and on-disk result equivalence, reuse of the auxiliary on-disk index, and an
  `unchanged` result on the second SQLite write. It also enforces a five-second ceiling for its
  small CI fixture. That ceiling is a regression guard, not a full-kernel performance claim.

These cases are purposefully selected samples. Results for literal file-operation fields do not
establish accuracy for other interface families. Runtime accuracy is not scored because no device
observations are included.

## Reproducing the checks

Run the following commands from the repository root. Source comparisons require a `common` tree
whose commit and file hashes match the fixed snapshot.

```sh
GKI_COMMON_ROOT=/absolute/path/to/common
.venv/bin/python -m evaluation.validate_cases --source "$GKI_COMMON_ROOT" \
  --snapshot evaluation/data/snapshots/source_snapshot_00ed7c_20261117.json \
  --cases evaluation/data/cases/development_cases.json
.venv/bin/python -m evaluation.checks.check_status_audit
.venv/bin/python -m evaluation.checks.check_source_first_holdout \
  --gold evaluation/data/manual_review/source_first_holdout_in_scope.json \
  --analysis gki12-5.10 output/board-analysis/gki12-default/analysis-kbuild-current.json \
  --analysis motorola13 output/board-analysis/motorola13-parrot/analysis-kbuild-current.json \
  --output output/independent-audit/source-first-in-scope-current.json
.venv/bin/python -m evaluation.checks.check_output_first_blind \
  --analysis gki12-5.10 output/board-analysis/gki12-default/analysis-kbuild-current.json \
  --analysis motorola13 output/board-analysis/motorola13-parrot/analysis-kbuild-current.json \
  --output output/independent-audit/output-first-blind-current.json
.venv/bin/python -m evaluation.checks.check_expanded_source_holdout \
  --gold evaluation/data/manual_review/expanded_source_holdout.json \
  --dataset gki16 /path/to/gki16 output/downloaded-eval/gki16-analysis.json \
  --dataset motorola13 /path/to/motorola13 output/board-analysis/motorola13/analysis.json \
  --dataset oneplus11 /path/to/oneplus11 output/board-analysis/oneplus11/analysis.json \
  --dataset xiaomi14 /path/to/xiaomi14 output/board-analysis/xiaomi14/analysis.json \
  --output output/independent-audit/expanded-source-holdout.json
.venv/bin/python -m evaluation.performance_gate \
  --output output/independent-audit/performance-gate.json
```

Run the build holdout comparison only when the source, analysis, and linkage evidence come from
the same build:

```sh
.venv/bin/python -m evaluation.run_build_holdout \
  --gold evaluation/data/gold/holdout_build_gold_00ed7c_20261117.json \
  --analysis output/verification-20261117/gki-analysis-full-ast-v2.json \
  --linkage output/verification-20261117/linkage-attested-full-v2.json \
  --syscall-link output/verification-20261117/syscall-link-full-v2.json \
  --source "$GKI_COMMON_ROOT" \
  --output-dir output/holdout-check
```

`ARTIFACTS_PROVIDED` alone is not sufficient evidence of build inclusion. System-call judgments
also require ELF slot evidence from `syscall-link` produced for the same analysis and build.

---

<a id="한국어"></a>

# 평가 설계와 검증 자료

[English](#evaluation-design-and-validation-data) | 한국어

이 디렉터리에는 고정된 평가 입력, 수작업 검토 기록, GKIris 결과를 소스 코드·설정 파일·
빌드 산출물에서 독립적으로 확인한 근거와 비교하는 스크립트가 있습니다.

## 디렉터리 구성

| 경로 | 내용 |
| --- | --- |
| `data/cases/` | 개발, 시험, 보류 사례의 라벨이 있습니다. |
| `data/gold/` | 채점에 사용하는 고정 정답이 있습니다. |
| `data/snapshots/` | 소스 리비전과 검토 파일 해시가 있습니다. |
| `data/selections/` | 사례 선정 기록과 표본 선정 근거가 있습니다. |
| `data/manual_review/` | 소스 우선 검토와 맹검 검토 기록이 있습니다. |
| `checks/` | 저장된 전체 커널 분석 결과를 검사하는 명령이 있습니다. |
| `tests/` | 평가 도구의 회귀 테스트와 작은 시험용 fixture가 있습니다. |
| 최상위 Python 모듈 | 검증, 투영, 비교, 성능 검사에 공통으로 사용하는 코드가 있습니다. |

## 목적과 평가 단위

분석 결과 자체를 정답으로 삼으면 후보 누락과 잘못된 연결을 확인할 수 없습니다. 따라서
분석 결과와 별도로 선정하고 검토한 사례를 평가 자료에 기록합니다.

평가 단위는 `인터페이스 대상 × 연산 × ABI`입니다. 같은 처리 함수를 여러 대상에서
사용하더라도 대상마다 별도 사례로 기록합니다.

## 사례 선정

소스 사례는 GKI `common` 커밋
`00ed7c2479b4cbaa697060c41f683f2e3666edea`를 기준으로 하며, 검토한 파일의 해시를 함께
저장합니다. 분석 결과와 비교하기 전에 소스에서 객체 이름, 연산, 처리 함수, 등록 경로를
읽어 고정합니다. `data/selections/`에는 선정 날짜와 이유가 있으며, `data/snapshots/`에는
소스 HEAD와 검토 파일의 해시가 있습니다.

`data/cases/pilot_cases.json`의 사례 세 건은 기록 형식을 시험하기 위한 자료이므로 독립
성능 집계에서 제외합니다.

2026-11-17에는 개발·보류 사례 45건을 비교 전에 고정했습니다. 시스템 콜, 파일·익명 파일
디스크립터 연산, ioctl, 블록 장치, 소켓, procfs·debugfs, sysfs·configfs, sysctl, Netlink의
아홉 계열에서 각각 최소 다섯 건과 보류 사례 한 건을 포함합니다. 규칙 수정에 사용한 보류
사례는 회귀 검사 자료로 유지하지만, 수정 후의 독립 성능으로 다시 계산하지 않습니다.

## 판정 기준

| 확인 항목 | 필요한 근거 | `UNKNOWN` 조건 |
| --- | --- | --- |
| 소스 후보 | 원본 선언 또는 생성 호출의 파일, 줄, 해시 | 해당 구문이 없거나 입력 스냅샷이 다릅니다. |
| 처리 함수 | 객체의 연산 필드와 함수 사이의 연결 | 별칭 또는 매크로 연결을 해석할 수 없습니다. |
| 빌드 포함 | 최종 `.config`, 컴파일 명령 또는 같은 빌드의 산출물 | 설정 조각만 있거나 산출물의 출처가 다릅니다. |
| 등록 경로 | 생성·등록 호출과 해당 소스 조건 | 호출 또는 조건을 해석하지 못했습니다. |
| 런타임 | 대응 기기에서 얻은 원본 프로브 관측 | 기기, 빌드 또는 실행 주체의 근거가 없습니다. |

`validate_cases.py`는 사례 형식, 파일 해시, 근거 줄을 검사합니다. 인용한 소스의 의미까지
증명하지는 않습니다. `project_analysis.py`는 저장된 분석 결과를 사례의 정확한 위치에
투영합니다. 파일 해시가 다르거나 여러 후보가 일치하면 추측하지 않고 `UNKNOWN`을
기록합니다. `compare.py`는 판정 가능 비율과 일치율을 구분하여 출력합니다. 선정된 사례의
일치율을 전체 커널의 재현율로 해석하면 안 됩니다.

## 검증 결과

- 최종 `.config`가 있는 GKI 5.10과 Motorola 13에서 수작업으로 검토한 표본 20건의 파일·
  콜백 상태가 20/20 일치했습니다. 조건부 등록 경로 네 건도 원본 소스에서 확인했습니다.
  등록 경로가 해결되지 않은 네 건은 음성 정답으로 채점하지 않았습니다. 기록은
  [`config_status_audit.json`](data/manual_review/config_status_audit.json)에 있으며,
  `checks/check_status_audit.py`로 검사할 수 있습니다.
- `drivers/`와 `fs/`에서 먼저 고른 리터럴 `file_operations.unlocked_ioctl` 정의 30건은
  저장된 결과와 현재 Kbuild 기반 결과에서 모두 30/30 발견됐습니다. 범위 밖인 `arch/x86/`
  사례를 포함했던 초기 표본은 19/20 결과로 별도 보존합니다.
  [`source_first_holdout_in_scope.json`](data/manual_review/source_first_holdout_in_scope.json)과
  `checks/check_source_first_holdout.py`를 참고해 주세요.
- 분석 결과에서 먼저 고른 파일 연산 후보 24건은 처리 함수와 상태를 가린 뒤 원본 C 초기화
  구문과 비교했습니다. 객체, 필드, 함수 연결이 24/24 일치했습니다. 원본 기록은
  [`output_first_blind_sheet.json`](data/manual_review/output_first_blind_sheet.json),
  [`output_first_source_review.json`](data/manual_review/output_first_source_review.json),
  `checks/check_output_first_blind.py`에 있습니다.
- 2026-12-04에는 GKI 6.12, Motorola 13, OnePlus 11, Xiaomi 14에서 `read`, `write`, `mmap`,
  `unlocked_ioctl` 리터럴 대입을 네 건씩 소스 우선으로 고정했습니다. 파일 해시, 객체 이름,
  필드, 함수, 줄을 고정한 뒤 저장된 분석 결과와 비교했으며 16/16 사례가 정확히 한 번씩
  발견됐습니다. 이 결과에 맞추어 규칙을 수정하지 않았습니다.
  [`expanded_source_holdout.json`](data/manual_review/expanded_source_holdout.json)과
  `checks/check_expanded_source_holdout.py`를 참고해 주세요.
- GKI 6.1의 고정 빌드 보류 사례 열 건에서는 소스, 함수, 빌드 포함 판정이 각각 10/10
  일치했습니다. 등록 경로는 처음에 아홉 건을 판정하여 9/9 일치했고, 한 건은 `UNKNOWN`으로
  남았습니다. 해당 블록 장치 사례를 사용해 규칙을 수정한 뒤 열 건 모두 판정할 수 있게
  되었지만, 수정 후 10/10 결과는 독립 보류 성능으로 계산하지 않습니다. 근거는
  `data/gold/holdout_build_gold_00ed7c_20261117.json`과 `run_build_holdout.py`에 있습니다.
- `checks/check_compiled_selection.py`는 실제 GKI 6.1 컴파일 명령 2,868건과 Kbuild 분류를
  비교합니다. 해시가 일치하는 컴파일 단위를 `EXCLUDED`로 분류하면 검사가 실패합니다.
- 공개 표면의 작은 정답 집합에는 사람이 먼저 확인한 `/dev`, procfs, debugfs 경로 세 개와
  `_IOR` 또는 `_IOW` ioctl 명령 두 개가 있습니다. 파일 해시와 기대 결과는
  `data/gold/public_surface_gold.json`에 있으며, `tests/test_public_surface.py`로 비교할 수
  있습니다.
- 별도 GKI 6.12 사례에는 `surface_aggregator_cdev`의 wrapper·helper ioctl 명령 다섯 개와
  `miscdevice.nodename` 경로가 있습니다. 원본 소스가 있으면
  `tests/test_real_public_surface.py`가 두 파일의 SHA-256을 확인한 뒤 명령 인자 흐름과
  `/dev/surface/aggregator`를 다시 계산합니다. 기록은
  [`gki16_surface_aggregator.json`](data/manual_review/gki16_surface_aggregator.json)에 있습니다.
- `performance_gate.py`는 냉간·온간 색인의 동일성, 온간 실행의 전체 파서 캐시 적중,
  메모리·디스크 결과의 동일성, 디스크 보조 색인의 재사용, 두 번째 SQLite 저장 결과의
  `unchanged` 상태를 검사합니다. 작은 CI fixture에는 5초 상한도 적용합니다. 이 상한은
  회귀 검사용이며 전체 커널 분석의 성능 수치가 아닙니다.

위 사례는 목적에 맞게 선정한 표본입니다. 리터럴 파일 연산 필드의 결과를 다른 인터페이스
계열의 정확도로 확대해 해석하면 안 됩니다. 기기 관측 자료가 없으므로 런타임 정확도는
채점하지 않습니다.

## 재실행

다음 명령은 저장소 루트에서 실행해 주세요. 소스 비교에는 고정 스냅샷과 커밋 및 파일
해시가 일치하는 `common` 트리가 필요합니다.

```sh
GKI_COMMON_ROOT=/absolute/path/to/common
.venv/bin/python -m evaluation.validate_cases --source "$GKI_COMMON_ROOT" \
  --snapshot evaluation/data/snapshots/source_snapshot_00ed7c_20261117.json \
  --cases evaluation/data/cases/development_cases.json
.venv/bin/python -m evaluation.checks.check_status_audit
.venv/bin/python -m evaluation.checks.check_source_first_holdout \
  --gold evaluation/data/manual_review/source_first_holdout_in_scope.json \
  --analysis gki12-5.10 output/board-analysis/gki12-default/analysis-kbuild-current.json \
  --analysis motorola13 output/board-analysis/motorola13-parrot/analysis-kbuild-current.json \
  --output output/independent-audit/source-first-in-scope-current.json
.venv/bin/python -m evaluation.checks.check_output_first_blind \
  --analysis gki12-5.10 output/board-analysis/gki12-default/analysis-kbuild-current.json \
  --analysis motorola13 output/board-analysis/motorola13-parrot/analysis-kbuild-current.json \
  --output output/independent-audit/output-first-blind-current.json
.venv/bin/python -m evaluation.checks.check_expanded_source_holdout \
  --gold evaluation/data/manual_review/expanded_source_holdout.json \
  --dataset gki16 /path/to/gki16 output/downloaded-eval/gki16-analysis.json \
  --dataset motorola13 /path/to/motorola13 output/board-analysis/motorola13/analysis.json \
  --dataset oneplus11 /path/to/oneplus11 output/board-analysis/oneplus11/analysis.json \
  --dataset xiaomi14 /path/to/xiaomi14 output/board-analysis/xiaomi14/analysis.json \
  --output output/independent-audit/expanded-source-holdout.json
.venv/bin/python -m evaluation.performance_gate \
  --output output/independent-audit/performance-gate.json
```

빌드 보류 사례는 소스, 분석 결과, 연결 근거가 모두 같은 빌드에서 나온 경우에만 다음과
같이 비교해 주세요.

```sh
.venv/bin/python -m evaluation.run_build_holdout \
  --gold evaluation/data/gold/holdout_build_gold_00ed7c_20261117.json \
  --analysis output/verification-20261117/gki-analysis-full-ast-v2.json \
  --linkage output/verification-20261117/linkage-attested-full-v2.json \
  --syscall-link output/verification-20261117/syscall-link-full-v2.json \
  --source "$GKI_COMMON_ROOT" \
  --output-dir output/holdout-check
```

`ARTIFACTS_PROVIDED` 상태만으로는 빌드 포함 근거가 충분하지 않습니다. 시스템 콜 판정에는
같은 분석 및 빌드에서 생성한 `syscall-link`의 ELF 슬롯 근거도 필요합니다.
