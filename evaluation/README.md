# 독립 수작업 평가 자료

이 디렉터리는 `gki_surface` 분석 결과를 정답으로 사용하지 않고, 고정한 GKI 원본 소스와 빌드 입력을 사람이 직접 확인한 기록을 보관한다. `pilot_cases.json`의 세 건은 기록 형식을 시험하기 위한 **개발용 예시**이며 최종 정확도 계산에 넣지 않는다.

## 작업 단위와 판정 축

한 사례는 `인터페이스 대상 × 연산 × ABI` 연결이다. 같은 핸들러가 다른 대상에서 사용되면 별도 사례로 남긴다. ioctl 명령 값·인자 의미나 앱의 실제 접근 권한은 기록 범위 밖이다.

각 사례에 다음을 분리해 기록한다.

| 축 | 기록 방법 |
|---|---|
| 소스 후보 | 객체와 연산 필드 또는 생성 호출이 실제 소스에 있는지 |
| 핸들러 연결 | 객체→필드→함수 연결을 보여주는 원본 소스 위치 |
| 빌드 포함 | 검증된 최종 `.config`·컴파일 명령·산출물이 오기 전에는 `PENDING_VERIFIED_BUILD` |
| 등록·생성 경로 | 소스상 경로와 그 경로의 조건. 발견한 경로를 실제 성공으로 표현하지 않음 |
| 실행 조건 | initcall, 모듈 로드, 장치 생성, 마운트, 유효한 입력 등 남은 조건 |
| 미확인 | 증거가 부족한 축을 추측해 채우지 않고 이유와 함께 보류 |

각 `source_snapshot*.json`은 소스 HEAD와 검토 파일 해시를 기록한다. HEAD만으로 동일한 입력이라고 간주하지 않는다. 현재 독립 평가 표본은 깨끗한 `android14-6.1 common`의 `00ed7c2479b4cbaa697060c41f683f2e3666edea`에 고정했다. 원래 사례집의 스냅샷은 현재 소스와 별도로 보존한다.

## 독립성·표본 선정 절차

1. 분석기 JSON, 현재 회귀 시험의 기대값, touch·sky의 후보 판정을 보지 않고 **원본 소스**에서 사례를 고른다. `pilot_cases.json`은 이미 개발 중 살펴본 예시이므로 평가 표본에서 제외한다.
2. 시스템 콜, 파일·문자 장치·익명 FD, ioctl, 블록 장치, 소켓, procfs·debugfs, sysfs·configfs, sysctl, Netlink의 9개 계열에서 최소 5건씩 선정한다. 정상 연결만이 아니라 설정상 제외·조건부·미확인 사례도 포함한다.
3. 계열별 최소 1건은 보류 표본으로 지정하고, 구현이 고정되기 전에는 그 라벨을 개발에 사용하지 않는다. 선정 기준·라벨·소스 근거를 비교 실행 전에 커밋으로 고정한다.
4. touch의 빌드 결과가 오면 동일한 소스 상태와 설정인지 먼저 확인한다. 일치하지 않으면 기존 라벨을 임의로 수정하지 않고 별도 스냅샷으로 다룬다.
5. 개발에 사용한 사례와 최종 보류 사례의 결과를 구분한다. 표본에서 계산한 정확도·판단 가능 비율을 전체 커널 재현율이라고 주장하지 않는다.

## 현재 파일

- `source_snapshot.json`: 이번 수작업 검토의 소스 HEAD와 검토 파일 SHA-256.
- `pilot_cases.json`: procfs, 익명 FD, 문자 장치의 첫 개발용 사례 3건. 빌드·실기기 결과는 아직 확인하지 않음.
- `development_cases.json`: 소스에서 독립적으로 검토한 Binder ioctl, eventfd, 블록 VFS,
  소켓, procfs, sysfs, sysctl, Netlink 및 ARM64 native/AArch32 compat 시스템 콜
  10건. 계획한 9개 계열 모두 최소 1건씩 있지만 최종 보류 표본은 아님.
- `validate_cases.py`: 소스 파일 해시, 사례 필수 필드, 근거 파일·줄 번호를 확인. 근거의 **의미**가 옳다는 증명은 아님.
- `project_analysis.py`: 대용량 분석 JSON을 스트리밍하며 `analysis_locator`와 정확히 일치하는 항목을 사례별 예측으로 바꿈. 검토 스냅샷과 분석 항목의 소스 파일 해시가 다르거나 없으면 판단을 보류함.
- `compare.py`: 미확인·판단 보류를 따로 집계하고, 사례 표본의 판정 정확도와 판단 가능 비율을 분리함.
- `coverage.py`: 계획한 9개 계열의 사례 수와 보류 표본 최소 수를 검사하되 전 커널 재현율로 해석하지 않음.
- `known_gaps.md`: 개발용 사례에서 드러난 분석기 연결 누락과 오연결 방지 조건.
- `holdout_build_gold_00ed7c_20261117.json`: 현재 GKI 빌드의 독립 보류 표본 10건에 대해 원본 `.config`·컴파일 명령·Kbuild·`System.map`을 검토한 빌드 포함 근거. compat `openat2`는 전처리 출력과 ELF 테이블 슬롯도 대조함. 기존 `PENDING_VERIFIED_BUILD` 소스 라벨은 수정하지 않음.
- `run_build_holdout.py`·`compare_build_gold.py`: 고정된 빌드 근거와 분석 출력의 해시를 대조하고 9계열 보류 표본을 다시 투영·채점함.

현재 작업 공간에서의 형식·스냅샷 확인 예시:

```sh
python3 evaluation/validate_cases.py --source ../environ/android-kernel-gki/common
```

2026-11-17에는 `development_cases.json` 및 `additional_cases_00ed7c_20261117.json`,
`development_*_00ed7c_20261117.json`, `holdout_batch*_00ed7c_20261117.json`의
독립 사례 45건을 비교 전에 커밋으로 고정했다. 9개 계열 모두 최소 5건과
holdout 1건을 충족한다. `pilot_cases.json` 3건은 여기에 포함하지 않는다.
정상·설정 제외·조건부 경로의 판정 가능 비율은 별도로 집계한다.

기존 블록 VFS holdout 1건은 2026-11-17에 분석기 경로 수정의 근거로 사용했으므로
후속 독립 holdout 집계에서 제외한다. `holdout_block_refresh_00ed7c_20261117.json`의
device mapper 블록 2건과 대응 스냅샷은 분석 결과를 보기 전에 작성·검증하고
`output/verification-20261117/holdout-block-refresh-freeze.json`에 파일 해시를 기록했다.
탐색 비교 뒤 라벨 바이트가 그대로임을 확인하고 `ad62dbe`로 별도 커밋했으며
커밋 뒤 비교를 다시 실행해 결과가 같음을 확인했다. 현재 비교에서는
나머지 원래 holdout 8건과 새 블록 2건을 구분해 집계한다.

```sh
PYTHONPATH=src ../.venv/bin/python -m evaluation.coverage \
  --cases evaluation/pilot_cases.json \
  --cases evaluation/development_cases.json \
  --output output/phase1/review-coverage.json
```

## 비교 실행

각 사례의 `analysis_locator`는 분석 결과의 소스 경로·연산·핸들러와, 필요한
경우 객체 이름을 정확히 지정한다. 일치 항목이 없으면 기준선/분석기의
`NOT_FOUND`이지 소스 부재 증명이 아니다. 중복으로 일치하면 `UNKNOWN`으로
보류한다. 시스템 콜은 별도로 ABI·번호·테이블 핸들러 표현식으로 찾으며,
테이블 엔트리 발견을 최종 구현 확인으로 승격하지 않는다. 아래 명령의
`pilot` 결과는 도구 동작 시험이며 최종 성능 수치가 아니다.
투영 시 검토 스냅샷과 분석 결과의 소스 루트 및 사례별 위치 파일 SHA-256을
대조한다. 해시가 다르거나 이전 형식의 분석 결과에 해시가 없으면 네 판정 축을
`UNKNOWN`으로 둔다. 색인 이후 소스가 바뀌어 `SOURCE_SNAPSHOT_MISMATCH`가 된
인터페이스도 오래된 등록 경로를 긍정 근거로 사용하지 않는다. 이 검사는
사례 위치 파일에 한정되며 관련된 모든 헤더·빌드 입력의 동일성을 대신하지 않는다.

```sh
PYTHONPATH=src ../.venv/bin/python -m evaluation.project_analysis \
  --analysis output/phase1/analysis.json --cases evaluation/pilot_cases.json \
  --source ../environ/android-kernel-gki/common \
  --snapshot evaluation/source_snapshot.json \
  --output output/phase1/analyzer-pilot-predictions.json
PYTHONPATH=src ../.venv/bin/python -m evaluation.compare \
  --cases evaluation/pilot_cases.json \
  --predictions output/phase1/analyzer-pilot-predictions.json \
  --split pilot --output output/phase1/analyzer-pilot-comparison.json
```

현재 GKI의 대표 AST 분석 결과와 비교 자료는
[`docs/local-verification-20261117.md`](../docs/local-verification-20261117.md)에 기록한다.
`ARTIFACTS_PROVIDED`는 산출물 파일의 존재만 가리킨다. 별도 빌드 실행 기록과
입력·산출물 해시가 일치하는 `inventory-link --build-evidence` 결과를
`project_analysis --linkage`로 지정하면, 컴파일 단위와 유일한 `System.map`
핸들러 심볼이 확인된 빌트인 사례만 빌드 포함을 판정한다. 시스템 콜은 같은
분석·빌드의 `--syscall-link` ELF 슬롯 근거가 필요하다. 하나라도 없으면
`UNKNOWN`으로 보류한다. 실제 기기 실행 결과는 이 도구에 입력되지 않는다.
비교 결과에는 전체 합계뿐 아니라 계열별 판단 가능 비율과 판정 정확도를 남긴다.

현재 GKI의 독립 빌드 보류 표본은 다음 명령으로 재실행한다. 원래 블록 VFS
사례는 수정에 사용했으므로 제외했고, compat `openat2`와 새 device mapper
2건을 포함한다. 빌드 근거 라벨은 결과 투영 전에 `89d29f5`까지 커밋했다.

```sh
taskset -c 1 nice -n 19 ionice -c 3 /tmp/gki-analyzer-venv/bin/python -m evaluation.run_build_holdout \
  --gold evaluation/holdout_build_gold_00ed7c_20261117.json \
  --analysis output/verification-20261117/gki-analysis-v6-representative.json \
  --linkage output/verification-20261117/linkage-attested-current.json \
  --syscall-link output/verification-20261117/syscall-link-current.json \
  --source ../android_gki_kernel/common \
  --output-dir output/verification-20261117
```

현재 보류 표본 10건에서 소스·핸들러·빌드 포함은 각각 10/10 일치했고,
등록 경로는 9건 판정·9건 일치·1건 보류다. 이는 그 표본과 해시가 일치한
빌드에만 적용된다. 런타임 축은 기기 근거가 없어 채점하지 않았다.
