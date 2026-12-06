# GKIris 사용법과 근거 수준

## 분석 대상과 입력

`gkiris`는 ARM64 GKI 소스의 인터페이스 후보, 설정 조건, 처리 함수,
등록·생성 경로를 JSON으로 정리하는 Python CLI다. 실행 중인 기기의 등록 성공이나
특정 앱의 접근 권한을 판정하지 않는다.

소스 전체의 비활성 분기를 보존하는 Tree-sitter 색인과, 명시적으로 선택한 빌드의
Clang AST 확인을 분리한다. 빌드되지 않은 후보도 제외 근거 또는 미확인 상태로 남긴다.
필드 이름만 검색하지 않고 구조체 타입과 연산 필드를 함께 식별한다.

대규모 색인은 `--cache output/phase1/index-cache.sqlite3`로 중간 파싱 결과를 보존하고
같은 소스·추출기에서 재시작할 수 있다. 소스·추출 규칙이 바뀌면 해당 항목을 재분석한다.
생성된 색인이 256 MiB 이상이면 `analyze`는 호출·대입 사실을 SQLite 보조 색인으로 옮겨
자동으로 디스크 모드를 사용한다. 보조 색인은 원본 색인의 SHA-256이 같을 때만 재사용하며,
함수별 사실을 필요할 때 읽는다. 강제로 비교하려면 `--index-mode memory|disk`, 보조 색인
위치를 고정하려면 `--index-cache /path/to/analysis-index.sqlite3`를 지정한다.

### 지원하는 인터페이스

- 파일·문자 장치·익명 FD: `file_operations`, misc/cdev 등록, 익명 FD 생성, fops 교체.
- 특수 inode: `init_special_inode`의 조건부 `inode->i_fop` 대입과 선택된 VFS 연산 객체를 소스 생성 경로로 연결. 실제 inode·장치 존재는 런타임 조건.
- 블록 장치: `block_device_operations`, disk 등록 및 필드 대입.
- 소켓: `net_proto_family`, `proto_ops`, `proto`, `inet_protosw` 연결.
- procfs·seq·debugfs: 파일/연산 등록과 콜백, 일부 선언 매크로.
- sysfs·configfs: 속성·그룹·타입 컨테이너와 show/store 및 바이너리 콜백.
- sysctl: ctl_table의 proc_handler와 등록 함수·설정별 스텁.
- Netlink: family/ops, kernel_cfg, rtnetlink 등록과 콜백.
- 시스템 콜: ARM64 native 헤더와 AArch32의 `unistd32.h` 또는 `syscall_32.tbl`에서
  번호·엔트리·분기를 읽는다. 별도 `syscall-link`로
  동일 빌드의 최종 ELF 슬롯 대상과 정적 `-ENOSYS` 본문을 검증한다. 나머지 함수 의미와
  기기에서의 호출 가능성은 별도로 확인해야 한다.

구현된 모델은 각 계열의 모든 등록 관용구를 지원한다는 뜻이 아니다.
ioctl 명령 정의는 `_IO*` 형식과 처리 함수의 분기를 연결하지만, 인자 구조의 의미·
취약점 탐지·권한 판정은 대상 밖이다. 외부 벤더 모듈은
별도 소스 구성요소와 빌드 근거를 제공한 범위에서만 연결한다.

## 설치와 시험

Linux 또는 WSL의 Bash에서 실행한다. 기존 커널 소스는 수정하지 않는다.

```sh
cd /absolute/path/to/kernel-source-analyzer
ANALYZER_ROOT=$PWD
GKI_ROOT=/absolute/path/to/android_gki_kernel
python3 -m venv .venv
.venv/bin/python -m pip install -e .
GKI_COMMON_ROOT="$GKI_ROOT/common" \
GKI_TEST_CLANG="$GKI_ROOT/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang" \
  .venv/bin/python -m unittest discover -s tests -v
```

`python3 -m venv`가 실패하면 Ubuntu의 대응 `python3-venv` 패키지가 필요하다.
가상환경은 시스템 Python으로 만들고, Clang은 해당 GKI 빌드에 사용한 도구를 지정한다.

`tests/fixtures/mini`는 순수 시험용 소스다. 시스템 콜 번호·등록 조건 시험 결과를
실기기 접근 성공이나 커널 전체 정확도로 해석하면 안 된다.

## 빌드 근거를 포함한 분석 절차

### 1. 기준 빌드

```sh
mkdir -p "$ANALYZER_ROOT/output/phase1"
cd "$GKI_ROOT"
tools/bazel --batch run --jobs=1 //common:kernel_aarch64_compile_commands -- \
  "$ANALYZER_ROOT/output/phase1/compile_commands.json"
cd "$ANALYZER_ROOT"
```

이 명령은 실제 빌드를 수행한다. `compile_commands.json`이 없으면 성공한 것으로
간주하지 않는다. 필요하면 해당 Kleaf 버전의 로컬 캐시 옵션을 명시한다.
`--config=fast`는 설정을 바꿀 수 있으므로 기준 빌드 대신 암묵적으로 사용하지 않는다.

### 2. 전체 소스 색인

```sh
cd "$ANALYZER_ROOT"
.venv/bin/gkiris index --source "$GKI_ROOT/common" \
  --cache output/phase1/index-cache.sqlite3 \
  --output output/phase1/source-index.json
```

C/H, Kbuild/Makefile/Kconfig, syscall table, Rust/assembly 파일을 조사·해시한다.
`--workers`의 기본값은 4다. 필요하면 환경에 맞게 1~16 사이에서 조정할 수 있다.
프로세스 워커를 시작할 수 없는 환경에서는 요청한 `--workers` 수와 관계없이
순차 파싱으로 전환한다. 결과의 파일별 상태와 오류는 동일하게 기록한다.
다른 아키텍처와 호스트 도구는 대상 외로, Rust/assembly 의미 분석은 미지원으로 표시한다.
지원 패턴이 없는 C/H 파일에는 `NO_MODELED_INTERFACE_PATTERN`을 기록한다.
이는 그 파일에 인터페이스가 절대 없다는 증명이 아니다.
읽기 또는 파싱 자체가 실패한 파일은 오류를 JSON에 보존하고 CLI 종료 코드 2를 반환한다.
부분 색인이 생성돼도 정상 색인 완료로 간주하지 않는다.

### 3. 빌드 입력 수집

```sh
.venv/bin/gkiris build-import --source "$GKI_ROOT/common" \
  --config /absolute/path/to/final/.config \
  --compdb output/phase1/compile_commands.json \
  --artifact /absolute/path/to/vmlinux \
  --output output/phase1/build.json
```

`--artifact`는 반복할 수 있다. `--compdb`와 `--artifact` 없이 설정만 수집할 수도 있지만,
결과는 `BUILD_NOT_VERIFIED`다. defconfig/fragment만 있을 때는 반드시
`--config-kind fragment`를 지정한다. 이때 없는 설정을 `n`으로 단정하지 않는다.
Git HEAD, 변경 목록과 diff를 수집하며, 색인에는 조사한 모든 소스의 내용 해시를 보존한다.

제조사 출력 디렉터리에 자료가 흩어져 있으면 다음 명령으로 빌드 입력과 목록을 함께 만든다.

```sh
.venv/bin/gkiris build-auto-import --source /absolute/path/to/kernel \
  --build-dir /absolute/path/to/out --output-dir output/phase1/oem
```

정확히 하나인 `.config`와 `compile_commands.json`을 고른다. 컴파일 DB가 없으면 Kbuild
`.cmd`의 `cmd_`/`savedcmd_` 컴파일 대입을 shell로 실행하지 않고 인자 배열로 변환한다.
설정이 여러 개면 `--config`, DB가 여러 개면 `--compdb`로 직접 지정해야 한다.
`vmlinux`, `System.map`, BTF, `Module.symvers`, `modules.order`, `modules.builtin`, `.mod`,
모듈 바이너리와 모듈 아카이브를 역할별 산출물로 기록한다. 자동 발견은 파일의 같은 빌드
출처까지 증명하지 않으므로 필요하면 별도 빌드 실행 근거를 연결한다.

제공된 산출물과 모듈 목록은 다음 명령으로 별도 수집한다. 이 명령은 커널을 빌드하지 않는다.

```sh
.venv/bin/gkiris inventory --build output/phase1/build.json \
  --artifact-dir /absolute/path/to/kernel_aarch64 \
  --origin GKI --output output/phase1/inventory.json
```

`--artifact-dir`은 반복할 수 있고 생략하면 빌드 입력의 `artifacts`만 읽는다.
`--origin`은 호출자가 지정한 출처(`GKI`, `VENDOR`, `OTHER`, 기본 `UNKNOWN`)이며
파일에서 자동 검증한 제조사 판정이 아니다. 파일 해시·크기, 컴파일 명령의 TU,
`.ko`/압축 모듈, `modules.order`, `modules.builtin`을 서로 다른 근거로 보관한다.
tar 패키지는 디스크에 풀지 않고 읽는다. 링크와 비정규 항목은 목록에 남기고 따라가지 않는다.
서로 다른 패키지·커널 릴리스의 모듈 기록을 합치지 않으므로 모듈 레코드 수는 고유 드라이버 수가 아니다.
오류·메타데이터 충돌·기존 빌드 산출물의 해시 불일치는 진단과 종료 코드 2로 알린다.
모듈 배치·로드 상태는 `UNKNOWN`, 인터페이스 연결은 `NOT_EVALUATED`로 남긴다.
제공되지 않은 벤더 파일, TU와 모듈의 연결, 최종 syscall 심볼 연결은 이 목록으로 추정하지 않는다.

전체 분석 결과가 있으면 같은 빌드 입력을 사용해 컴파일 단위와 모듈 소속,
인터페이스 소스 연결을 별도로 대조한다.

```sh
.venv/bin/gkiris inventory-link --build output/phase1/build.json \
  --inventory output/phase1/inventory.json --analysis output/phase1/analysis.json \
  --build-evidence /absolute/path/to/observed-build-evidence.json \
  --output output/phase1/linkage.json
```

모듈 소속은 컴파일 명령의 모듈 이름, 설정에 따라 선택된 Kbuild 규칙,
`modules.order`와 해시된 모듈 바이너리가 한 모듈을 가리킬 때만 확인한다.
인터페이스 연결은 분석 결과의 소스 파일 해시가 컴파일 단위와 일치하는 경우다.
같은 해시의 직접 `.ko`가 있으면 해당 ELF의 연산 객체에서 핸들러 함수로 향하는
`R_AARCH64_ABS64` 재배치도 기록한다. 같은 빌드의 해시된 `vmlinux` BTF에서
연산 객체와 구조체의 크기 및 필드 오프셋이 일치하면 `field_layout`에 남긴다.
소스 필드 연결까지 Clang AST로 확인된 후보에만 `final_symbol_linkage`를
`FIELD_RELOCATION_CONFIRMED`로 기록한다. 그 외에는 `UNKNOWN`이다.
`--build-evidence`는 성공한 빌드 실행 기록과 `.config`·DB·산출물 해시가
현재 빌드 입력과 일치할 때만 인정한다. 이 경우 빌트인 TU의 유일한
`System.map` 핸들러 심볼을 확인해 `BUILTIN_LINKED`로 표시한다.
이 상태는 해당 연산 객체의 필드 재배치 증명이 아니다.
해당 후보의 전처리 분기 활성화와 모듈 배치·로드도 이 명령으로 확정하지 않는다.

분석 결과에 컴파일·ELF 근거를 붙여 하나의 JSON으로 보려면 원본 분석과
`inventory-link` 결과를 지정한다. 입력 해시와 현재 소스 및 `.ko` 해시를
다시 확인한다. 옮긴 소스나 산출물은 원래 디렉터리와 현재 디렉터리를
`--path-alias`로 연결할 수 있다.

```sh
.venv/bin/gkiris analysis-enrich \
  --analysis output/phase1/analysis.json \
  --linkage output/phase1/linkage.json \
  --output output/phase1/analysis-with-build.json
```

결과의 `compiled_evidence.state`는 `COMPILE_COMMAND_RECORDED`,
`SOURCE_IN_ATTESTED_BUILD`, `BUILTIN_HANDLER_SYMBOL_FOUND`,
`MODULE_OBJECT_HANDLER_REFERENCE_VERIFIED`, `MODULE_FIELD_RELOCATION_CONFIRMED`를
구분한다. 마지막 상태만 해당 모듈 객체의 필드 재배치까지 확인한 것이다.
`interface_groups.operations[]`에도 상태 요약이 붙는다. 같은 분석 JSON과
최종 `.config`에서 만든 빌드 기록을 사용해야 하며, 외부 모듈은 별도 분석과
빌드 기록을 먼저 연결한다.

ARM64 syscall 테이블은 `arch/arm64/kernel/sys.c`와 `sys32.c`의 성공한
Clang 전처리 실행 기록이 있을 때 최종 ELF와 대조할 수 있다.

```sh
.venv/bin/gkiris syscall-link --build output/phase1/build.json \
  --native-evidence /absolute/path/to/native/run-evidence.json \
  --compat-evidence /absolute/path/to/compat/run-evidence.json \
  --analysis output/phase1/analysis.json --output output/phase1/syscall-link.json \
  --analysis-output output/phase1/analysis-with-syscall-link.json
```

`--analysis-output`은 원본 분석 JSON을 보존하고, 각 `syscalls` 항목에
`link_state`와 검증된 ELF 테이블 대상 근거를 붙인다. 입력 분석 JSON의
해시와 설정·소스 루트가 검증 기록과 일치해야 한다. 기존 검증 기록을
재사용할 때는 `analysis-enrich --analysis ... --syscall-link ... --output ...`을 쓴다.

이 명령은 실행 기록·전처리 출력·현재 `vmlinux`·`System.map`의 해시와
451개씩의 테이블 슬롯, ELF 함수 주소, 상대 재배치를 대조한다.
`--analysis`는 생략할 수 있으며 지정하면 ABI·번호가 같은 선언을 함께 기록한다.
설정상 제외된 선언이나 매크로 별칭은 실제 대상과 이름이 다를 수 있으므로
각 선언의 `entry_matches_target`을 별도로 보존한다. 기기에서의 호출 가능성과
접근 정책은 이 정적 연결 결과로 확정하지 않는다.
정확히 일치하는 ARM64 `-ENOSYS` 반환 코드와 기본 NI 래퍼의 직접 분기가
확인된 슬롯만 `ENOSYS_STATIC_BODY_CONFIRMED`로 표시한다. 다른 대상의 동작
의미는 `UNKNOWN`으로 남긴다.

### 4. Clang 확인

```sh
.venv/bin/gkiris ast --build output/phase1/build.json \
  --file drivers/android/binder.c --output-dir output/phase1/ast
```

`--file`을 생략하면 compilation database의 모든 항목을 처리한다. 각 TU의 성공·실패와
진단을 보존한다. 임의 shell 명령은 실행하지 않으며, Clang 명령에서 object/의존성 파일
출력 옵션을 제거한다. 플러그인과 response file은 자동 재실행하지 않는다.
생성 헤더와 컴파일 작업 디렉터리가 유지되어 있어야 한다.

전체 DB 대신 색인 진단과 관련된 TU만 실행할 수도 있다.

```sh
.venv/bin/gkiris ast-fallback-plan --index output/phase1/source-index.json \
  --build output/phase1/build.json --output output/phase1/ast-plan.json
.venv/bin/gkiris ast --build output/phase1/build.json \
  --plan output/phase1/ast-plan.json --output-dir output/phase1/ast
```

구문 오류·위치 기반 초기화·미지원 인터페이스 매크로가 있는 C 파일과, include 그래프로
그 헤더에 닿는 TU를 선택한다. compile command가 닿지 않는 진단 경로는 `unmatched`로
남는다. 계획은 소스 루트, config 해시, command ID가 일치할 때만 실행한다.

AST 확인은 해당 TU의 타입·필드 연결 근거다. 소스 색인 전체가 Clang으로 검증됐다는 뜻이 아니다.
타입이 확인된 간접 호출은 같은 구조체·필드의 후보군으로 표시하며, 런타임 객체까지
확정된 연결로 해석하지 않는다.
원시 AST는 요약 성공 후 제거하여 디스크 사용을 제한하고, 요약과 stderr는 보존한다.
대형 AST의 임시 디스크 사용량을 줄일 때 `ast --compress-ast`를 선택할 수 있다.
이 옵션은 원시 JSON을 gzip으로 임시 저장한 뒤 같은 요약기로 읽으며, 성공 시 임시 파일을 제거한다.

### 5. 분석과 조회

```sh
.venv/bin/gkiris analyze --index output/phase1/source-index.json \
  --build output/phase1/build.json --ast output/phase1/ast/manifest.json \
  --output output/phase1/analysis.json
.venv/bin/gkiris summary --analysis output/phase1/analysis.json
.venv/bin/gkiris explain --analysis output/phase1/analysis.json --handler binder_ioctl
.venv/bin/gkiris report --analysis output/phase1/analysis.json --output output/phase1/report.md
```

AST 자료가 없으면 `--ast`를 생략한다. CLI는 성공 0, 항목 미발견 1, 입력/AST 오류 2를 반환한다.
CLI의 AST 함수 근거는 출력 디렉터리 아래 임시 SQLite 색인으로 조회한다.
AST 전체 함수를 Python 메모리에 한꺼번에 올리지 않지만, 소스 색인과 근거 그래프는 여전히 메모리가 필요하다.
작업 완료 또는 예외 정리 시 임시 저장소를 제거한다. 강제 종료 뒤 남은 `.analysis-ast-*`는
최종 증거가 아닌 임시 파일이며 실행 중인 작업이 없음을 확인한 뒤 정리할 수 있다.

등록 경로는 기본적으로 호출별 4,096개, 전체 100,000개의 그래프 상태까지 탐색한다.
`--registration-call-budget`과 `--registration-total-budget`에 양의 정수를 지정해 조정한다.
결과 `registration_search`에 처리 호출 수·발견 상태 수·상한 진단을 기록한다.
영향받는 후보에는 `REGISTRATION_SEARCH_RESOURCE_LIMIT` 사유를 추가하며,
잘린 탐색의 차단 경로만으로 `KNOWN_PATHS_BLOCKED`를 부여하지 않는다.
이미 찾은 경로의 근거와 설정 자체에 의한 제외는 보존한다.
전체 상한에 걸리면 모든 후보의 추가 경로 검토가 필요하다고 보수적으로 표시한다.
정상 종료 코드 0은 이 명시된 범위의 결과 생성 성공이며 모든 경로 탐색 완료를 뜻하지 않는다.

`public_endpoints`는 등록 근거에서 계산한 공개 위치다. `EXACT`만 완성된 파일시스템 경로이며,
`PARENT_UNRESOLVED`, `DYNAMIC_NAME`, `DEVICE_NODE_NOT_PROVEN`은 일부 이름만 확인한 상태다.
Netlink·소켓·파일시스템 형식처럼 원래 경로가 아닌 항목은 `NON_FILESYSTEM_IDENTIFIER`로
구분한다. `ioctl_commands`에는 처리 함수와 직접 helper 사이의 명령 인자 전달, `case` 위치,
UAPI 정의 위치와 `_IO*` 인자가 들어간다. `_IOC()` 직접 조립이나 함수 포인터 dispatch를
일반적으로 해석하지는 않는다.

큰 JSON을 행 단위로 조회하고 반복 실행의 변경분만 반영하려면 SQLite 저장소를 사용한다.

```sh
.venv/bin/gkiris analysis-store --analysis output/phase1/analysis.json \
  --output output/phase1/analysis.sqlite3 --jsonl output/phase1/analysis.jsonl
```

`candidates`, `registration_paths`, `endpoints`, `ioctl_commands` 테이블을 후보 ID 기준으로
upsert한다. 결과 요약은 `inserted`, `updated`, `unchanged`, `removed`를 구분한다.

새로 만드는 모든 JSON은 `schema: gki-surface/2`와 `kind`를 가진다. v1 입력은
호환 가능한 문서만 읽을 때 v2로 변환한다. 입력 파일 해시가 없는 구형
`probe_report`처럼 결론을 다시 계산할 수 없는 문서는 변환을 거부한다. 파일로
변환하려면 입력과 다른 출력 경로를 지정한다.

```sh
.venv/bin/gkiris schema-upgrade --input old.json --output current.json
```

분석기는 AST의 소스 루트·설정 해시·명령 ID/파일/소스 해시/모듈 구분을
빌드 입력과 대조한다. 명령이 다르면 입력 오류로 중단한다. 개별 AST 근거는
해당 명령의 TU와 근거 파일 해시가 색인 및 현재 소스와 일치할 때만 사용한다.
분석 결과의 인터페이스와 시스템 콜 `source.sha256`은 결과 생성 시 읽은
소스 파일의 해시다. 이 검사는 AST에 포함된 모든 헤더의 동일 출처나
빌드 산출물과의 동일 실행을 증명하지 않는다. 여러 실행을 결합할 때는 각 run의
`run-record.json`, 입력 build 해시, 명령 ID, 완료 상태를 `ast-merge`가 다시 검사한다.

## 실기기에서 직접 열기 확인

연결된 Android 기기가 있으면 `collect`로 `/dev`와 기기 빌드 ID를 수집한다.
`examples/probes-shell-smoke.json`을 복사해 대상 후보의 `target_id`와 경로를
원본 분석에서 확인한 값으로 채운다. 현재 프로브가 실행하는 연산은 지정한
주체의 `openat`과 `getpid`다. 대상 장치의 `read`·`write`·`ioctl`은 실행하지 않는다.

```sh
.venv/bin/gkiris collect --serial DEVICE_SERIAL \
  --output-dir output/device-snapshot
.venv/bin/gkiris probe-build --cc /path/to/android-target-clang \
  --output output/device-probe-runner
.venv/bin/gkiris probe-predict \
  --catalog output/device-probes.json --snapshot output/device-snapshot/snapshot.json \
  --output output/device-prediction.json
.venv/bin/gkiris probe-run \
  --snapshot output/device-snapshot/snapshot.json \
  --catalog output/device-probes.json --prediction output/device-prediction.json \
  --runner output/device-probe-runner --build output/phase1/build.json \
  --vmlinux /path/to/same-build/vmlinux --serial DEVICE_SERIAL \
  --confirm-precondition PROBE_ID --output-dir output/device-run
.venv/bin/gkiris probe-report \
  --catalog output/device-probes.json --snapshot output/device-snapshot/snapshot.json \
  --run output/device-run/run.json --prediction output/device-prediction.json \
  --analysis output/phase1/analysis.json --build output/phase1/build.json \
  --vmlinux /path/to/same-build/vmlinux --linkage output/phase1/linkage.json \
  --output-dir output/device-report
.venv/bin/gkiris analysis-enrich \
  --analysis output/phase1/analysis.json \
  --probe-report output/device-report/report.json \
  --probe-run output/device-run/run.json \
  --output output/phase1/analysis-with-device.json
```

`probe-run`은 각 프로브의 선행 조건을 확인한 ID만 실행한다. 실행 빌드가
일치하지 않거나 ELF 처리 함수 포함, 원본 프로브 출력, 주체가 검증되지
않으면 `runtime_observations.state`는
`OBSERVATION_NOT_ATTRIBUTED_TO_CANDIDATE`다. 모든 근거가 일치할 때에도
성공 또는 실패는 그 주체가 그 시점에 그 `/dev` 경로를 연 결과만 뜻한다.
위 순서를 한 번에 실행하려면 `scripts/run-device-open-check.sh --help`에서
인자를 확인한다. 스크립트도 검토한 카탈로그와 명시한 프로브 ID가 필요하다.

## 결과 상태 읽기

| 축 | 주요 상태 | 의미 |
|---|---|---|
| 빌드 | COMPILED | 내용 해시가 일치하는 컴파일 명령이 있음. 최종 링크 생존 증명은 아님 |
| 빌드 | SELECTED / EXCLUDED / UNKNOWN | 지원 Kbuild 조건의 선택·제외·미해결 |
| 연결 | SOURCE_CANDIDATE / CLANG_CONFIRMED | 문법 후보와 Clang 타입 확인을 구분 |
| 연결 | EXCLUDED_BY_CONFIG / NULL / CLANG_NULL | 설정 분기 제외 또는 해당 콜백 슬롯이 비어 있음 |
| 등록 | CONDITIONAL / PATH_FOUND | 정적 경로를 찾음. 실행 성공을 의미하지 않음 |
| 등록 | KNOWN_PATHS_BLOCKED | 찾은 경로가 설정 또는 스텁으로 차단됨. 다른 경로 부재 증명은 아님 |
| 등록 | UNKNOWN | 호출자·연결·조건을 해석하지 못함 |
| 구현 | SOURCE_TRIVIAL_STUB / CLANG_TRIVIAL_STUB | 빈 본문·부작용 없는 상수 반환 같은 제한된 스텁 근거 |

일반 오류 반환 함수를 스텁으로 취급하지 않는다. `COMPILED`와 파일 심볼의 존재만으로
최종 바이너리 포함이나 실제 기기 등록을 확정하지 않는다.

## 분석 범위와 한계

- 일반 Make 언어 전체를 구현하지 않는다. 복잡한 변수 확장/조건부 make는 미확인이다.
- 구조체·함수 간 연결은 지원 규약에 한정된다. 별칭 덮어쓰기, arbitrary pointer arithmetic,
  함수 포인터 집합, 동적 할당 객체의 완전한 points-to 분석은 수행하지 않는다.
- 소스 함수 그래프는 모델 관련 파일에서 수집한다. 경로 탐색은 일반 함수별 최대 8경로,
  등록 호출을 직접 담은 함수별 최대 32경로,
  깊이 24, 객체 연결 깊이 12, 인자 추적 깊이 6으로 제한하며 상한 도달을 보고한다.
- 순환이나 상한·미지원으로 경로를 찾지 못해도 등록 불가능으로 판정하지 않는다.
- syscall ELF 연결과 전체 AST·독립 검토는 검증한 GKI 빌드에 한정된다.
  다른 빌드에서는 해당 입력을 다시 수집·대조해야 하며 범용 간접 호출 해소는 수행하지 않는다.

이 문서의 명령은 재현 절차이며, 실제 실행 여부·성공 여부는 결과 JSON과 검증 기록으로 확인한다.
