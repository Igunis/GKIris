# TODO touch 1번: 과거 resolve_btfids 실패 조사

조사일: **2026-10-27**. 분석기 브랜치 `t0uch3`, HEAD `8ecbcc8b68b64e1d1ecb457a5ba0bcdf1df96755`에서 시작했다.
조사 범위는 과거 `bpf/resolve_btfids` 실패 원인 확인이다. 제품 코드와 커널 설정은 변경하지 않았다.

**결론: 원인 미확정, TODO 1번 미완료.** 과거 문서의 실패 요약과 명령 예시는 찾았지만,
원본 실패 로그·실제 실패 명령·커널 로컬 수정 13개의 diff·당시 최종 설정과 도구 증거는 확보하지 못했다.
최초 실제 오류와 그 결과로 발생한 후속 오류를 구분할 수 없다. 새 환경의 성공으로 과거 원인을 확정하지 않는다.

이 문서는 첫 단계의 과거 자료 검색 결과다. 같은 날 후속 [현재 조건 최소 빌드·실행](resolve-btfids-current-experiment.md)을
별도로 수행했다. 소스 사본의 헤더 누락을 보완한 뒤 새 도구 빌드와 ELF 복사본의 실제 ID 처리가 성공했지만,
아래의 과거 원인 미확정 상태와 원본 자료 확보 조건은 유지한다.

## 문서대로 새 환경을 준비했는데도 원인이 미확정인 이유

[초기 절차](../phase1-analyzer.md#1-기준-빌드)는 같은 커널과 빌드 타깃을 준비하는 출발점이다.
그 문서에는 당시 실행의 원본 로그나 수정 13개의 실제 내용이 포함돼 있지 않다.
커널 커밋·Clang 버전 이름·최상위 타깃이 같아도, 로컬 수정·설정·다른 도구 저장소·실행 경로와
캐시가 다르면 동일한 빌드 입력을 복원했다고 할 수 없다.

| 항목 | 초기 phase1 실패에 남은 자료 | 새 고정 환경에서 확인한 자료 |
|---|---|---|
| 커널 | 문서상 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`와 로컬 수정 13개 | 같은 common 커밋. `run-003`의 18개 저장소 실행 전후 기록은 깨끗함 |
| 실행 명령 | `tools/bazel run --jobs=6 //common:kernel_aarch64_compile_commands -- …`라는 문서 예시 | `build.command.json`에 실제 argv·cwd·시작 시각, `build.exit.json`에 실제 종료 코드 0 |
| 설정 | 최종 설정을 기록했다는 서술. 원본 `.config`·build JSON 없음 | `final.config`, 해시 `78d2cbfe7f00fbd663f0096682b6c46a26f367b143da3c330ff85d25d4cc9528` |
| 도구 | Clang 17.0.2를 사용한 시험에 대한 서술. 실패 명령이 사용한 실행 파일·해시 미확보 | 고정 Clang 17.0.2·Bazel `no_version`·JDK 11.0.15의 버전/해시 자료와 저장소 커밋 |
| 경로·파일시스템 | Windows D 드라이브 경로와 대소문자 비구분이라는 문서 서술. 당시 mount/경로별 관찰 기록 없음 | 새 Linux 작업 경로. 성공 당시 preflight의 WSL2·경로·용량 정보, 현재 별도 파일시스템 점검 |
| 결과 | `bpf/resolve_btfids` 생성 단계에서 실패했다는 요약 | 커널 action 실행·타깃 성공 로그·DB·호스트 도구 산출물. 이전 캐시 재사용 |

위 왼쪽 열의 명령은 **실제 실패 때 그대로 실행됐다고 확인한 명령이 아니다**.
문서의 `--config=local --cache_dir=/tmp/gki-surface-cache-20261016`도 선택적 제안이며 사용 여부는 미확인이다.
새 구성의 공식 출처와 고정 범위는 [manifest-origin.md](manifest-origin.md)를 따른다.

## 검색 범위와 확보 여부

아래는 실제로 확인한 범위다. 접근하지 못한 디스크나 디렉터리에 원본이 없다고 결론 내리지 않는다.
공유 문서의 경로는 프로젝트 식별자이며 개인 홈 디렉터리에 고정한 실행 경로가 아니다.

| 검색 범위 | 결과와 한계 |
|---|---|
| 분석기 Git 이력·초기 커밋 `e0e4bba`·reflog·미도달 객체 | 최초 문서부터 실패 요약이 존재. `output/phase1/`은 처음부터 Git 제외. 객체 이름과 미도달 59개 객체 중 blob 24개도 확인했으나 원본 로그·옛 build JSON·13개 patch 없음 |
| 분석기 `output/`의 JSON·로그 후보 | 기존 대표 AST·결합기 검증 자료. 옛 `output/phase1/` 없음 |
| `environ/android-kernel-gki/common` | 현재 HEAD는 `6612ef9…`, Git 변경·stash 없음. reflog는 해당 커밋 체크아웃 기록뿐이며 루트 `.config`·`out/` 없음. 과거 수정 상태가 아님 |
| `environ/gki-evidence/run-001`~`run-003`, 새 baseline·출력 | 새 다운로드·보조 프로그램 중단·빌드 성공 기록 확보. 과거 phase1 실패 원문과 구분 |
| `GKI/notes`, `GKI/runtime`, `GKI/kernel/pixel7` | 앞의 두 디렉터리는 비어 있음. pixel7은 별도 커밋 `8769cc4…`의 pantah 성공 기록으로 이번 과거 실패와 연결되지 않음 |
| `kernel/`의 로그·설정·patch 후보 | Linux 5.10.239·6.2.12·6.3-rc6 등 다른 입력과 KUnit 샘플 로그. 해당 과거 실패와 연결되는 원본 없음 |
| 원래 D 드라이브 작업 경로·문서의 임시 캐시 | 현재 D 드라이브 마운트와 해당 경로가 없고 문서의 임시 캐시도 없음. Windows에서 원래 프로젝트 경로를 직접 읽기 전용 조회한 결과도 종료 코드 1, 경로를 찾을 수 없음 |
| 접근 가능한 C 드라이브의 동일 프로젝트 후보·Bash 이력의 관련 명령 | 원래 프로젝트 후보 경로·실패 실행 원문 미발견. 일부 Windows 사용자 경로는 권한 거부. Windows 디스크 전체를 검색한 것은 아님 |

파일 검색은 `rg --files --hidden --no-ignore`로 로그·JSON·diff·patch·설정 등 후보를 찾고,
`resolve_btfids`, `6612ef9`, `ssa_android_kernel` 등의 내용을 대조했다. Git 객체는 별도로 읽기 전용 검사했다.
모든 캐시·sandbox·바이너리와 Windows 디스크 전체를 무차별 내용 검색하지 않았다.

현재 같은 커밋의 깨끗한 소스가 있다는 것은 확인했다. 원래 13개 파일의 이름·diff·미추적 파일을
복구한 것은 아니며, 이번 조사에서 기존 변경을 삭제하거나 정리하지 않았다.

## 실제로 무엇이 실패했는가

과거 문서상 실패 위치는 `bpf/resolve_btfids` 단계다. 다음 구체적 단계 중 어디인지는 미확정이다.
아래 소스 위치는 고정 common 커밋을 읽어 확인한 구조 설명이며 과거 오류 로그를 대신하지 않는다.

| 단계 | 고정 소스의 근거 | 현재 확인할 수 없는 부분 |
|---|---|---|
| 호스트 도구 준비 | `common/Makefile:1468`~`1472`: BPF·BTF 설정에서 prepare가 도구에 의존 | 당시 어떤 설정·하위 명령에서 실패했는지 |
| 라이브러리·소스 컴파일·링크 | `tools/bpf/resolve_btfids/Makefile:32`~`87`: libbpf·libsubcmd 생성과 libelf·zlib 링크 | 헤더·컴파일·라이브러리·링크 중 최초 실제 오류 |
| 완성된 도구의 BTF 처리 | `scripts/link-vmlinux.sh:280`~`282`: 도구를 `vmlinux`에 실행 | 도구 생성은 성공했고 후속 실행이 실패한 상황인지 |

원본 로그가 확보되면 실패 action의 가장 안쪽 컴파일러·링커·도구 진단과 argv부터 찾고,
뒤따르는 make/Bazel 종료 메시지와 분리해야 한다. 지금은 그 순서를 복원할 원문이 없다.

## 새 성공 기록에서 확인한 범위

`run-003/build.command.json`의 실제 명령 형태는 다음과 같다. 변수는 보존된 경로의 역할을 표시한다.
아래 명령을 이번 조사에서 다시 실행하지 않았다.

```sh
# cwd: KLEAF_ROOT
tools/bazel --output_root="$KLEAF_OUTPUT_ROOT" run \
  --jobs=2 --make_jobs=2 --preserve_kbuild_output \
  //common:kernel_aarch64_compile_commands -- "$EVIDENCE_ROOT/compile_commands.json"
```

- 실제 실행: 2026-10-19 한국 시각 14:13:49~14:29:01, 종료 코드 0.
- `build.log:16`~`33`에 커널 action 실행이 있고, 38행에 성공, 39~40행에 DB 작성 기록이 있다.
- DB는 2,873개 항목이다. 이 DB에는 `resolve_btfids` 명령이 0개이며, 호스트 도구 조사에는 별도 `.cmd`가 필요하다.
- 최종 설정은 `CONFIG_BPF=y`, `CONFIG_DEBUG_INFO_BTF=y`, `CONFIG_DEBUG_INFO_BTF_MODULES=y`,
  `CONFIG_PAHOLE_VERSION=123`, `CONFIG_LTO_NONE=y`를 포함한다.
- 보존된 `kbuild_output/tools/bpf/resolve_btfids/resolve_btfids`는 677,024바이트의 x86-64 호스트 ELF다.
  `.main.o.cmd`에는 Clang·Kleaf sysroot·libbpf/libsubcmd 헤더를 사용한 컴파일,
  `.resolve_btfids-in.o.cmd`에는 `ld.lld -r` 명령이 남아 있다.

| 이번에 읽어 확인한 파일 | SHA-256 |
|---|---|
| `resolve_btfids` | `d52e99c1110b6216418aa43b9b570d2ebf4e1e4db1c28a4f50399fda4c5c37b6` |
| `.main.o.cmd` | `ac5b4f4a3cf15555f278daf09c30b75bb3fb60405903927b6eae6e41e4c9d6ba` |
| `.resolve_btfids-in.o.cmd` | `b4f862e17df9cf9e616d981aef60c796ce33167d94e011da07d6f4ce05359d45` |
| `run-003/build.log` | `f7133a83223eb6d058cca1d741655fa11c2588bca05edc5454835cb75b354044` |

이 성공은 이전 출력·캐시를 재사용한 결과이며, 빈 캐시에서 수행한 독립 재현은 아니다.
성공한 모든 하위 명령의 verbose 로그나 최종 호스트 링크의 전체 argv가 보존됐다고 주장하지 않는다.
18개 저장소의 깨끗한 상태는 확인했으며, 릴리스 문자열의 `maybe-dirty`를 과거 수정 13개의 증거로 해석하지 않는다.

`run-002/build-monitor-failure.json`의 `du` 접근 실패는 기록 보조 프로그램의 중단이며,
실제 Bazel 종료 코드는 미확보다. 이를 과거 `resolve_btfids` 오류로 합치지 않는다.
`run-003/tests.*`도 `run-002` 시험 기록의 사본이다. 이번 조사에서 그 시험을 재실행한 것은 아니다.

## 첫 조사의 보조 점검과 보존

**과거 빌드 실패 재현은 실행하지 않았다.** 원래 로그와 변경·설정·도구 입력이 부족해
현재 성공 트리를 다시 빌드해도 과거 실패 원인을 분리할 수 없기 때문이다. 비슷한 인공 오류도 만들지 않았다.

새 조사 디렉터리에서 `CaseProbe`와 `caseprobe`를 배타적 생성 방식으로 각각 만들었다.
두 파일의 inode와 내용이 독립적임을 확인했다. 이는 **현재 그 디렉터리의 대소문자 구분 보조 점검**이다.
현재 `findmnt`는 소스·출력을 ext4로 보여 주지만 읽기 전용 옵션은 이번 샌드박스의 보기다.
과거 D 드라이브의 파일시스템·디렉터리별 대소문자 설정이나 실패 원인을 입증하지 않는다.
성공 당시 preflight에도 파일시스템 종류와 대소문자 실험 결과는 없었다.

`resolve_btfids`를 기존 `vmlinux`에 실행하지 않았다. `main.c:337`·`346`은 입력 ELF를 쓰기 가능한
`O_RDWR`·`ELF_C_RDWR_MMAP`으로 열기 때문에, 향후 실행 재현도 반드시 복사한 입력만 사용해야 한다.
기존 소스·설정·성공 출력·캐시를 수정하지 않았고, 다운로드·패키지 설치·전체 재빌드·AST도 실행하지 않았다.

## 가설과 각각의 확인 방법

아래 항목은 **미검증 가설**이다. 현재 자료로 가능성의 우열이나 원인을 정하지 않는다.

| 가설 | 확인에 필요한 자료와 최소 실험 |
|---|---|
| 소스 수정 13개·빌드 도구 조합 차이 | 원래 diff·미추적 파일·전체 manifest/HEAD를 확보. 같은 설정·도구를 유지한 별도 복사본에서 실패한 하위 명령을 비교 |
| 호스트 헤더·라이브러리·컴파일/링크 도구 조건 | 최초 오류·실제 HOSTCC/HOSTLD·sysroot·라이브러리 경로와 해시 확보. 해당 컴파일 또는 링크만 새 출력 경로에서 실행 |
| BTF 입력·pahole·설정 조건 | 실패가 도구 실행 단계였는지 먼저 확인. 당시 설정·pahole·실패 ELF를 확보한 후 복사한 ELF에서 정확한 명령만 실행 |
| 파일시스템의 대소문자·경로·권한 조건 | 당시 mount/디렉터리 설정·실제 충돌 또는 접근 오류 경로를 확보. 동일 바이트·도구·설정의 최소 명령을 두 파일시스템에서 비교. 새 ext4 빌드 성공만으로 확정하지 않음 |
| 자원 부족·외부 중단 | 원래 종료 코드·시스템 진단·메모리/디스크 기록을 확보. 실제 오류가 이 계열일 때만 해당 작은 명령의 자원을 관찰 |

## 다음 조사 조건과 TODO 상태

우선 원래 D 드라이브 작업 폴더나 백업에서 다음을 확보한다.

1. 처음부터 끝까지의 실패 stdout/stderr, 실제 argv·cwd·종료 코드와 실패 action/하위 명령.
2. common 커밋, 수정 13개의 파일명·내용 diff, 미추적 입력과 다른 프로젝트의 manifest/HEAD.
3. 실패 당시 `.config`·생성 헤더·해시, HOSTCC/HOSTLD/pahole 등의 경로·버전·해시·sysroot.
4. 작업·출력·캐시 경로와 당시 mount/대소문자 설정, 필요하면 실패 입력 ELF와 자원 기록.

확보한 원본은 보존하고, 입력을 대조한 별도 작업 복사본과 새 출력에서 최초 실패 명령부터 시도한다.
전체 커널 재빌드는 최소 명령으로 구분할 수 없는 의존 관계가 확인된 경우에 이유를 정리한 뒤 검토한다.
지금은 그 조건을 충족하지 못했다. **[TODO touch 1번](../../TODO.md)은 체크하지 않는다.**

로컬 조사 증거는 `output/resolve-btfids-investigation-20261027-gnqgd3qz`에 보관한다.
`search-scope.json`, `windows-original-path-check.json`, `filesystem-probe.json`, `protected-before.json`, `preservation.json`으로
검색 범위·현재 보조 실험·입력 보존 확인을 구분한다. 원시 기록·개인 절대경로·대용량 산출물은 Git에 넣지 않는다.
