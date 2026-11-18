# GKI 설정 기반 인터페이스 분석기

> 최신 sky 검수 상태·입력/색인 해시·지원 한계는 별도 현재 문서를 따른다. 물리 행 수정은 독립 승인됐다.
> [현재 인계](sky-final-handoff.md) · [개인 1차 기준 대조](sky-phase1-acceptance.md). 개인 기준 대조는 [독립 검수](evidence/phase1-final-20261029/REVIEW.txt) 통과. [쉬운 제출 요약](sky-submission.md).

## 현재 구현과 해석 범위

`gki-surface`는 ARM64 GKI 소스의 인터페이스 후보, 설정 조건, 처리 함수,
등록·생성 경로를 JSON으로 정리하는 Python CLI다. 실행 중인 기기의 등록 성공이나
특정 앱의 접근 권한을 판정하지 않는다.

소스 전체의 비활성 분기를 보존하는 Tree-sitter 색인과, 명시적으로 선택한 빌드의
Clang AST 확인을 분리한다. 빌드되지 않은 후보도 제외 근거 또는 미확인 상태로 남긴다.
필드 이름만 검색하지 않고 구조체 타입과 연산 필드를 함께 식별한다.

대규모 색인은 `--cache output/phase1/index-cache.sqlite3`로 중간 파싱 결과를 보존하고
같은 소스·추출기에서 재시작할 수 있다. 소스·추출 규칙이 바뀌면 해당 항목을 재분석한다.

### 구현된 모델

- 파일·문자 장치·익명 FD: `file_operations`, misc/cdev 등록, 익명 FD 생성, fops 교체.
- 특수 inode: `init_special_inode`의 조건부 `inode->i_fop` 대입과 선택된 VFS 연산 객체를 소스 생성 경로로 연결. 실제 inode·장치 존재는 런타임 조건.
- 블록 장치: `block_device_operations`, disk 등록 및 필드 대입.
- 소켓: `net_proto_family`, `proto_ops`, `proto`, `inet_protosw` 연결.
- procfs·seq·debugfs: 파일/연산 등록과 콜백, 일부 선언 매크로.
- sysfs·configfs: 속성·그룹·타입 컨테이너와 show/store 및 바이너리 콜백.
- sysctl: ctl_table의 proc_handler와 등록 함수·설정별 스텁.
- Netlink: family/ops, kernel_cfg, rtnetlink 등록과 콜백.
- 시스템 콜: ARM64 native/AArch32 테이블의 번호·엔트리·분기. 별도 `syscall-link`로
  동일 빌드의 최종 ELF 슬롯 대상과 정적 `-ENOSYS` 본문을 검증한다. 나머지 함수 의미와
  기기에서의 호출 가능성은 별도로 확인해야 한다.

구현된 모델은 각 계열의 모든 등록 관용구를 지원한다는 뜻이 아니다.
명령 코드·인자 구조·취약점 탐지·권한 판정·외부 벤더 모듈은 대상 밖이다.

## 설치와 시험

Windows PowerShell이 아니라 WSL Ubuntu에서 실행한다. 기존 커널 소스는 수정하지 않는다.

```sh
cd /mnt/d/ssa_android_kernel/gki-surface-analyzer
python3 -m venv .venv
.venv/bin/python -m pip install -e .
GKI_TEST_CLANG="$PWD/../environ/android-kernel-gki/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang" \
  .venv/bin/python -m unittest discover -s tests -v
```

`python3 -m venv`가 실패하면 Ubuntu의 대응 `python3-venv` 패키지가 필요하다.
툴체인에 포함된 Python 3.10은 이 환경에서 SSL을 사용할 수 없었으므로 의존성 설치에는
시스템 Python 3.12의 가상환경을 사용했다.

`tests/fixtures/mini`는 순수 시험용 소스다. 시스템 콜 번호·등록 조건 시험 결과를
실기기 접근 성공이나 커널 전체 정확도로 해석하면 안 된다.

## 사용 순서

### 1. 기준 빌드

```sh
cd /mnt/d/ssa_android_kernel/environ/android-kernel-gki
taskset -c 1 nice -n 19 ionice -c 3 tools/bazel run --jobs=1 //common:kernel_aarch64_compile_commands -- \
  /mnt/d/ssa_android_kernel/gki-surface-analyzer/output/phase1/compile_commands.json
```

이 명령은 실제 빌드를 수행한다. `compile_commands.json`이 없으면 성공한 것으로
간주하지 않는다. 필요하면 공식 `--config=local --cache_dir=/tmp/gki-surface-cache-20261016`
옵션으로 별도 Linux 캐시를 사용한다. `--config=fast`는 설정을 바꿀 수 있으므로 기준
빌드 대신 암묵적으로 사용하지 않는다. 현재 체크아웃은 대소문자 구분이 없는 Windows
드라이브에 있어 완전한 빌드 재현에 문제가 있을 수 있다.

### 2. 전체 소스 색인

```sh
cd /mnt/d/ssa_android_kernel/gki-surface-analyzer
.venv/bin/gki-surface index --source ../environ/android-kernel-gki/common \
  --workers 1 --cache output/phase1/index-cache.sqlite3 \
  --output output/phase1/source-index.json
```

C/H, Kbuild/Makefile/Kconfig, syscall table, Rust/assembly 파일을 조사·해시한다.
`--workers`의 기본값도 1이다. 병렬 실행이 필요한 환경에서는 명시적으로 늘릴 수 있다.
프로세스 워커를 시작할 수 없는 환경에서는 요청한 `--workers` 수와 관계없이
순차 파싱으로 전환한다. 결과의 파일별 상태와 오류는 동일하게 기록한다.
다른 아키텍처와 호스트 도구는 대상 외로, Rust/assembly 의미 분석은 미지원으로 표시한다.
지원 패턴이 없는 C/H 파일에는 `NO_MODELED_INTERFACE_PATTERN`을 기록한다.
이는 그 파일에 인터페이스가 절대 없다는 증명이 아니다.
읽기 또는 파싱 자체가 실패한 파일은 오류를 JSON에 보존하고 CLI 종료 코드 2를 반환한다.
부분 색인이 생성돼도 정상 색인 완료로 간주하지 않는다.

### 3. 빌드 입력 수집

```sh
.venv/bin/gki-surface build-import --source ../environ/android-kernel-gki/common \
  --config /absolute/path/to/final/.config \
  --compdb output/phase1/compile_commands.json \
  --artifact /absolute/path/to/vmlinux \
  --output output/phase1/build.json
```

`--artifact`는 반복할 수 있다. `--compdb`와 `--artifact` 없이 설정만 수집할 수도 있지만,
결과는 `BUILD_NOT_VERIFIED`다. defconfig/fragment만 있을 때는 반드시
`--config-kind fragment`를 지정한다. 이때 없는 설정을 `n`으로 단정하지 않는다.
Git HEAD, 변경 목록과 diff를 수집하며, 색인에는 조사한 모든 소스의 내용 해시를 보존한다.

제공된 산출물과 모듈 목록은 다음 명령으로 별도 수집한다. 이 명령은 커널을 빌드하지 않는다.

```sh
.venv/bin/gki-surface inventory --build output/phase1/build.json \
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
.venv/bin/gki-surface inventory-link --build output/phase1/build.json \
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

ARM64 syscall 테이블은 `arch/arm64/kernel/sys.c`와 `sys32.c`의 성공한
Clang 전처리 실행 기록이 있을 때 최종 ELF와 대조할 수 있다.

```sh
.venv/bin/gki-surface syscall-link --build output/phase1/build.json \
  --native-evidence /absolute/path/to/native/run-evidence.json \
  --compat-evidence /absolute/path/to/compat/run-evidence.json \
  --analysis output/phase1/analysis.json --output output/phase1/syscall-link.json
```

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
.venv/bin/gki-surface ast --build output/phase1/build.json \
  --file drivers/android/binder.c --output-dir output/phase1/ast
```

`--file`을 생략하면 compilation database의 모든 항목을 처리한다. 각 TU의 성공·실패와
진단을 보존한다. 임의 shell 명령은 실행하지 않으며, Clang 명령에서 object/의존성 파일
출력 옵션을 제거한다. 플러그인과 response file은 자동 재실행하지 않는다.
생성 헤더와 컴파일 작업 디렉터리가 유지되어 있어야 한다.

AST 확인은 해당 TU의 타입·필드 연결 근거다. 소스 색인 전체가 Clang으로 검증됐다는 뜻이 아니다.
타입이 확인된 간접 호출은 같은 구조체·필드의 후보군으로 표시하며, 런타임 객체까지
확정된 연결로 해석하지 않는다.
원시 AST는 요약 성공 후 제거하여 디스크 사용을 제한하고, 요약과 stderr는 보존한다.
대형 AST의 임시 디스크 사용량을 줄일 때 `ast --compress-ast`를 선택할 수 있다.
이 옵션은 원시 JSON을 gzip으로 임시 저장한 뒤 같은 요약기로 읽으며, 성공 시 임시 파일을 제거한다.

### 5. 분석과 조회

```sh
.venv/bin/gki-surface analyze --index output/phase1/source-index.json \
  --build output/phase1/build.json --ast output/phase1/ast/manifest.json \
  --output output/phase1/analysis.json
.venv/bin/gki-surface summary --analysis output/phase1/analysis.json
.venv/bin/gki-surface explain --analysis output/phase1/analysis.json --handler binder_ioctl
.venv/bin/gki-surface report --analysis output/phase1/analysis.json --output output/phase1/report.md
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

모든 JSON은 `schema: gki-surface/1`과 `kind`를 가진다.
분석기는 AST의 소스 루트·설정 해시·명령 ID/파일/소스 해시/모듈 구분을
빌드 입력과 대조한다. 명령이 다르면 입력 오류로 중단한다. 개별 AST 근거는
해당 명령의 TU와 근거 파일 해시가 색인 및 현재 소스와 일치할 때만 사용한다.
분석 결과의 인터페이스와 시스템 콜 `source.sha256`은 결과 생성 시 읽은
소스 파일의 해시다. 이 검사는 AST에 포함된 모든 헤더의 동일 출처나
빌드 산출물과의 동일 실행을 증명하지 않는다. 전체 실행 출처 검증은
[AST 실행 기록과 결합 계약](repro/ast-run-record.md)을 따른다.

## 상태의 의미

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

## 알고리즘 경계

- 일반 Make 언어 전체를 구현하지 않는다. 복잡한 변수 확장/조건부 make는 미확인이다.
- 구조체·함수 간 연결은 지원 규약에 한정된다. 별칭 덮어쓰기, arbitrary pointer arithmetic,
  함수 포인터 집합, 동적 할당 객체의 완전한 points-to 분석은 수행하지 않는다.
- 소스 함수 그래프는 모델 관련 파일에서 수집한다. 경로 탐색은 함수별 최대 8경로,
  깊이 24, 객체 연결 깊이 12, 인자 추적 깊이 6으로 제한하며 상한 도달을 보고한다.
- 순환이나 상한·미지원으로 경로를 찾지 못해도 등록 불가능으로 판정하지 않는다.
- 실제 바이너리의 syscall weak-alias/링크 검증, 범용 간접 호출 해소, 전체 커널 Clang
  검증과 독립 검토 데이터셋은 아직 완료 여부를 별도 확인해야 한다.

이 문서의 명령은 재현 절차이며, 실제 실행 여부·성공 여부는 결과 JSON과 검증 기록으로 확인한다.
