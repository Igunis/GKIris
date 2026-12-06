<p align="center">
  <img src="assets/gkiris-logo.svg" alt="GKIris 로고" width="320">
</p>

# GKIris

[English](README.md) | 한국어

GKIris는 Android ARM64 커널의 사용자 공간 인터페이스를 분석하는 정적 분석기입니다.
시스템 콜과 드라이버 연산 후보를 찾고, 각 후보에 설정·등록·빌드·바이너리 근거를
연결합니다.

분석 결과는 근거 수준별로 구분합니다. 소스 코드에서 `ioctl`, `read`, `write`, `mmap`
콜백을 찾았더라도 해당 파일의 컴파일, 최종 바이너리 포함, 드라이버 등록 성공, 기기에서의
접근 가능성까지 확인된 것은 아닙니다.

## 분석 대상

- ARM64 native 및 AArch32 호환 ABI 시스템 콜
- 파일, 문자 장치, 익명 FD, 블록 장치 연산
- procfs, sysfs, debugfs, configfs, sysctl 항목
- 소켓과 Netlink family, protocol, handler
- 소스 수준의 등록·생성 경로
- `/dev`, procfs, debugfs 등의 공개 endpoint 이름
- `ioctl` 명령 분기와 UAPI `_IO`, `_IOR`, `_IOW`, `_IOWR` 정의
- Kconfig, Kbuild, 컴파일 DB, 모듈, ELF, BTF, `System.map` 근거

## 근거 상태

GKIris는 여러 근거를 하나의 참·거짓 값으로 합치지 않고 각각 기록합니다.

| 근거 | 대표 상태 | 의미 |
| --- | --- | --- |
| 설정 | `SELECTED`, `EXCLUDED_BY_CONFIG`, `UNKNOWN` | 지원하는 Kconfig와 Kbuild 규칙에서 후보가 선택되는지 나타냅니다. |
| 등록 | `CONDITIONAL`, `KNOWN_PATHS_BLOCKED`, `UNKNOWN` | 소스에서 등록 경로를 찾았는지 나타냅니다. |
| Endpoint | `EXACT`, `PARENT_UNRESOLVED`, `DYNAMIC_NAME` | 공개 이름이나 경로를 어느 수준까지 계산했는지 나타냅니다. |
| 빌드 | `COMPILE_COMMAND_RECORDED`, `MODULE_FIELD_RELOCATION_CONFIRMED` | 어떤 컴파일·바이너리 근거를 확인했는지 나타냅니다. |

`UNKNOWN`은 현재 근거만으로 판단하기 어렵다는 뜻입니다. 인터페이스가 없다는 뜻은
아닙니다.

## 요구 사항

- Python 3.10 이상
- Linux 또는 WSL
- 전체 분석에 사용할 커널 소스 트리
- 설정 판정에 사용할 최종 `.config`

## 설치

다음 명령으로 가상환경을 만들고 GKIris를 설치합니다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

기본 실행 명령은 `gkiris`입니다. 이전 명령인 `gki-surface`도 호환성을 위해 사용할 수
있습니다.

## 포함된 예제 확인

커널을 내려받지 않고 저장된 작은 결과를 조회할 수 있습니다.

```sh
.venv/bin/gkiris summary --analysis examples/mini-analysis.json
.venv/bin/gkiris explain \
  --analysis examples/mini-analysis.json \
  --id d9b1f66ecb584af2ef81678b
```

위 항목에서는 `demo_fops.unlocked_ioctl`과 `live_ioctl`의 연결, `/dev/demo`,
`/sys/kernel/debug/demo`, `DEMO_GET`, `DEMO_SET`을 확인할 수 있습니다.

## 작은 소스 분석

시험용 소스로 색인, 설정 수입, 분석, 결과 조회 과정을 실행할 수 있습니다.

```sh
mkdir -p output/mini

.venv/bin/gkiris index \
  --source tests/fixtures/mini \
  --workers 1 \
  --output output/mini/index.json

.venv/bin/gkiris build-import \
  --source tests/fixtures/mini \
  --config tests/fixtures/mini/final.config \
  --output output/mini/build.json

.venv/bin/gkiris analyze \
  --index output/mini/index.json \
  --build output/mini/build.json \
  --output output/mini/analysis.json

.venv/bin/gkiris summary --analysis output/mini/analysis.json
```

## 커널 소스 분석

먼저 사용할 수 있는 ARM64 설정을 확인합니다.

```sh
.venv/bin/gkiris config-list --source /path/to/kernel
```

최종 설정을 생성한 뒤 소스를 분석합니다.

```sh
.venv/bin/gkiris config-analyze \
  --source /path/to/kernel \
  --board kalama \
  --output-dir output/kalama
```

표준 GKI 설정을 사용할 때는 `--board`를 생략합니다. defconfig를 직접 선택하려면
`--defconfig`를 사용하고, 제조사 설정 조각을 추가하려면 `--fragment`를 반복해서
지정합니다.

`config-analyze`는 `make -j1`로 설정을 생성하고 작업자 1개로 소스를 색인한 뒤 분석
파일을 만듭니다. 커널 이미지나 모듈은 빌드하지 않습니다.

### 주요 출력 파일

| 파일 | 내용 |
| --- | --- |
| `config/.config` | Kconfig가 생성한 최종 설정입니다. |
| `config-generation.json` | 설정 입력, 해시, 최종값 변화를 기록합니다. |
| `analysis.json` | 시스템 콜, 인터페이스 후보, 연산 그룹, endpoint, ioctl 명령을 포함합니다. |
| `candidate-status.csv` | 후보별 설정 상태와 등록 상태를 보여 줍니다. |
| `report.md` | 실행 결과의 집계와 판단 보류 사유를 보여 줍니다. |

## 빌드·바이너리 근거 연결

기존 GKI 또는 제조사 빌드 출력이 있다면 자동 수입 기능으로 최종 `.config`,
`compile_commands.json` 또는 Kbuild `.cmd`, 모듈 메타데이터, `vmlinux`, `System.map`,
BTF를 찾을 수 있습니다.

```sh
.venv/bin/gkiris build-auto-import \
  --source /path/to/kernel \
  --build-dir /path/to/kernel-out \
  --output-dir output/oem-build
```

같은 빌드에서 생성된 산출물이 준비되어 있다면 `inventory-link`, `syscall-link`,
`analysis-enrich`를 사용합니다. 근거를 연결하기 전에 입력 경로와 SHA-256이 일치하는지
확인합니다.

## 대형 색인 처리

`analyze`는 256 MiB 이상의 색인에 SQLite 보조 파일을 자동으로 사용합니다. 호출과 대입
정보는 디스크에 두고 분석에 필요한 그래프 정점만 메모리에 유지합니다. 원본 색인의
SHA-256이 같으면 보조 파일을 다시 사용할 수 있습니다.

메모리 모드와 디스크 모드를 비교할 때만 `--index-mode memory` 또는
`--index-mode disk`를 지정합니다. 보조 파일 경로는 `--index-cache`로 변경할 수
있습니다.

## 산출물 관리

실행 결과는 Git에서 제외되는 `output/` 아래에 생성합니다. 큰 결과를 삭제할 때는 대상의
크기와 지문을 먼저 계획 파일에 기록할 수 있습니다.

```sh
.venv/bin/gkiris output-clean-plan \
  --root output \
  --target old-run \
  --output output/cleanup-plan.json

.venv/bin/gkiris output-clean \
  --plan output/cleanup-plan.json \
  --apply
```

삭제 명령은 계획을 만든 뒤 내용이 바뀌지 않은 대상만 영구적으로 삭제합니다.

## 문서

- [설정·빌드·AST·ELF 분석 절차](docs/phase1-analyzer.md)
- [기기 메타데이터 수집](docs/runtime-collector.md)
- [선택적 기기 열기 시험](docs/runtime-probes.md)
- [평가 자료와 실행 명령](evaluation/README.md)
- [문자열 검색 및 설정 기준선](baselines/README.md)
- [릴리스 절차](RELEASING.md#한국어)
- [변경 이력](CHANGELOG.md)

## 분석 범위

GKIris는 인터페이스 근거를 분석하는 도구입니다. 취약점 탐지, 드라이버 초기화 성공,
Android 애플리케이션 권한, 실행 중인 기기에서의 접근 가능성을 확정하지 않습니다. 이러한
판정에는 소스 분석 외의 추가 근거가 필요합니다.
