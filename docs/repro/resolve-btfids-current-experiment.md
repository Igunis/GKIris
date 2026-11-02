# 현재 조건의 resolve_btfids 최소 빌드·ELF 처리 실험

실험일: **2026-10-27**. 분석기 `t0uch3`, HEAD `8ecbcc8b68b64e1d1ecb457a5ba0bcdf1df96755`에서 진행했다.
이 실험은 현재 기준 소스의 호스트 도구를 별도로 빌드하고 실제 BTF ID 처리를 관찰한 것이다.
[과거 실패 조사](resolve-btfids-investigation.md)의 원본 로그·수정 13개를 복원한 실험은 아니다.

**결과:** 실험용 소스 복사 범위를 보완한 뒤 새 컴파일·링크가 성공했다. 기존 도구 사본과 새 도구 모두
검증할 BTF ID가 있는 ELF 사본을 처리했다. 필요한 복사 입력을 보완한 세 번째 시도에서는 추가 빌드·처리 오류가
관찰되지 않았다. 과거 실패 원인은 여전히 미확정이므로 [TODO 1번](../../TODO.md)은 완료로 체크하지 않는다.

## 입력과 확인한 조건

| 항목 | 사용한 입력·관찰 범위 |
|---|---|
| 소스 | 고정 common `6612ef9d0b09420469e261578372ab3cc9aa9cf1`. 실험 시작 시 Git 변경 없음 |
| 기존 성공 근거 | `run-003`의 명령·종료 코드 0·설정·보존 산출물과 호스트 도구 `.cmd` |
| 컴파일러·빌드 도구 | 고정 Android Clang 17.0.2(`r487747c`), `ld.lld`, `llvm-ar`, prebuilt make |
| 빌드 환경 | 보존된 `kernel_aarch64_env.sh`의 `HOSTCC`, `HOSTCFLAGS`, `HOSTLDFLAGS`, PATH·라이브러리 경로 |
| 설정 | 성공한 `final.config`의 BPF·BTF 설정을 출처로 보존. 독립 호스트 Makefile은 커널 `.config`를 소비하지 않음 |
| 소스·출력 배치 | 필요한 소스의 새 복사본과 매번 비어 있는 새 `OUTPUT`. 기존 오브젝트·libbpf·libsubcmd 아카이브 재사용 없음 |
| 외부 입력 | 고정 sysroot·libelf·zlib 등 prebuilt 라이브러리는 읽기 전용으로 재사용 |
| 현재 파일시스템 | 새 실험 디렉터리에서 대소문자가 다른 파일 두 개가 독립적으로 생성됨. 현재 mount 정보도 기록 |

라이브러리의 링크 입력과 실행 시 로딩 대상을 구분했다. sysroot의 링크용 zlib는 1.2.7이고,
실제 실행 시에는 호스트 zlib 1.2.11·glibc 2.35와 고정 libelf·libc++ 등이 로딩됐다.
각 파일의 실제 대상·SHA-256과 로더 조회를 기록했다. libelf에 관찰하지 않은 패키지 버전 번호를 붙이지 않았다.
현재 호스트 라이브러리의 버전·해시까지 `run-003` 당시와 같다고 확인한 것은 아니다.

## 원래 확인한 조건과 새로 선택한 조건

보존된 `.main.o.cmd`는 Clang·sysroot·가상 include 경로와 헤더를 가리킨다.
`.resolve_btfids-in.o.cmd`는 본체 오브젝트 6개를 `ld.lld -r`로 합치는 명령이다.
컴파일 DB에는 호스트 `resolve_btfids` 명령이 없으므로 이 두 기록과 원래 Makefile·저장 환경을 사용했다.
성공 당시 최종 호스트 링크의 전체 argv를 별도 실행 로그로 확보한 것은 아니다.

- 원래 `.cmd`의 sandbox 경로는 현재 존재하지 않는다. 저장 환경의 `$PWD`를 현재 execroot로 바꾸고,
  sysroot·가상 헤더·링크 디렉터리의 실제 대상과 해시를 확인했다. 옛 sandbox 자체를 복원했다고 주장하지 않는다.
- 도구 본체와 libbpf·libsubcmd·fixdep은 새 출력에서 생성했다. sysroot·prebuilt 동적 라이브러리까지
  새로 빌드한 것은 아니다.
- 독립 make의 최종 링크는 `KBUILD_HOSTLDFLAGS`를 사용한다. 커널 최상위 Makefile의
  `HOST_LFS_LDFLAGS + HOSTLDFLAGS` 관계를 확인하고 저장된 `HOSTLDFLAGS`를 전달했다.
  현재 보존 PATH의 `getconf LFS_LDFLAGS` 출력은 빈 값이었다(`host-lfs-flags.json`).
  과거 실패 당시의 getconf 출력은 확보하지 못했다.
- 새로 선택한 조건은 커널 최상위 빌드를 생략한 호스트 도구 단독 타깃, 소스 복사 범위,
  새 출력·임시 디렉터리와 `LANG=C`·`LC_ALL=C`이다. 단계별 컴파일러·링커 설정은 유지했다.
  경고·최적화 등 각 Makefile이 붙인 실제 인자는 V=1 출력과 프로세스 기록을 기준으로 한다.

이번 실행 명령의 구조는 다음과 같다. 이는 이번 실험의 요약이며 과거 실패 실행 명령이 아니다.
정확한 argv·cwd·환경·시각·종료 코드는 각 명령 JSON에 남아 있다.

```sh
"$FIXED_MAKE" -C "$SOURCE_COPY/tools/bpf/resolve_btfids" "OUTPUT=$NEW_OUTPUT/" V=1 \
  HOSTCC=clang HOSTLD=ld.lld HOSTAR=llvm-ar CC=clang LD=ld.lld AR=llvm-ar \
  "HOSTCFLAGS=$RECORDED_HOSTCFLAGS" "HOSTLDFLAGS=$RECORDED_HOSTLDFLAGS" \
  "KBUILD_HOSTLDFLAGS=$RECORDED_HOSTLDFLAGS"
```

## 최소 빌드의 세 번 시도

| 시도 | 최초 실제 오류·변경 조건 | 결과 |
|---|---|---|
| 1 | 실험 복사본의 `tools/include/uapi/asm/errno.h`가 참조하는 `../../../arch/x86/include/uapi/asm/errno.h`가 빠짐 | libbpf 컴파일 실패, make 종료 코드 2 |
| 2 | 같은 입력에 위 헤더 하나만 복사. 다음으로 `../../../arch/x86/include/uapi/asm/bitsperlong.h` 누락 확인 | libbpf 컴파일 실패, make 종료 코드 2 |
| 3 | 컴파일러·링커 인자는 유지하고 원래 `tools/arch/x86/include`의 입력 범위를 복사해 완성 | 새 소스·출력에서 도구 컴파일·링크 성공, 종료 코드 0 |

첫 두 오류는 **이번 실험에서 소스를 부분 복사하면서 생긴 준비 오류**다. 원본 기준 트리에는 해당 헤더가
존재했다. 이를 과거 `resolve_btfids` 실패의 재현이나 새 기준 소스 자체의 결함이라고 해석하지 않는다.
native x86 헤더가 필요한 이유는 이 도구가 ARM64 커널을 대상으로 하더라도 x86-64 호스트에서 빌드·실행되기 때문이다.

로그의 첫 실제 진단은 위 헤더의 `file not found`다. 뒤따른 `1 error generated`, 하위 make의
`Error 1`, 상위 make의 `Error 2`는 그 실패의 전파다. 서로 별개의 원인으로 세지 않는다.
각 실패한 소스·출력은 보존하고 다음 시도는 새 디렉터리에 만들었다. 세 번째 소스 복사본은 총 381개 파일이며,
최초 350개에서 native 헤더 31개를 추가한 범위다. 원본 파일이나 커널 설정을 고치지 않았다.
보조 추적기 점검은 샌드박스의 ptrace 제한으로 한 번 실패해 허용된 실행 범위에서 추적했다.
이 수집 도구의 권한 오류도 컴파일러·링커·`resolve_btfids`의 오류와 구분한다.

| 도구 | 크기 | SHA-256 |
|---|---:|---|
| 기존 성공 도구의 사본 | 677,024바이트 | `d52e99c1110b6216418aa43b9b570d2ebf4e1e4db1c28a4f50399fda4c5c37b6` |
| 새 컴파일·링크 도구 | 679,464바이트 | `6d34e49d1dfa84f8c7031fab2e7bd33dff6c3122d844098e638c6643a0dcf3de` |

두 실행 파일의 바이트가 같다고 주장하지 않는다. 아래에서는 동일하게 준비한 ELF에 대한 실제 처리 결과를 비교했다.

## 검증할 ID가 있는 ELF 사본의 처리

입력의 출처는 기존 성공한 `vmlinux`이며 크기는 348,649,224바이트다. 원본을 도구에 전달하지 않았다.
원본에는 `.BTF` 5,677,794바이트, `.BTF_ids` 740바이트와 실제 BTF ID 심볼이 있다.
타입 정보에서 131,632개의 BTF 항목을 읽어 ID와 이름·종류의 대응을 검사했다.

원본은 이미 ID 처리가 끝난 ELF이므로 그대로 다시 실행하면 의미 있는 쓰기가 없을 수 있다.
새 사본에서 실제 ID 119개 위치의 4바이트 값을 0으로 초기화하고 SET8의 ID·플래그 짝을 원래 심볼 배치에
맞춰 준비했다. SET 헤더와 사용되지 않는 0 슬롯은 유지했다. 이 준비 입력은 **이번 검증을 위해 만든 파생 입력**이며
과거 실패 입력이나 커널 링크 직후의 원본 미처리 ELF를 확보한 것이라고 표현하지 않는다.

| 관찰 | 기존 도구 사본 | 새 빌드 도구 |
|---|---|---|
| 프로세스 추적을 켠 실행 | 종료 코드 0 | 종료 코드 0 |
| 추적 없이 추가 실행 | 종료 코드 0 | 종료 코드 0 |
| 검증한 내용 | 실제 ID 119개, SET 3개·SET8 8개 그룹의 ID·정렬·플래그 | 동일 |
| 실제 바뀐 바이트 | 298바이트, 모두 `.BTF_ids` 안 | 동일 |
| `.BTF_ids` 밖의 내용·파일 크기 | 유지 | 유지 |
| 처리 후 전체 ELF | 보존된 성공 원본과 바이트 단위 동일 | 보존된 성공 원본과 바이트 단위 동일 |

SET 내부 슬롯은 처리 중 정렬되므로 정렬 전 심볼의 위치만으로 최종 이름·ID 대응을 판단하지 않았다.
단독 ID와 그룹의 BTF 이름·종류·멤버·정렬 결과를 대조하고 SET8 플래그의 짝도 검사했다.
예를 들어 단독 `bpf_map` ID는 준비 입력의 0에서 6438로, `bpf_prog` ID는 0에서 6398로 채워졌다.
따라서 도움말 실행이나 검사할 ID가 없는 입력의 종료 코드만으로 성공을 판단한 것이 아니다.

| ELF 단계 | SHA-256 |
|---|---|
| 원본 성공 ELF와 처리 후 각 사본 | `e9b14175b7d5b5599c0461a0c17a6425fa88b9a91cdd0d2f1f16cfabb878cf42` |
| 실제 ID를 초기화한 준비 입력 | `7b42c72b52c70fe457f665dd34021125ad243f51774ec354653381ca040ece34` |

## 증거와 확인 범위

로컬 증거 식별자는 `resolve-btfids-current-20261027-ogh66szn`이며 분석기의 Git 제외 `output/` 아래에 있다.
개인 절대경로·원시 로그·소스 사본·도구·ELF는 Git에 넣지 않는다.

| 자료 | 확인할 내용 |
|---|---|
| `start.json`, `inventory-git-records.json` | 시작 시 분석기·커널 Git 상태와 기존 미커밋 문서의 해시 |
| `build-inputs-before.json`, `build-conditions.json`, `attempt2-inputs.json`, `attempt3-inputs.json` | 원본/복사 소스·설정·도구·라이브러리 해시와 단계별 입력 범위 |
| `current-tool-versions.json`, `inventory-tool-library-paths.json`, `host-lfs-flags.json`, `filesystem.json` | 실제 도구·링크 입력·현재 host flags·파일시스템 관찰 |
| `build-result.json`, `build-attempt2-result.json`, `build-attempt3-result.json` | 빌드 시도별 argv·cwd·시각·종료 코드와 stdout/stderr 참조 |
| `commands/`, `commands-index.json`, `build-attempt3.process-trace.log` | 명령별 기록·V=1 출력과 하위 exec/chdir/종료 관찰. 첫 실패 시도의 개별 자식 시각은 관찰하지 않았으며 전체 make 시각과 verbose 명령을 보존 |
| `elf-input-analysis.json`, `elf-preparation.json`, `btf-expected-ids.json` | ELF 구조·실제 검증 ID·새 파생 입력의 준비 내용 |
| `elf-results.json`, `elf-existing-result.json`, `elf-rebuilt-result.json`, 각 ELF process trace | 기존/새 도구의 추적 실행·로드 라이브러리·변경 위치와 검증 결과 |
| `native-results.json`, `native-existing-result.json`, `native-rebuilt-result.json`, `runtime-libraries-before-native.json` | 추적 없는 추가 실행과 실제 로더·호스트 런타임 입력 |
| `preservation.json`, `summary.json`, `new-build-artifacts.json` | 보호 대상 기존 파일 658개의 해시 유지, 고정 저장소 18개 clean, 기존 증거 125개 해시 유지와 새 산출물 집계. 캐시 전체를 다시 해시한 것은 아님 |

이 실험은 독립 호스트 도구와 선택한 파생 ELF의 BTF 처리 검증이다. 전체 커널 재빌드·전체 AST·모든 BTF 입력,
다른 PC·파일시스템의 호환성과 과거 실패 원인은 미검증이다. 시스템 라이브러리를 모두 고정한 배포 묶음도 아니다.
현재 ext4 성공을 과거 대소문자 문제와 연결하지 않는다. 과거 원인 조사에는 원본 실패 로그·실제 명령·수정 13개·당시 입력이 필요하다.
