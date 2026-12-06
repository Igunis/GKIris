# GKIris 소스 구조와 분석 흐름

## 프로젝트의 역할

GKIris는 Android ARM64 커널 소스에서 사용자 공간 인터페이스 후보를 찾고, 각 후보에
설정·등록·빌드·바이너리 근거를 연결하는 정적 분석기다. 기본 실행 명령은 `gkiris`다.
기존 `gki-surface` 명령, Python 패키지 `gki_surface`, JSON 스키마 `gki-surface/2`는
호환성을 위해 유지한다.

분석 대상은 시스템 콜과 `file_operations`, `proc_ops`, `device_attribute`, Netlink,
소켓, 블록 장치 등의 연산 객체다. 결과는 처리 함수, 소스 위치, 설정 상태, 등록 경로,
공개 endpoint, ioctl 명령을 JSON으로 기록한다. 정적 후보를 실제 기기에서 사용 가능한
인터페이스로 단정하지 않는 것이 핵심 원칙이다.

## 전체 흐름

```text
커널 소스 ── index ───────────────┐
                                  ├─ analyze ─ analysis.json
.config/Kbuild ─ build-import ─────┤               │
                                  │               ├─ summary / explain / report
Clang AST ─ ast / ast-merge ───────┘               ├─ analysis-store
                                                   └─ analysis-enrich
컴파일 DB·모듈·vmlinux ─ inventory ─ inventory-link ─┘
전처리 기록·vmlinux ───────────── syscall-link ─────┘
선택적 기기 관측 ─ collect / probe / probe-report ──┘
```

가장 짧은 사용 경로는 `config-analyze`다. Kconfig로 최종 설정을 만든 뒤 색인, 빌드 입력
생성, 분석, CSV와 Markdown 보고서 생성을 한 번에 수행한다. 실제 컴파일·ELF 근거가
필요하면 각 단계를 분리해 같은 빌드에서 나온 입력을 연결한다.

## 디렉터리

| 경로 | 역할 |
| --- | --- |
| `src/gki_surface/` | CLI와 분석 구현 |
| `tests/` | 단위·회귀 시험과 작은 커널 fixture |
| `evaluation/` | 수작업 정답 표본, 비교 도구, 성능 게이트 |
| `baselines/` | 단순 문자열 검색과 제한된 설정 필터 기준선 |
| `examples/` | 설치 후 바로 조회할 수 있는 작은 결과와 probe 명세 |
| `scripts/` | 커널 다운로드, AST 배치, 기기 시험 보조 스크립트 |
| `docs/` | 상세 분석 절차와 선택적 기기 관측 절차 |
| `output/` | 실행 산출물. Git에서 제외되며 필요할 때 생성 |

## 핵심 모듈

### 명령과 공통 형식

| 모듈 | 역할 |
| --- | --- |
| `cli.py` | 모든 하위 명령의 인자 검사와 실행 순서 |
| `model.py` | JSON 읽기·쓰기, 스키마 호환, 해시, 출력 경로 보호 |
| `rules.py` | 지원 구조체, 연산 필드, 등록 API 규칙 |
| `report.py` | 분석 결과의 Markdown 요약 생성 |
| `result_view.py` | 후보를 연산 객체 단위로 묶고 불확실성 사유 정리 |

### 소스 색인과 정적 연결

| 모듈 | 역할 |
| --- | --- |
| `source.py` | C/H, Kbuild, Kconfig, syscall 표를 읽어 객체·함수·호출·대입 추출 |
| `config.py` | `.config`와 전처리 조건식 평가 |
| `kbuild.py` | 해석 가능한 Make/Kbuild 규칙에서 파일 선택 상태 계산 |
| `analysis.py` | 연산 객체와 처리 함수, 등록 경로, 설정 근거를 후보별로 결합 |
| `array_flow.py` | 배열 원소 선택과 단순 별칭을 통한 연산 객체 연결 |
| `public_surface.py` | `/dev`, procfs, debugfs 등 endpoint와 `_IO*` 명령 추출 |
| `syscalls.py` | ARM64 native·compat 시스템 콜 선언과 번호 정리 |
| `index_store.py` | 대형 색인의 호출·대입 사실을 SQLite로 옮겨 메모리 사용 제한 |

`source.py`는 원본 소스의 모든 C 의미를 해석하는 컴파일러가 아니다. 지원 규칙 밖의
구문은 진단과 `UNKNOWN` 사유로 남긴다. `analysis.py`도 탐색 상한 안에서 확인한 경로만
기록하며, 경로를 찾지 못했다는 사실을 경로 부재로 바꾸지 않는다.

### 설정과 다중 소스 트리

| 모듈 | 역할 |
| --- | --- |
| `config_workflow.py` | defconfig·보드 fragment 탐색, Kconfig 실행, 일괄 분석 |
| `multi_root.py` | 커널 본체와 외부 모듈 색인·빌드 입력 결합 |
| `build.py` | 최종 설정, 컴파일 DB, 산출물의 경로와 해시 수입 |
| `build_discovery.py` | 제조사 출력에서 `.config`, `.cmd`, 모듈 메타데이터, ELF 탐색 |
| `candidate_status.py` | 후보별 파일·콜백 설정 상태를 CSV용 값으로 변환 |

### Clang 보조 분석

| 모듈 | 역할 |
| --- | --- |
| `fallback.py` | 소스 색인 진단과 관련된 번역 단위만 선택 |
| `build.py` | 컴파일 DB 명령을 안전한 Clang AST 명령으로 변환·실행 |
| `semantic.py` | Clang JSON AST에서 함수, 호출, 대입, 단순 스텁 근거 추출 |
| `ast_run.py`, `ast_recovery.py` | 명령별 실행 기록, 중단 복구, 해시 보존 |
| `ast_merge.py` | 여러 AST 실행의 입력 계약을 검사하고 하나의 결과로 결합 |
| `ast_store.py` | AST 함수 근거를 임시 SQLite에서 조회 |

Clang 단계는 소스 전체 분석을 대체하지 않는다. 선택한 빌드의 활성 번역 단위에서 타입과
필드 연결을 보강하는 보조 근거다.

### 빌드와 바이너리 근거

| 모듈 | 역할 |
| --- | --- |
| `inventory.py` | 컴파일 단위, 모듈 목록, 아카이브, ELF 산출물 목록화 |
| `linkage.py` | 소스 후보를 컴파일 명령, 모듈, `System.map`, BTF와 연결 |
| `module_elf.py` | AArch64 모듈 심볼과 재배치 검사 |
| `btf_layout.py` | 연산 구조체의 크기와 필드 오프셋 확인 |
| `syscall_link.py` | 전처리된 syscall 슬롯을 `vmlinux`와 `System.map`에 대조 |
| `build_match.py` | GNU build ID를 이용한 빌드 산출물 대응 검사 |
| `evidence_attach.py`, `syscall_attach.py` | 검증된 근거를 별도 분석 JSON에 부착 |
| `evidence_audit.py` | 저장된 근거의 경로와 SHA-256을 현재 파일에서 재검사 |

소스 파일이 컴파일 DB에 있다는 상태, 처리 함수 심볼이 최종 ELF에 있다는 상태, 연산 객체의
필드 재배치가 확인된 상태는 서로 다르다. 각 모듈은 이 단계를 별도 상태로 보존한다.

### 결과 저장과 선택적 기기 관측

| 모듈 | 역할 |
| --- | --- |
| `analysis_store.py` | 후보·endpoint·ioctl을 SQLite와 JSONL로 증분 저장 |
| `retention.py` | 삭제 대상을 해시로 고정한 뒤 변경이 없을 때만 산출물 삭제 |
| `device_transport.py`, `device.py` | ADB 명령 실행과 `/dev`·주체 메타데이터 수집 |
| `prediction.py` | 제한된 DAC·SELinux·seccomp 정보로 직접 열기 결과를 보수적으로 예측 |
| `probe.py`, `probe_runner.c` | 명시한 `/dev` 경로의 `openat` 또는 `getpid` 실행 |
| `probe_report.py` | 정적 근거, 예측, 원본 관측을 JSON·CSV·HTML로 결합 |

기기 관측은 선택 기능이며 정적 분석 결과와 자동으로 동일시하지 않는다. 분석 해시, 빌드
대응, 원본 관측 해시, 실행 주체가 맞을 때만 특정 후보에 귀속한다.

## 주요 결과 파일

| 파일 | 내용 |
| --- | --- |
| `index.json` | 파일 상태, 객체, 함수, 호출, 대입, 진단 |
| `build.json` | 최종 설정, 컴파일 명령, 산출물과 입력 해시 |
| `analysis.json` | `syscalls`, `interfaces`, `interface_groups`, endpoint, ioctl |
| `candidate-status.csv` | 파일·콜백 설정과 등록 상태를 후보별로 펼친 표 |
| `inventory.json` | 모듈·ELF·아카이브·컴파일 단위 목록 |
| `linkage.json` | 후보별 컴파일·모듈·심볼·재배치·BTF 근거 |
| `syscall-link.json` | syscall 슬롯과 최종 ELF 대상 대조 |
| `evidence-audit.json` | 근거 축별 `VERIFIED`, `MISSING`, `FAILED` |

`analysis.json`의 후보 하나는 연산 객체의 필드 하나다. 드라이버 하나, 장치 노드 하나,
취약점 하나를 뜻하지 않는다. 같은 객체의 여러 연산은 `interface_groups`에서 함께 볼 수 있다.

## 상태 해석

| 축 | 대표 상태 | 해석 |
| --- | --- | --- |
| 설정 | `SELECTED` | 해석 가능한 설정·Kbuild 조건에서 후보가 남음 |
| 설정 | `EXCLUDED_BY_CONFIG` | 해석 가능한 조건에서 파일 또는 콜백이 제외됨 |
| 설정 | `UNKNOWN` | 설정 조각, 복잡한 Kbuild, 외부 구성 등으로 판정 보류 |
| 등록 | `CONDITIONAL` | 소스 등록 경로를 찾았지만 실행 성공은 확인하지 않음 |
| 등록 | `KNOWN_PATHS_BLOCKED` | 찾은 경로는 설정 또는 스텁으로 차단됨 |
| 등록 | `UNKNOWN` | 지원 범위에서 등록 경로를 연결하지 못함 |
| endpoint | `EXACT` | 정적 근거로 전체 경로를 계산함 |
| endpoint | `PARENT_UNRESOLVED`, `DYNAMIC_NAME` | 일부 이름 또는 부모 경로가 미해결 |
| 빌드 | `COMPILE_COMMAND_RECORDED` | 내용 해시가 맞는 컴파일 명령이 있음 |
| 빌드 | `MODULE_FIELD_RELOCATION_CONFIRMED` | 모듈 객체 필드와 처리 함수 재배치를 확인함 |

상태 이름은 서로 다른 근거 축이다. 예를 들어 설정상 `SELECTED`이면서 등록 상태가
`UNKNOWN`일 수 있다.

## 코드를 읽는 순서

1. `cli.py`에서 관심 명령이 호출하는 함수를 찾는다.
2. 소스 후보 추출은 `rules.py`와 `source.py`를 함께 본다.
3. 후보 결합과 등록 경로는 `analysis.py`를 본다.
4. 설정 판정은 `config.py`, `kbuild.py`, `candidate_status.py`를 본다.
5. 공개 경로와 ioctl은 `public_surface.py`, syscall은 `syscalls.py`를 본다.
6. 실제 빌드 근거는 `inventory.py`, `linkage.py`, `syscall_link.py`를 본다.
7. 기대 동작은 같은 이름의 `tests/test_*.py`에서 확인한다.

현재 지원 범위와 검증 수치는 [연구·검증 보고서](REPORT.md), 다음 개선 과제는
[TODO](TODO.md)에 정리되어 있다.
