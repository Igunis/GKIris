# 사용자 지정 커널 로컬 검증 — 2026-11-06

사용자 지정 커널의 전체 소스 색인과 대표 4개 TU의 AST를 함께 분석했다. 정적 결과는 `output/implementation-20261106-LQn0x3/`이며 당시 전체 시험 374개가 통과했다. 이후 [AVD 수집 CLI](runtime-collector.md)를 추가해 `output/runtime-20261106/`에서 최신 전체 391개 통과와 패키지를 검증했다. 실제 AVD 접속은 수행하지 않았다. 전체 2,868개 TU의 AST 수집·정식 결합과 기기 검증은 아직 완료하지 않았다. 아래의 대표 분석·초기 소스 분석은 각각 당시 기록이다.

## 후속 구현과 전체 후보 분석

배열 원소·지역 별칭을 통한 `f_op` 연결을 추가하고, AST 함수 근거는 디스크 SQLite에서 조회하도록 바꿨다. 전체 입력에서 확인한 반복 심볼 탐색과 Kbuild 복합 오브젝트 재귀 계산을 줄였다. 등록 경로는 보고할 연산 테이블로 이어지는 컨테이너만 탐색하되, 콜백을 아직 해석하지 못한 테이블의 등록 근거도 보존한다. 등록 상태 수 상한에 걸리면 영향을 받는 후보와 진단을 기록하며 잘린 경로를 차단으로 확정하지 않는다. 색인의 파일 읽기·파싱 자체가 실패하면 부분 결과를 저장하고 종료 코드 2를 반환한다.

| 실행 | 확인한 결과 |
| --- | --- |
| 전체 소스 색인 | 61,721파일, 411,904객체; 3:05.91, 최대 RSS 3,443,932 KiB |
| 전체 소스+대표 AST 분석 | 인터페이스 후보 24,105개; 37.56초, 최대 RSS 8,069,888 KiB |
| 등록 경로 상태 | `CONDITIONAL` 2,951, `UNKNOWN` 5,466, `INTERFACE_EXCLUDED` 15,669, `KNOWN_PATHS_BLOCKED` 19 |
| 새 등록 탐색 자원 상한 | 호출 6,099/6,099개·상태 10,557개 처리, 상한 진단 0 |
| AST 확인 | 4/2,868 TU; 후보 `CLANG_CONFIRMED` 80, `CLANG_NULL` 1 |
| syscall 목록 | 소스 테이블 항목 775개. 현재 바이너리의 최종 연결·호출 성공 수가 아님 |
| 산출물 목록 | TU 2,868, 파일/패키지 항목 2,410, 패키지·경로별 모듈 근거 1,476; 진단 0 |
| 시험 | `tests` 344, `baselines` 9, `evaluation` 21, 총 374 통과; 실패·오류·건너뜀 0 |
| 사후 해시 대조 | 전체 색인 소스 불일치 0; 추출기·설정·DB·제공 `vmlinux`/`System.map` 일치 |

새 등록 상태 수 상한에는 걸리지 않았지만 기존 함수별 경로 개수·깊이와 간접 호출 탐색 제한은 도달했다(`bounded_graph_truncated=true`). 정적 등록 경로와 실제 실행 성공은 다르다. 최초 전체 분석은 메모리 증가로 중단했고, 중간 재검증들은 CPU 300초 상한에 도달했다. 프로파일에서 반복 조회와 Kbuild 재귀 계산 비용을 확인한 뒤 위 최종 실행이 종료 코드 0으로 완료됐다. 이 결과의 메모리 비용을 전체 AST 함수 자료까지 확장한 비용으로 일반화하지 않는다.

`inventory`는 tar를 풀지 않고 `modules.order`·`modules.builtin`·압축/비압축 모듈을 읽는다. 디렉터리의 builtin 근거 648개, 바이너리 근거 120개와 패키지의 builtin 근거 648개, 모듈 바이너리+order 근거 60개가 별도 기록된다. 따라서 1,476개는 고유 드라이버 수가 아니다. 출처 `GKI`는 이번 호출에서 지정한 값이며 배치·로드 여부는 `UNKNOWN`이다. TU를 드라이버로 간주하거나 이름만으로 모듈과 연결하지 않는다.

최신 [분석 결과](../output/implementation-20261106-LQn0x3/analysis-final.json), [보고서](../output/implementation-20261106-LQn0x3/report-final.md), [산출물 목록](../output/implementation-20261106-LQn0x3/inventory-final.json), [대표 연결](../output/implementation-20261106-LQn0x3/focus-final.json), [해시·패키지·시험 대조](../output/implementation-20261106-LQn0x3/verification-final.json)를 보관했다. `verify-final.py`는 이 로컬 입력의 사후 검증 스크립트이며 정식 `ast-merge` provenance를 대신하지 않는다.

정적 분석 완료 당시 패키지는 `dist-final/gki_surface-0.1.0-py3-none-any.whl`이며 SHA-256은 `d9438c65c04689f90d2c66f8d18fc02e74bbd31dc868674dc3f5902f71b2c641`이다. 별도 `wheel-install-final/`에 설치해 실제 산출물 목록·보고서 명령을 실행했다. 패키지 소스와 당시 작업 트리의 Python 파일 해시도 일치했다. `.venv-local`에는 빌드 backend가 없어 최초 `--no-build-isolation` 빌드가 실패했으며, 기존 시스템 Python의 setuptools 78.1.1로 의존성 다운로드 없이 빌드했다. 런타임 시험에는 `.venv-local`을 사용했다. 수집 기능이 추가된 최신 패키지는 위 수집 CLI 문서를 따른다.

같은 입력으로 조회하거나 새 분석을 생성하는 명령은 다음과 같다. 생성 결과는 Git 제외이며 현재 코드는 commit·push하지 않았다.

```sh
PYTHONPATH=src .venv-local/bin/python -m gki_surface.cli summary \
  --analysis output/implementation-20261106-LQn0x3/analysis-final.json
PYTHONPATH=src .venv-local/bin/python -m gki_surface.cli explain \
  --analysis output/implementation-20261106-LQn0x3/analysis-final.json --handler random_ioctl
PYTHONPATH=src .venv-local/bin/python -m gki_surface.cli analyze \
  --index output/implementation-20261106-LQn0x3/source-index.json \
  --build output/ast-20261106-qNxhfW/build.json \
  --ast output/ast-20261106-qNxhfW/ast/manifest.json \
  --output output/rerun/analysis.json
```

다음 작업은 전체 AST 실행·재개·출처 자료·정식 결합, 현재 커널의 독립 평가 스냅샷, 런타임 수집·probe·권한 모델·보고서다. 사용자는 실기기를 아직 정하지 않았고 Android Studio의 Pixel 7 프로필 AVD를 후보로 제시했다. AVD의 실제 ABI·커널·빌드 식별을 수집해 현재 ARM64 GKI와 비교해야 한다. AVD를 만들거나 기기에 접속하지 않았으며 System·Radio 실제 문맥 검증도 수행하지 않았다. 요구사항별 상태는 [구현 완료 추적](IMPLEMENTATION_STATUS.md)에 있다.

## 컴파일 DB 생성 이후: 대표 AST 실행 완료

현재 결과는 `output/ast-20261106-qNxhfW/`다. 아래의 초기 소스 분석 결과와 구분한다. 사용자 커널의 새 DB에는 명령 2,874개가 있으며 그중 `common` 내부 2,868개를 등록했다. `fs/unicode/utf8data.c`와 ASN.1 생성 C 5개는 빌드 출력에 있어 `OUTSIDE_COMMON_SOURCE`로 제외했다. 제외된 명령을 AST 성공 수에 포함하지 않는다.

DB의 컴파일 작업 디렉터리와 `.config`는 모두 `k8-fastbuild-ST-4f6e0eda36fc` 출력 트리에 있다. 작업 디렉터리의 `include/generated/autoconf.h`와 설정 단계의 대응 파일 해시도 일치했다. 소스 HEAD는 `00ed7c2479b4cbaa697060c41f683f2e3666edea`, 추적 파일 변경은 없다.

| 입력 | 새 실행의 SHA-256 |
| --- | --- |
| `compile_commands.json` | `fcc52e1f1e268967c2b1a3a4ef2b0f396007b4e277ddbbf92a8af518cbcb7bd6` |
| `.config` | `f4cb01cb3799f3f440aa9b0d00a8f0964792a894dd8d5e93f37387405f03004d` |
| `vmlinux` | `8a9c0f5d80ce82f21e49e511f7f04fe36dff24af840936b07a5ba95c4b6fcb43` |
| `System.map` | `87fe9fb2b57956abc8461fc103e293c6519a99672cdd939c9157f8e002417b90` |

기존 실행과 설정 및 System.map은 같지만 vmlinux 해시는 달라졌다. 기존 산출물의 해시를 새 빌드에 재사용하지 않았다. DB·설정 사본과 Bazel 실행 로그도 새 출력 디렉터리에 보관했다.

`drivers/android/binder.c`, `fs/eventfd.c`, `net/socket.c`, `net/ipv4/af_inet.c`를 해당 Android Clang 17.0.2로 분석해 **4/4 `OK`**를 확인했다. 원시 AST는 `--compress-ast`로 임시 저장하고 요약 후 정리했으며, 요약 facts 21개와 함수 레코드 25,497개가 남았다. 함수 레코드는 헤더의 반복 출현을 포함하므로 고유 함수 수가 아니다.

| 항목 | 결과 |
| --- | --- |
| 인터페이스 후보 | 88개 |
| `CLANG_CONFIRMED` | 80개 |
| `CLANG_NULL` | 1개: `socket_file_ops.llseek` |
| `SOURCE_CANDIDATE` | 7개: Binder의 `*_show_macro.show` 모델 |
| 빌드 명령 근거 | 88개 모두 `COMPILED` |
| 정적 등록 경로 | `CONDITIONAL` 73개, `UNKNOWN` 14개, `INTERFACE_EXCLUDED` 1개 |

대표 연결은 다음과 같으며 모두 `CLANG_CONFIRMED`다.

| 객체·연산 | 연결 함수 |
| --- | --- |
| `binder_fops.unlocked_ioctl` | `binder_ioctl` |
| `eventfd_fops.read_iter` | `eventfd_read` |
| `socket_file_ops.unlocked_ioctl` | `sock_ioctl` |
| `inet_stream_ops.connect` | `inet_stream_connect` |

이 커널의 eventfd 읽기 슬롯은 `read_iter`다. 초기 실행의 `focus.json`은 `read`로 검색해 이 항목이 비어 있었으며, 새 실행에서 실제 슬롯으로 바로잡았다. 원본 기록은 보존했다.

AST 명령은 41.52초, 최대 RSS 120,224 KiB였고 제한된 색인과 AST를 결합한 `analyze`는 0.41초, 116,884 KiB였다. 이는 `/usr/bin/time -v`가 보고한 각 명령의 수치이며 전체 커널의 소요 시간·메모리 추정치는 아니다.

등록한 전체 2,868개 소스와 DB·설정·산출물의 해시를 실행 후 다시 확인했다. run-input·build·journal·manifest 해시가 일치하고 실행 기록이 `FINISHED`, `OK: 4`이며 Analyzer가 4개 명령의 메타데이터를 수용하는 것도 확인했다. 이는 대표 실행 무결성 점검이며 전체 AST의 정식 `ast-merge` 검증은 아니다.

결과 파일:

- [보고서](../output/ast-20261106-qNxhfW/report.md), [대표 연결 원문](../output/ast-20261106-qNxhfW/focus.json), [검증 기록](../output/ast-20261106-qNxhfW/verification.json).
- [빌드 입력](../output/ast-20261106-qNxhfW/build.json), [입력 경로·생성 헤더 대조](../output/ast-20261106-qNxhfW/input-audit.json), [AST manifest](../output/ast-20261106-qNxhfW/ast/manifest.json).

현재 색인은 C 파일 4개로 제한돼 있다. 헤더의 AST facts는 이 색인에서 검증된 연결로 인정하지 않으며 소스 파싱 진단 344건과 그래프 탐색 잘림도 남아 있다. CLI가 별도로 만든 syscall 목록 775개는 소스 테이블 기반 항목으로, 바이너리 링크나 실제 호출 성공 개수가 아니다. 기기의 ADB shell·system·radio 권한별 접근은 시험하지 않았다.

동일 입력을 유지한 상태에서 대표 AST를 다시 실행하려면 분석기 저장소에서 아래 명령을 사용한다. 새 출력 디렉터리를 만들어 기존 증거를 보존한다. 커널·DB·설정이 바뀌면 먼저 새 `build-import`를 수행해야 한다.

```sh
GKI_AST_RERUN=$(mktemp -d "$PWD/output/ast-rerun-XXXXXX")
PYTHONPATH=src .venv-local/bin/python -B -m gki_surface.cli ast \
  --build output/ast-20261106-qNxhfW/build.json \
  --file drivers/android/binder.c --file fs/eventfd.c \
  --file net/socket.c --file net/ipv4/af_inet.c \
  --compiler /home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang \
  --timeout 300 --compress-ast --output-dir "$GKI_AST_RERUN"
```

다음 작업은 전체 소스 색인, 나머지 AST 수집, 정식 결합 및 분석의 자원 비용 확인이다. 기존 평가 스냅샷의 Binder 불일치는 여전히 남아 있으며 평가 점수는 산출하지 않았다. 이번 실행에서 제품 코드는 변경하지 않았고 앞서 통과한 332개 회귀 시험을 반복하지 않았다.

## 초기 소스 분석: 입력과 저장 위치

| 항목 | 확인한 값 |
| --- | --- |
| 분석기 기준 | `main`, `6c68d3aa32136650c643690378e9ba63dba4697d` |
| 원격 조회 | `origin/main=6c68d3a`, `origin/sky=033fdd2`, `origin/t0uch3=583d3e6`; 새 변경 없음 |
| Kleaf 루트 | `/home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel` |
| 분석할 소스 루트 | 위 경로의 `common` |
| 커널 HEAD | `00ed7c2479b4cbaa697060c41f683f2e3666edea` |
| 커널 추적 파일 변경 | `git status --short --untracked-files=no` 출력 없음 |
| Python | 분석기 `.venv-local`, 3.14.4 |
| 컴파일러 | 지정 커널의 `prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang`, Android 17.0.2 |
| 의존성 | tree-sitter 0.25.2, tree-sitter-c 0.24.1, ijson 3.4.0.post0 |
| 이번 출력 | `output/kernel-20261106-n1zY78/` |

소스 인자에는 Kleaf 상위 디렉터리가 아닌 `common`을 전달한다. `.config`는 `bazel-bin/common/kernel_aarch64_config/out_dir/.config`, 바이너리는 `bazel-bin/common/kernel_aarch64/`에서 읽었다. `bazel-bin`은 심볼릭 링크이므로 실제 경로도 `audit.json`과 `representative/build.json`에 기록했다.

| 입력 | SHA-256 |
| --- | --- |
| `.config` | `f4cb01cb3799f3f440aa9b0d00a8f0964792a894dd8d5e93f37387405f03004d` |
| `vmlinux` | `a2fd16e046238f00d4c890d5155166856ab784fe8247b6a63f9d65047ba5a4f5` |
| `System.map` | `87fe9fb2b57956abc8461fc103e293c6519a99672cdd939c9157f8e002417b90` |

커널 이미지도 존재하고 Bazel `command.log`에는 `kernel_aarch64` 빌드 성공이 기록돼 있다. 다만 빌드 명령 전체와 입력의 연결 관계는 아직 확인하지 못했다. 이번 `build.json`의 `ARTIFACTS_PROVIDED`는 파일 제공 상태이며, 현재 소스·설정으로 해당 바이너리를 만들었다는 독립 검증을 뜻하지 않는다.

## 실행 결과

| 시험 묶음 | 통과 | 실패·오류·건너뜀 |
| --- | ---: | ---: |
| `tests` | 302 | 0 |
| `baselines` | 9 | 0 |
| `evaluation` | 21 | 0 |
| 합계 | 332 | 0 |

로그는 이번 출력 디렉터리의 `tests.log`, `baselines.log`, `evaluation.log`에 있다. 평가 도구의 시험 통과와 실제 커널에 대한 정답 스냅샷 검증은 별개다.

대표 분석은 `drivers/android/binder.c`, `fs/eventfd.c`, `net/socket.c`, `net/ipv4/af_inet.c`만 파싱해 수행했다. 전체 트리·헤더·include 그래프를 수집하지 않았으며 syscall 전체 목록도 생성하지 않았다.

- 인터페이스 후보 88개: 모두 `SOURCE_CANDIDATE`, 설정/Kbuild 판정 `SELECTED`.
- 정적 등록 경로 판정: `CONDITIONAL` 74개, `UNKNOWN` 14개.
- AST 입력 0개, 파싱 진단 `C_SYNTAX_UNRESOLVED` 344건, 제한된 그래프 탐색의 잘림 있음.
- 대표 콜백은 `binder_fops.unlocked_ioctl`, `eventfd_fops.read`, `socket_file_ops.unlocked_ioctl`, `inet_stream_ops.connect`로 검색했다. eventfd의 실제 슬롯은 `read_iter`여서 초기 검색 결과는 비어 있었다. 위 후속 AST 실행에서 수정했다.

`SELECTED`를 바이너리 포함 확인이나 실행 가능 판정으로 해석하지 않는다. 전체 커널 분석의 정확도·메모리 추정치로도 사용하지 않는다. 기기의 ADB shell·system·radio 권한별 접근은 시험하지 않았다.

원시 기록은 [audit.json](../output/kernel-20261106-n1zY78/audit.json), 소스 분석 결과는 [report.md](../output/kernel-20261106-n1zY78/representative/report.md), 대표 항목은 [focus.json](../output/kernel-20261106-n1zY78/representative/focus.json)에 있다. 이 출력 디렉터리는 Git에서 제외되는 로컬 자료다.

## 이전 결과와의 관계

touch의 run-003 AST는 이전 고정 빌드에서 Clang이 생성한 구문 트리의 분석 산출물이다. 분석기 구현은 현재 `main`에서 사용할 수 있으나, 그 결과를 다른 커널의 AST 근거로 옮겨 사용하지 않는다. 기존 run-003 원본은 이번에 확인한 위치들에 없었다.

사용자 지정 커널은 기존 평가 스냅샷의 31개 파일 중 30개와 일치한다. 불일치는 `drivers/android/binder.c`이며, 스냅샷과 일치하는 이전 로컬 파일에 비해 `print_binder_transaction_ilocked`의 버퍼 offset 출력식 한 줄이 반대 순서로 바뀌어 있다. 기존 pilot/development 자료 검증은 모두 `source hash differs from snapshot`으로 중단된다. 평가 스냅샷과 정답 자료는 변경하지 않았으며 이 커널에서의 평가 점수를 산출하지 않았다.

사용자 경로를 받기 전에 생성한 `output/session-20261106-8c3BlF/`는 이전 작업 공간 커널의 조사 결과다. 현재 기준 결과는 `output/kernel-20261106-n1zY78/`다.

## 초기 실행 당시 재실행 방법과 대기 사항

분석기 저장소에서 시험을 다시 실행하려면 다음 환경을 사용한다.

```sh
export GKI_COMMON_ROOT=/home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel/common
export GKI_TEST_CLANG=/home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang
PYTHONPATH=src .venv-local/bin/python -B -m unittest discover -s tests
PYTHONPATH=src .venv-local/bin/python -B -m unittest discover -s baselines
PYTHONPATH=src .venv-local/bin/python -B -m unittest discover -s evaluation
```

다음 AST 실행에 필요한 것은 현재 빌드의 `compile_commands.json`, 접근 가능한 컴파일 작업 디렉터리와 생성 헤더다. 검색한 빌드 출력에는 컴파일 DB와 오브젝트 `.cmd`가 없었다. 바이너리만 보고 컴파일 옵션을 추정해 채우지 않는다.

현재 Kleaf 구현에는 `//common:kernel_aarch64_compile_commands` 타깃이 있다. 아래는 타깃과 출력 위치를 지정한 기본 명령이며, 기존 빌드 명령의 옵션을 확인한 뒤 동일하게 적용해야 한다.

```sh
cd /home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel
tools/bazel run //common:kernel_aarch64_compile_commands -- \
  /run/media/igunis/samba/ssa_android_kernel/gki-surface-analyzer/output/kernel-20261106-n1zY78/compile_commands.json
```

이 타깃은 `build_compile_commands`와 base-kernel 관련 전환을 적용하므로 실제 커널 빌드를 다시 수행할 수 있다. 사용자가 커널 빌드를 별도로 진행한다고 했으므로 이번 세션에서는 실행하지 않았다. 기존 `.config`에는 `CONFIG_LTO_NONE=y`가 있고 로그에는 `lto=default;trim`이 보이지만, 이것만으로 원래 명령 전체를 복원하지 않는다.

DB가 준비되면 그 실행과 연결된 `.config`·산출물을 새 `build-import`로 등록한다. 대표 파일부터 `ast --file … --compress-ast`를 실행해 경로·해시·진단을 확인한 뒤, 전체 색인과 AST 실행 범위를 확대한다. 새 기준의 평가 스냅샷은 소스 차이를 검토한 별도 자료로 만들고 기존 스냅샷을 보존한다.
