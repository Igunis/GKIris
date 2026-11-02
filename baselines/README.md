# 독립적인 텍스트 검색 기준선

`lexical.py`는 `gki_surface`를 import하지 않는다. C 파일에서 여러 인터페이스 계열의 `.field = handler` 텍스트를 찾아 근처 구조체 선언을 객체 이름으로 **추측**하는 B0 기준선이다. 타입과 등록 경로는 확인하지 않으므로 비관련 구조체의 같은 필드도 과검출할 수 있다. 이 결과는 인터페이스가 빌드·등록되거나 사용자 공간에서 접근 가능하다는 판정이 아니다.

```sh
cd /mnt/d/ssa_android_kernel/gki-surface-analyzer
python3 -m unittest baselines.test_lexical -v
python3 -m baselines.lexical --source ../environ/android-kernel-gki/common \
  --file fs/signalfd.c --file fs/proc/version.c \
  --file drivers/char/random.c --file drivers/char/mem.c \
  --output output/phase1/lexical-pilot.json
```

예상되는 한계: 비활성 `#if`도 읽고, Kbuild·설정·등록 경로를 평가하지 않는다. 매크로로 만들어지는 procfs 항목이나 함수 간 위임은 놓칠 수 있다. `object_guess`는 최근 구조체 선언을 기반으로 한 추측이며 정확한 객체 연결의 근거가 아니다. 따라서 비교 시 **지원 범위와 판단 불가량**을 함께 보고한다. BigMAC이나 Doom의 재구현이 아니라 이 프로젝트 내부의 단순 기준선이다.

첫 시험에서는 위 C 파일 4개에서 `signalfd_fops.read`와 `random_fops.unlocked_ioctl`의 텍스트 대입을 찾았고, `proc_create_single("version", ...)` 방식의 procfs 사례는 찾지 못했다. 이는 기준선의 동작 확인이지 정확도 평가가 아니다. 또한 앞의 두 건도 객체 생성·등록을 증명한 것은 아니다. 여러 계열을 같은 후보 범위에서 비교하도록 검색 필드를 확장했으므로 이전의 원시 검색 건수는 더 이상 비교 기준으로 쓰지 않는다.

## B1: 단순 설정 필터

`config_filter.py`는 B0 결과 중 `#ifdef CONFIG_X`, `#ifndef CONFIG_X`, 단일 `defined(CONFIG_X)`, `#if 0/1`이 **명백히 비활성**인 경우만 제외한다. `CONFIG_X=m`일 때 기본 매크로와 `CONFIG_X_MODULE`의 차이는 반영한다. `#if CONFIG_X` 같은 값 표현식, 복합 식이나 `.config`에 없는 기호는 `UNKNOWN`으로 유지한다. Kbuild, 컴파일 문맥, 실제 등록은 여전히 해석하지 않는다. `handler: NULL`은 `NULL_SLOT`으로 표기하며 호출 가능한 핸들러로 세지 않는다.

```sh
python3 -m unittest baselines.test_lexical baselines.test_config_filter -v
python3 -m baselines.config_filter --source tests/fixtures/mini \
  --config tests/fixtures/mini/final.config --file interfaces.c \
  --output output/phase1/simple-config-fixture.json
```

위 명령은 시험 fixture용이다. 실제 GKI 비교에는 touch가 검증한 **최종** `.config`를 받은 뒤 사용한다. B0와 B1의 입력·지원 범위를 동일하게 기록한 다음, 고정된 독립 사례집과 비교한다.

## 수작업 사례에 대한 개발용 비교

`project_cases.py`는 B0/B1의 텍스트 일치를 사례의 정확한 경로·연산·핸들러·
객체 이름에 맞춰 투영한다. 빌드와 등록 경로는 어느 기준선도 증명하지 못하므로
항상 `UNKNOWN`으로 남긴다. 먼저 `evaluation/validate_cases.py`로 소스
스냅샷을 확인한다.

```sh
PYTHONPATH=src ../.venv/bin/python -m baselines.project_cases \
  --baseline output/phase1/lexical-pilot.json \
  --cases evaluation/pilot_cases.json \
  --source ../environ/android-kernel-gki/common \
  --snapshot evaluation/source_snapshot.json \
  --output output/phase1/lexical-pilot-predictions.json
PYTHONPATH=src ../.venv/bin/python -m evaluation.compare \
  --cases evaluation/pilot_cases.json \
  --predictions output/phase1/lexical-pilot-predictions.json \
  --split pilot --output output/phase1/lexical-pilot-comparison.json
```

개발용 3건에서는 B0가 필드 대입 방식 2건을 찾고 `proc_create_single` 매크로
방식 1건을 놓쳤다. 표본이 작고 개발에 사용한 사례라 성능 수치로 발표하지 않는다.
검색 필드를 계열 전체로 넓힌 B0 v2는 개발용 GKI 10건 가운데 필드 초기화
방식 6건을 찾았지만, 시스템 콜 테이블 2건과 procfs·sysfs 생성 매크로 2건은
찾지 못했다. 빌드·등록 판정은 10건 모두 보류다. 이 수치는 의도적으로 선정한 작은 개발 표본의
기능 확인일 뿐 최종 정확도가 아니다.
