# Independent Baselines

English | [한국어](#한국어)

The baseline tools provide simpler comparison methods for GKIris. They intentionally avoid the
analyzer's type, registration-path, and build-evidence logic.

## B0: Lexical search

`lexical.py` does not import `gki_surface`. It scans C files for `.field = handler` assignments
from supported interface families and guesses the object name from a nearby structure declaration.

The result can include unrelated structures that use the same field name. A match does not prove
that the interface is selected by the build, registered, or accessible from user space.

```sh
python3 -m unittest baselines.test_lexical -v
python3 -m baselines.lexical --source /absolute/path/to/common \
  --file fs/signalfd.c --file fs/proc/version.c \
  --file drivers/char/random.c --file drivers/char/mem.c \
  --output output/phase1/lexical-pilot.json
```

Known limitations:

- Inactive preprocessor branches are still scanned.
- Kbuild, Kconfig, and registration paths are not evaluated.
- Procfs entries created by macros can be missed.
- Delegation across functions is not followed.
- `object_guess` is a heuristic, not object-linkage evidence.

In the four-file example, B0 finds the textual assignments for `signalfd_fops.read` and
`random_fops.unlocked_ioctl`, but misses the `proc_create_single("version", ...)` procfs case.
This demonstrates baseline behavior rather than overall accuracy.

## B1: Limited configuration filter

`config_filter.py` filters B0 matches only when a branch is clearly inactive under one of the
following forms:

- `#ifdef CONFIG_X`
- `#ifndef CONFIG_X`
- A single `defined(CONFIG_X)` expression
- `#if 0` or `#if 1`

The filter distinguishes the normal macro from `CONFIG_X_MODULE` when `CONFIG_X=m`. Value
expressions such as `#if CONFIG_X`, compound expressions, and symbols missing from `.config`
remain `UNKNOWN`. Kbuild, compilation context, and registration are still outside the baseline.
`handler: NULL` is recorded as `NULL_SLOT` and is not counted as a callable handler.

```sh
python3 -m unittest baselines.test_lexical baselines.test_config_filter -v
python3 -m baselines.config_filter --source tests/fixtures/mini \
  --config tests/fixtures/mini/final.config --file interfaces.c \
  --output output/phase1/simple-config-fixture.json
```

The command above uses the test fixture. Comparisons against a real GKI build must use the final
`.config` produced for that build. B0 and B1 must use the same input files and declared scope.

## Development-case projection

`project_cases.py` projects B0 and B1 matches onto the exact path, operation, handler, and object
name recorded in a case file. Build inclusion and registration remain `UNKNOWN` because neither
baseline can establish them. Validate the source snapshot before comparing predictions.

```sh
PYTHONPATH=src .venv/bin/python -m baselines.project_cases \
  --baseline output/phase1/lexical-pilot.json \
  --cases evaluation/data/cases/pilot_cases.json \
  --source /absolute/path/to/common \
  --snapshot evaluation/data/snapshots/source_snapshot.json \
  --output output/phase1/lexical-pilot-predictions.json
PYTHONPATH=src .venv/bin/python -m evaluation.compare \
  --cases evaluation/data/cases/pilot_cases.json \
  --predictions output/phase1/lexical-pilot-predictions.json \
  --split pilot --output output/phase1/lexical-pilot-comparison.json
```

In the three development cases, B0 finds two direct field assignments and misses one procfs macro
case. In the ten-family development set, B0 v2 finds six field-initializer cases but misses two
system-call table cases and two procfs or sysfs creation-macro cases. These small, intentionally
selected sets are functional checks, not estimates of whole-kernel accuracy.

---

<a id="한국어"></a>

# 독립 기준선

[English](#independent-baselines) | 한국어

기준선 도구는 GKIris와 비교할 수 있는 단순한 분석 방법을 제공합니다. 분석기의 타입,
등록 경로, 빌드 근거 처리는 의도적으로 사용하지 않습니다.

## B0: 문자열 검색

`lexical.py`는 `gki_surface`를 import하지 않습니다. C 파일에서 지원 인터페이스 계열의
`.field = handler` 대입을 찾고, 가까운 구조체 선언을 기준으로 객체 이름을 추측합니다.

같은 필드 이름을 사용하는 관련 없는 구조체가 결과에 포함될 수 있습니다. 검색 결과가
있더라도 빌드 선택, 인터페이스 등록, 사용자 공간 접근 가능성이 확인된 것은 아닙니다.

```sh
python3 -m unittest baselines.test_lexical -v
python3 -m baselines.lexical --source /absolute/path/to/common \
  --file fs/signalfd.c --file fs/proc/version.c \
  --file drivers/char/random.c --file drivers/char/mem.c \
  --output output/phase1/lexical-pilot.json
```

다음과 같은 제한이 있습니다.

- 비활성 전처리 분기도 검색합니다.
- Kbuild, Kconfig, 등록 경로를 평가하지 않습니다.
- 매크로로 생성된 procfs 항목을 놓칠 수 있습니다.
- 함수 사이의 위임 관계를 추적하지 않습니다.
- `object_guess`는 추측값이며 객체 연결 근거가 아닙니다.

위의 파일 네 개에서는 `signalfd_fops.read`와 `random_fops.unlocked_ioctl`의 텍스트
대입을 찾지만, `proc_create_single("version", ...)` 형식의 procfs 사례는 찾지 못합니다.
이 결과는 기준선의 동작 예시이며 전체 정확도를 의미하지 않습니다.

## B1: 제한된 설정 필터

`config_filter.py`는 다음 형식에서 분기가 명확하게 비활성인 경우에만 B0 결과를
제외합니다.

- `#ifdef CONFIG_X`
- `#ifndef CONFIG_X`
- 단일 `defined(CONFIG_X)` 표현식
- `#if 0` 또는 `#if 1`

`CONFIG_X=m`일 때는 기본 매크로와 `CONFIG_X_MODULE`을 구분합니다. `#if CONFIG_X` 같은
값 표현식, 복합 표현식, `.config`에 없는 기호는 `UNKNOWN`으로 유지합니다. Kbuild,
컴파일 문맥, 등록 경로는 처리하지 않습니다. `handler: NULL`은 `NULL_SLOT`으로 기록하며
호출 가능한 처리 함수로 세지 않습니다.

```sh
python3 -m unittest baselines.test_lexical baselines.test_config_filter -v
python3 -m baselines.config_filter --source tests/fixtures/mini \
  --config tests/fixtures/mini/final.config --file interfaces.c \
  --output output/phase1/simple-config-fixture.json
```

위 명령은 시험용 fixture를 사용합니다. 실제 GKI 빌드와 비교할 때는 해당 빌드에서 생성한
최종 `.config`를 사용해야 합니다. B0와 B1에는 같은 입력 파일과 분석 범위를 적용해야
합니다.

## 개발 사례 투영

`project_cases.py`는 B0와 B1의 검색 결과를 사례 파일에 기록된 경로, 연산, 처리 함수,
객체 이름에 맞춰 투영합니다. 두 기준선은 빌드 포함과 등록을 확인할 수 없으므로 해당
상태를 `UNKNOWN`으로 유지합니다. 비교하기 전에 소스 스냅샷을 검사해야 합니다.

```sh
PYTHONPATH=src .venv/bin/python -m baselines.project_cases \
  --baseline output/phase1/lexical-pilot.json \
  --cases evaluation/data/cases/pilot_cases.json \
  --source /absolute/path/to/common \
  --snapshot evaluation/data/snapshots/source_snapshot.json \
  --output output/phase1/lexical-pilot-predictions.json
PYTHONPATH=src .venv/bin/python -m evaluation.compare \
  --cases evaluation/data/cases/pilot_cases.json \
  --predictions output/phase1/lexical-pilot-predictions.json \
  --split pilot --output output/phase1/lexical-pilot-comparison.json
```

개발 사례 세 건에서는 직접 필드 대입 두 건을 찾고 procfs 매크로 사례 한 건을 놓칩니다.
인터페이스 계열 열 개를 포함한 개발 사례에서는 B0 v2가 필드 초기화 여섯 건을 찾지만,
시스템 콜 테이블 두 건과 procfs·sysfs 생성 매크로 두 건을 찾지 못합니다. 목적에 맞게
선정한 작은 사례이므로 전체 커널 정확도를 나타내는 수치로 사용하지 않습니다.
