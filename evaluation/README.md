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

`source_snapshot.json`은 소스 HEAD와 파일 해시를 기록한다. 전체 `common`에는 이미 로컬 변경 13개가 있으므로, HEAD만으로 동일한 입력이라고 간주하지 않는다. 최종 사례집에서는 검토한 파일의 해시도 보존한다.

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

현재 작업 공간에서의 형식·스냅샷 확인:

```sh
python3 evaluation/validate_cases.py --source ../environ/android-kernel-gki/common
```

다음 작업은 위 절차대로 계열별 정상·제외·조건부 사례를 더 채우고, 별도 보류
표본을 고정하는 것이다. 현재 10건은 개발 과정에서 확인할 수 있는 표본이며
최종 정확도 추정에는 사용하지 않는다.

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

현재 `analysis.json`은 아직 없으므로 분석기 비교는 빌드·색인 통합 뒤 수행한다.
`ARTIFACTS_PROVIDED`는 산출물 파일의 존재만 가리키며 입력들이 동일 빌드에서
나왔다는 검증이 아니다. 평가 도구는 별도 검증 절차가 갖춰질 때까지 빌드 축을
`UNKNOWN`으로 투영한다. 실제 기기 실행 결과는 이 도구에 입력되지 않는다.
비교 결과에는 전체 합계뿐 아니라 계열별 판단 가능 비율과 판정 정확도를 남긴다.
