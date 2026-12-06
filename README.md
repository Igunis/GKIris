# GKIris

GKIris는 Android 커널 소스에서 사용자 공간 인터페이스 후보를 찾고 근거 수준을 구분하는
정적 분석기다. 시스템 콜과 파일·장치·procfs·sysfs·소켓·Netlink 등의 연산 객체를 읽고,
`read`·`write`·`mmap`·`ioctl` 처리 함수와 소스상의 등록 경로를 연결한다. 최종
`.config`가 있으면 Kbuild와 소스 조건을 함께 읽어 설정에서 제외된 후보를 구별한다.

결과에는 판단에 사용한 소스 위치와 보류 이유가 남는다. `SELECTED`는 설정상 후보라는 뜻이다. 실제 컴파일·링크·기기 등록·접근 가능성은 해당 단계의 근거가 있어야 확인할 수 있다. 연구 대상, 검증 수치와 한계는 [검증 보고서](REPORT.md)에 정리했다.

| 문서 | 내용 |
| --- | --- |
| [소스 구조](ARCHITECTURE.md) | 디렉터리, 핵심 모듈, 분석 흐름과 결과 상태 |
| [상세 사용법](docs/phase1-analyzer.md) | 설정·빌드·AST·ELF 근거를 포함한 전체 절차 |
| [검증 보고서](REPORT.md) | 문제, 방법, 검증 결과와 해석 범위 |
| [고급 개선 과제](TODO.md) | 아직 구현하지 않은 기능과 완료 조건 |

## 설치

Python 3.10 이상이 필요하다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

기본 실행 명령은 `gkiris`다. 이전 이름인 `gki-surface`도 같은 기능을 실행한다.

## 작은 예제로 시험하기

저장된 [예제 결과](examples/mini-analysis.json)는 커널 다운로드 없이 조회 명령을 시험할 수 있다.

```sh
.venv/bin/gkiris summary --analysis examples/mini-analysis.json
.venv/bin/gkiris explain --analysis examples/mini-analysis.json --id d9b1f66ecb584af2ef81678b
```

예제의 `demo_fops.unlocked_ioctl`은 `live_ioctl`에 연결된다. 같은 항목의 `public_endpoints`에는 `/dev/demo`와 `/sys/kernel/debug/demo`가, `ioctl_commands`에는 `DEMO_GET`과 `DEMO_SET`이 들어 있다. 등록 상태 `CONDITIONAL`은 소스에서 조건이 있는 등록 경로를 찾았다는 뜻이지, 실행 중인 기기에서 노드가 생겼다는 뜻은 아니다.

시험용 소스를 직접 분석하려면 다음 명령을 실행한다.

```sh
mkdir -p output/mini
.venv/bin/gkiris index --source tests/fixtures/mini --workers 1 --output output/mini/index.json
.venv/bin/gkiris build-import --source tests/fixtures/mini \
  --config tests/fixtures/mini/final.config --output output/mini/build.json
.venv/bin/gkiris analyze --index output/mini/index.json \
  --build output/mini/build.json --output output/mini/analysis.json
.venv/bin/gkiris summary --analysis output/mini/analysis.json
```

`analyze`는 256 MiB 이상의 색인을 자동으로 디스크 모드로 읽는다. 호출과 대입 사실은
출력 옆의 `.analysis-index.sqlite3`에 저장하고, 함수·연산 객체처럼 분석에 필요한 정점만
메모리에 둔다. 같은 색인을 다시 분석하면 이 파일을 재사용한다. 위치는 `--index-cache`로
바꿀 수 있고, 동작 비교가 필요할 때만 `--index-mode memory` 또는 `disk`를 명시한다.

## 커널 소스 분석하기

먼저 사용할 수 있는 defconfig와 보드 설정을 확인한다.

```sh
.venv/bin/gkiris config-list --source /path/to/kernel
.venv/bin/gkiris config-analyze \
  --source /path/to/kernel --board kalama \
  --output-dir output/kalama
```

`config-analyze`는 설정 생성을 위해 `make -j1`을 실행한 뒤 소스를 작업자 1개로 색인하고 결과를 만든다. 커널 이미지나 모듈은 빌드하지 않는다. GKI 기본 설정에는 `--board`를 생략한다. `--defconfig`로 설정을 직접 선택하거나 `--fragment /path/to/fragment`로 제조사 설정 조각을 추가할 수 있다.

| 출력 파일 | 내용 |
| --- | --- |
| `config/.config` | Kconfig가 생성한 최종 설정 |
| `config-generation.json` | 설정 입력·해시와 최종값 차이 |
| `analysis.json` | `syscalls`, `interfaces`, 연산 객체별 `interface_groups`와 근거 |
| `candidate-status.csv` | 후보별 파일·콜백 설정과 등록 상태 |
| `report.md` | 집계와 보류 사유 |

`candidate-status.csv`에서 `source_build_state`는 **파일**의 Kbuild 선택 상태(`SELECTED`, `EXCLUDED`, `UNKNOWN`)다. `candidate_config_state`는 파일과 **콜백** 조건을 합친 상태(`SELECTED`, `EXCLUDED_BY_CONFIG`, `NO_HANDLER`, `UNKNOWN`)다. `registration_state`는 소스에서 등록 경로를 찾았는지 따로 나타낸다. `unknown_reasons`에는 판정이 보류된 이유가 기록된다. `interface_groups`는 같은 연산 객체의 콜백을 묶은 것이다.

`analysis.json`의 `public_endpoints`는 경로와 경로가 아닌 공개 식별자를 함께 담는다. `resolution=EXACT`일 때만 `path`를 확정해 기록한다. `PARENT_UNRESOLVED`, `DYNAMIC_NAME`, `DEVICE_NODE_NOT_PROVEN`은 이름이나 상위 객체가 덜 풀린 경우다. `ioctl_commands`는 처리 함수의 명령 분기와 `_IO`, `_IOR`, `_IOW`, `_IOWR` 정의를 연결해 방향·타입·번호·자료형 식을 보존한다. 숫자 상수로 평가하지 못한 식을 임의의 값으로 바꾸지는 않는다.

Kconfig를 실행할 수 없는 소스에는 `--no-make`를 쓸 수 있다. 이때 `config/merged.fragment`는 최종 `.config`가 아니며, 조각에 없는 옵션은 꺼진 것으로 판정하지 않는다. Kconfig 오류 뒤 조각 분석을 계속하려면 `--allow-fragment-fallback`을 지정한다. 본체와 외부 모듈을 함께 분석할 때는 `--component modules /path/to/modules`를 추가한다. 각각 다른 설정으로 빌드하는 트리는 따로 분석한 뒤 `combine`으로 연결한다.

## 빌드와 기기 근거 붙이기

같은 빌드의 컴파일 DB·`vmlinux`·모듈이 있으면 `build-import`, `inventory`, `inventory-link`로 확인하고 `analysis-enrich`로 후보별 근거를 붙인다. ARM64 syscall 테이블은 전처리 실행 기록과 ELF가 있을 때 `syscall-link`로 대조한다. 소스나 산출물을 옮겼다면 `--path-alias`로 이전·현재 경로를 지정할 수 있으며 파일 해시가 일치해야 한다.

제조사 빌드 디렉터리의 파일 위치를 하나씩 찾기 어렵다면 자동 수입을 먼저 실행할 수 있다. 기존 `compile_commands.json`을 우선 사용하고, 없으면 Kbuild `.cmd`의 컴파일 대입을 읽어 DB를 만든다. `.config`가 여러 개면 잘못 고르지 않고 `--config` 지정을 요구한다.

```sh
.venv/bin/gkiris build-auto-import \
  --source /path/to/kernel --build-dir /path/to/kernel-out \
  --output-dir output/oem-build
```

결과는 `build.json`, `inventory.json`, `discovery.json`이며, 발견한 `.mod`, `modules.order`, `modules.builtin`, `Module.symvers`, 모듈 바이너리, `vmlinux`, `System.map`, BTF를 역할과 SHA-256으로 기록한다. 이 과정은 저장된 명령을 실행하지 않는다.

구문 진단이 남은 파일만 Clang으로 다시 확인하려면 fallback 계획을 만든다.

```sh
.venv/bin/gkiris ast-fallback-plan --index output/run/index.json \
  --build output/run/build.json --output output/run/ast-plan.json
.venv/bin/gkiris ast --build output/run/build.json \
  --plan output/run/ast-plan.json --output-dir output/run/ast
```

include 그래프가 진단 헤더에 닿는 번역 단위만 선택한다. 계획은 config 해시와 compile command ID에 묶여 다른 빌드에는 재사용되지 않는다.

큰 결과를 SQL로 조회하거나 실행 간 변경분만 저장하려면 다음 명령을 쓴다.

```sh
.venv/bin/gkiris analysis-store --analysis output/run/analysis.json \
  --output output/run/analysis.sqlite3 --jsonl output/run/analysis.jsonl
```

SQLite에는 후보, 등록 경로, 공개 endpoint, ioctl 명령이 별도 테이블로 들어간다. 같은 분석을 다시 넣으면 행을 다시 쓰지 않고 `unchanged`로 센다. 이 결과 저장소는 앞서 설명한 대형 소스 색인용 `.analysis-index.sqlite3`와 역할이 다르다.

`analysis-enrich`는 syscall 링크와 기기 보고서의 결론을 그대로 신뢰하지 않는다. 기록된 전처리 결과·ELF 또는 catalog·snapshot·run에서 결과를 다시 계산해 JSON과 일치할 때만 근거를 붙인다. 입력 파일과 같은 경로를 출력으로 지정하면 원본 보호를 위해 실행을 거부한다.

기기 접근 시험은 `scripts/run-device-open-check.sh --help`와 [기기 프로브 절차](docs/runtime-probes.md)를 따른다. 현재 프로브가 확인하는 연산은 지정한 주체·시점·경로의 `openat`이다. [상세 사용법](docs/phase1-analyzer.md)에는 빌드 산출물 연결과 각 상태의 의미를 적었다.

## 근거 다시 확인하기

저장해 둔 분석·빌드·모듈·ELF 결과가 현재 파일과 아직 일치하는지는 `evidence-audit`로 확인한다. 제공하지 않은 축은 실패로 꾸미지 않고 `MISSING`으로 남는다.

```sh
.venv/bin/gkiris evidence-audit \
  --analysis output/run/analysis.json \
  --build output/run/build.json \
  --inventory output/run/inventory.json \
  --linkage output/run/linkage.json \
  --syscall-link output/run/syscall-link.json \
  --output output/run/evidence-audit.json
```

새 JSON은 `gki-surface/2`로 기록한다. 기존 v1 문서는 호환 가능한 경우에만 읽으며, 별도 파일로 바꾸려면 다음 명령을 사용한다.

```sh
.venv/bin/gkiris schema-upgrade --input old.json --output current.json
```

## 산출물 정리하기

`output/`은 Git에 포함되지 않는다. 큰 실험 결과를 지울 때는 먼저 대상과 크기·파일 지문을 계획으로 저장한다. 계획을 확인한 뒤에도 내용이 바뀌지 않은 경우에만 `--apply`가 삭제를 수행한다. 심볼릭 링크는 따라가지 않고, 루트 밖 경로나 겹치는 대상, 다른 파일시스템은 거부한다.

```sh
.venv/bin/gkiris output-clean-plan --root output \
  --target old-run --target temporary-index.sqlite3 \
  --output output/cleanup-plan.json
.venv/bin/gkiris output-clean --plan output/cleanup-plan.json --apply
```

삭제는 휴지통을 거치지 않는다. 계획 JSON은 삭제 대상 밖에 두어야 한다.
