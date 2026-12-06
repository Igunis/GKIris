# 평가 설계와 검증 자료

분석기의 미구현 개선 과제와 완료 조건은 [TODO](../TODO.md)에서 관리한다. 이 디렉터리는
현재 규칙의 평가 입력과 검사 코드만 보관한다.

## 문제와 목적

분석 결과 자체를 정답으로 삼으면 후보 누락과 잘못된 연결을 확인할 수 없다. 이 디렉터리에는 원본 소스·설정·빌드 산출물에서 사람이 따로 읽은 사례와, 저장된 분석 결과를 대조하는 코드를 둔다. 평가 단위는 `인터페이스 대상 × 연산 × ABI`다. 같은 처리 함수가 다른 대상에 쓰이면 별도 사례로 기록한다.

## 사례 선정

GKI `common`의 커밋 `00ed7c2479b4cbaa697060c41f683f2e3666edea`를 기준으로 파일 해시를 저장했다. 소스 사례는 분석 결과를 보기 전에 객체·연산·처리 함수·등록 경로를 읽어 고정했다. `selection_*.md`에는 선정 날짜와 이유, `source_snapshot*.json`에는 소스 HEAD와 검토 파일 해시가 있다. `pilot_cases.json` 세 건은 기록 형식을 시험한 개발 사례로, 독립 성능 집계에 넣지 않는다.

2026-11-17에 개발·보류 사례 45건을 비교 전에 고정했다. 시스템 콜, 파일·익명 FD, ioctl, 블록, 소켓, procfs·debugfs, sysfs·configfs, sysctl, Netlink의 9개 계열에서 각각 최소 5건과 보류 사례 1건을 포함한다. 이후 규칙 수정에 사용한 보류 사례는 수정 후 독립 성능으로 다시 세지 않는다. 원래 라벨은 보존하고 회귀 확인으로 분리한다.

## 판정 기준

| 확인 항목 | 근거 | 보류 조건 |
| --- | --- | --- |
| 소스 후보 | 원본 선언·생성 호출의 파일·줄·해시 | 해당 구문이 없거나 입력이 다름 |
| 처리 함수 | 객체의 필드와 함수 연결 | 별칭이나 매크로 연결을 확인하지 못함 |
| 빌드 포함 | 최종 `.config`, 컴파일 명령, 동일 빌드 산출물 | 설정 조각뿐이거나 빌드 출처가 불일치 |
| 등록 경로 | 소스의 생성·등록 호출과 조건 | 해석하지 못한 호출·조건이 남음 |
| 런타임 | 대응 기기의 원본 프로브 관측 | 기기·빌드·주체 근거가 없음 |

`validate_cases.py`는 사례 형식, 파일 해시와 근거 줄을 검사한다. 코드가 소스 근거의 의미까지 증명하지는 않는다. `project_analysis.py`는 저장된 분석을 사례의 정확한 위치에 투영한다. 파일 해시가 맞지 않거나 후보가 중복되면 추정하지 않고 `UNKNOWN`으로 둔다. `compare.py`는 판정 가능 비율과 일치율을 분리해 출력한다. 표본 일치율을 전 커널 재현율로 해석하지 않는다.

## 검증 결과

- 최종 `.config`가 있는 GKI 5.10과 Motorola 13에서 결과 상태별 비맹검 표본 20건의 파일·콜백 판정이 20/20 일치했다. 조건부 등록 경로 4건도 원본에서 확인했다. 등록 경로 미확인 4건은 음성 정답으로 채점하지 않았다. 표본은 [`config_status_audit.json`](manual_review/config_status_audit.json), 검사는 `check_status_audit.py`에 있다.
- `drivers/`, `fs/`의 리터럴 `file_operations.unlocked_ioctl` 정의를 소스에서 먼저 고른 30건은 저장된 결과와 새 Kbuild 결과에서 각각 30/30 발견됐다. 범위 밖 `arch/x86/`가 포함된 첫 표본은 19/20으로 별도 보존했다. [`source_first_holdout_in_scope.json`](manual_review/source_first_holdout_in_scope.json)과 `check_source_first_holdout.py`를 참조한다.
- 분석 결과에서 먼저 고른 파일 연산 후보 24건은 처리 함수와 상태를 가린 뒤 원본 C 초기화 구문으로 검토했다. 객체·필드·함수 연결 24/24가 일치했다. [`output_first_blind_sheet.json`](manual_review/output_first_blind_sheet.json), [`output_first_source_review.json`](manual_review/output_first_source_review.json), `check_output_first_blind.py`에 원본을 남겼다.
- 2026-12-04에는 기존 규칙 수정과 분리해 GKI 6.12, Motorola 13, OnePlus 11, Xiaomi 14에서 `read`·`write`·`mmap`·`unlocked_ioctl` 리터럴 대입을 소스 우선으로 4건씩 고정했다. 파일 해시와 객체·필드·함수·줄을 고정한 뒤 저장된 분석을 처음 대조했으며 16/16이 정확히 한 번 발견됐다. [`expanded_source_holdout.json`](manual_review/expanded_source_holdout.json)과 `check_expanded_source_holdout.py`를 사용한다. 이 결과에 맞춰 규칙을 수정하지 않았다.
- GKI 6.1의 고정 빌드 보류 표본 10건에서는 소스·함수·빌드 포함이 각각 10/10 일치했다. 등록 경로는 최초 9건 판정·9건 일치·1건 보류였다. 보류된 블록 사례를 수정에 사용한 뒤 10/10 경로가 판정됐으나, 개선 후 독립 보류 성능으로 계산하지 않는다. `holdout_build_gold_00ed7c_20261117.json`과 `run_build_holdout.py`에 빌드 근거가 있다.
- GKI 6.1의 실제 컴파일 명령 2,868건과 Kbuild 분류의 대조 결과는 [보고서](../REPORT.md)에 있다. `check_compiled_selection.py`는 해시가 맞는 컴파일 파일을 `EXCLUDED`로 분류하면 실패한다.
- 공개 경로와 ioctl 명령 형식은 고정한 작은 소스에서 사람이 먼저 읽은 `/dev`·procfs·debugfs 경로 3개와 `_IOR`·`_IOW` 명령 2개를 대조했다. 파일 해시와 정답은 `public_surface_gold.json`, 검사는 `test_public_surface.py`에 있다.
- GKI 6.12 `surface_aggregator_cdev`의 wrapper/helper ioctl 5개와 `miscdevice.nodename` 경로를 별도로 고정했다. 원본이 있는 환경에서는 `test_real_public_surface.py`가 두 파일의 SHA-256을 확인한 뒤 명령 인자 전달과 `/dev/surface/aggregator`를 다시 계산한다. 기록은 `manual_review/gki16_surface_aggregator.json`에 있다.
- `performance_gate.py`는 냉간·온간 색인의 동일성, 온간 파싱 전량 캐시 적중, 메모리·디스크 분석 결과의 동일성, 디스크 보조 색인 재사용, 동일 분석의 두 번째 SQLite 저장이 전부 `unchanged`인지와 작은 입력의 5초 상한을 검사한다. 이 시간 상한은 CI 퇴행 검사용이며 실제 커널 전체의 성능 수치가 아니다.

위 표본은 목적에 맞게 고른 사례다. 리터럴 파일 연산 필드의 검토 결과를 다른 인터페이스 계열의 정확도로 확대하지 않는다. 현재 실기기 근거가 없어 런타임 축은 채점하지 않았다.

## 재실행

저장소 루트에서 실행한다. 실제 소스 대조에는 고정 커밋과 파일 해시가 일치하는 `common` 트리를 지정해야 한다.

```sh
GKI_COMMON_ROOT=/absolute/path/to/common
.venv/bin/python -m evaluation.validate_cases --source "$GKI_COMMON_ROOT" \
  --snapshot evaluation/source_snapshot_00ed7c_20261117.json \
  --cases evaluation/development_cases.json
.venv/bin/python evaluation/check_status_audit.py
.venv/bin/python evaluation/check_source_first_holdout.py \
  --gold evaluation/manual_review/source_first_holdout_in_scope.json \
  --analysis gki12-5.10 output/board-analysis/gki12-default/analysis-kbuild-current.json \
  --analysis motorola13 output/board-analysis/motorola13-parrot/analysis-kbuild-current.json \
  --output output/independent-audit/source-first-in-scope-current.json
.venv/bin/python evaluation/check_output_first_blind.py \
  --analysis gki12-5.10 output/board-analysis/gki12-default/analysis-kbuild-current.json \
  --analysis motorola13 output/board-analysis/motorola13-parrot/analysis-kbuild-current.json \
  --output output/independent-audit/output-first-blind-current.json
.venv/bin/python evaluation/check_expanded_source_holdout.py \
  --gold evaluation/manual_review/expanded_source_holdout.json \
  --dataset gki16 /path/to/gki16 output/downloaded-eval/gki16-analysis.json \
  --dataset motorola13 /path/to/motorola13 output/board-analysis/motorola13/analysis.json \
  --dataset oneplus11 /path/to/oneplus11 output/board-analysis/oneplus11/analysis.json \
  --dataset xiaomi14 /path/to/xiaomi14 output/board-analysis/xiaomi14/analysis.json \
  --output output/independent-audit/expanded-source-holdout.json
.venv/bin/python -m evaluation.performance_gate \
  --output output/independent-audit/performance-gate.json
```

빌드 보류 표본은 동일 빌드의 소스·분석·링크 근거가 준비됐을 때 다음처럼 대조한다.

```sh
.venv/bin/python -m evaluation.run_build_holdout \
  --gold evaluation/holdout_build_gold_00ed7c_20261117.json \
  --analysis output/verification-20261117/gki-analysis-full-ast-v2.json \
  --linkage output/verification-20261117/linkage-attested-full-v2.json \
  --syscall-link output/verification-20261117/syscall-link-full-v2.json \
  --source "$GKI_COMMON_ROOT" \
  --output-dir output/holdout-check
```

빌드 산출물 연결 없이 `ARTIFACTS_PROVIDED`만 있는 경우에는 빌드 포함으로 채점하지 않는다. 시스템 콜은 동일 분석·빌드의 `syscall-link` ELF 슬롯 근거가 필요하다. 빌드·실행 경로의 자세한 증거 수준은 [보고서](../REPORT.md)를 따른다.
