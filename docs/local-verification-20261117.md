# 로컬 GKI 검증 — 2026-11-17

사용자가 내려받은 `android_gki_kernel/common`을 분석기 `main`의 `c694426`에서 점검했다. 커널 HEAD는 `00ed7c2479b4cbaa697060c41f683f2e3666edea`이며 추적 파일 변경은 없다. 생성 결과는 Git 제외 `output/verification-20261117/`에 보관한다.

## 수정한 실행 문제

- 이 호스트에서는 `ProcessPoolExecutor` 생성은 되지만 첫 `submit()`이 `PermissionError(EPERM)`를 반환한다. 기존 `index --workers 2`는 파싱 대상 파일을 `PARSE_ERROR`로 기록했다. 첫 작업 제출을 확인하고 워커 사용이 불가능하면 순차 파싱으로 전환하도록 수정했다. 작은 fixture에서 실패 3건이 0건으로 바뀌었다.
- ADB 수송 시험이 자식 프로세스에 `SIGKILL`을 보낸 직후 `/proc` 상태를 확인해 간헐적으로 `R`을 관찰했다. 제한 시간 안에 종료 상태를 확인하도록 시험을 보완했다. 제품 코드는 기존의 프로세스 그룹 종료·직접 자식 회수 동작을 유지한다.

## 실제 입력 검증

| 항목 | 결과 |
| --- | --- |
| Python 의존성 | 로컬 pip 캐시의 고정 버전 휠로 격리 가상환경에 설치 |
| 시험 | 최신 코드에서 `GKI_COMMON_ROOT`·`GKI_TEST_CLANG`·`GKI_TEST_VMLINUX`를 현재 GKI로 지정한 `tests` 418개 모두 통과; `baselines` 9개와 `evaluation` 23개도 성공. 실행은 논리 CPU 1개에 제한 |
| 컴파일 DB 수집 | 원본 2,874개 중 `common` 내부 2,868개; 소스 밖 생성 C 6개 제외 |
| 산출물 인벤토리 | TU 2,868개, 모듈 기록 1,476개, 산출물 기록 2,410개, 진단 0개, 제공 산출물 해시 일치 |
| 전체 소스 색인 | 61,721파일, 411,904객체, 읽기·파싱 실패 0개; 4분 59.81초, 최대 RSS 3,390,352KiB |
| 대표 AST | `fs/eventfd.c`, `drivers/android/binder.c`, `net/socket.c`, `net/ipv4/af_inet.c` 모두 `OK`; v2 복원 `FINISHED`·꼬리 0바이트 |
| 전체 소스+대표 AST 분석 | 후보 24,105개, syscall 테이블 775개, `CLANG_CONFIRMED` 80개·`CLANG_NULL` 1개; 40.96초, 최대 RSS 8,070,012KiB |
| 결과 조회 | `summary`, `explain --handler binder_ioctl`, Markdown `report` 성공 |
| wheel | 새 wheel을 별도 가상환경에 설치해 작은 fixture의 `index → build-import → analyze → report` 성공 |
| 개발 사례 재검토 | 현재 소스 스냅샷의 10건·72개 근거 위치 검증. 소스 존재와 핸들러 연결 각 10/10, 등록 경로 9건 판정·1건 보류, 판정 오류 0건 |
| 최종 입력 재대조 | 색인 파일 61,721개 현재 SHA-256 불일치 0, 추출기 해시 일치, `.config`·재생성 DB·`vmlinux`·`System.map` 해시 일치, AST 복원 4/4 `OK` |

색인의 `PARSED_WITH_ERRORS` 10,406개와 `C_SYNTAX_UNRESOLVED` 등 진단 169,737개는 모델/문법 미해결량이다. 읽기·파싱 작업 자체의 실패는 0개다. 분석 결과는 정적 후보이며 `bounded_graph_truncated=true`다. `ARTIFACTS_PROVIDED`는 동일 빌드 출처 확증이나 최종 링크 증명이 아니다.

`tools/bazel --batch build --jobs=6 //common:kernel_aarch64`는 종료 코드 0으로 완료됐고, 직후 기존 `.config`, DB, `vmlinux`, `System.map`의 SHA-256이 일치했다. 사용자가 CPU를 낮추길 요청한 뒤 후속 `//common:kernel_aarch64_compile_commands` 빌드에는 `taskset -c 0,1`, `nice -n 10`, `--jobs=1`을 적용했다. 이 빌드는 11분 10초, 평균 CPU 190%로 성공했다. 이어 같은 제한으로 DB 생성 스크립트를 실행했고, 새 DB 2,874개 항목은 원본과 바이트 단위로 동일했다. 색인 CLI의 기본 워커도 4개에서 1개로 변경하고 재현 명령에 같은 제한을 기록했다.

두 Bazel 대상의 실행 사이에 같은 출력 경로의 `vmlinux`가 다시 생성돼 이전 `build.json`의 바이너리 해시와 달라졌다. 기존 결과는 보존하고 `build-current.json`을 새 바이너리 해시로 수집했다. `inventory-current.json`은 진단 0·해시 일치이며, 대표 AST 4개를 `ast-current/`에서 재실행했다. `gki-analysis-current.json`의 요약은 이전 분석과 동일하다. `verification-current.json`은 현재 61,721개 파일·추출기·설정·DB·산출물 해시와 AST 복원 상태를 기록한다. 현재 결과의 보고서는 `gki-report-current.md`, 개발 사례 비교는 `development-comparison-current.json`이다.

## 새 소스 모델과 독립 평가

실제 GKI 원본에서 `brd_fops.submit_bio`, USB accessory 함수 등록, audit `__net_initdata` 선언, 기본 sysctl 테이블 등록, 부팅 중 `proc_root_init` 호출을 대조해 누락된 소스 연결을 보완했다. 설정상 비활성인 헤더 스텁이 실제 함수 정의를 가리지 않도록 함수 해석도 고쳤다. 새 전체 색인 `gki-source-index-v5.json`은 61,721파일·411,938객체, `READ_ERROR`·`PARSE_ERROR` 0건이다. CPU 1개 코어에서 다른 AST 작업과 CPU를 나누며 10분 16초 걸렸고 최대 RSS는 3,448,260KiB였다.

새 코드의 전체 소스+대표 AST 분석 `gki-analysis-v6-representative.json`은 후보 24,177개·syscall 항목 775개, AST 4/4 `OK`로 종료됐다. 최대 RSS는 8,071,876KiB였으며 메모리 사용을 겹치지 않게 하려고 전체 분석 동안 AST 캠페인을 잠시 멈췄다. 고정된 45개 평가 사례를 `review-predictions-all-v6.json`으로 투영한 결과, 소스 존재와 핸들러 연결은 각각 45/45 일치했다. 등록 경로는 개발 35/36건, holdout 8/9건을 판정해 판정한 43건 모두 일치했고 2건은 보류했다. 빌드 포함과 기기 실행은 이 평가에서 채점하지 않았다.

블록 VFS 2건의 보류 원인은 `init_special_inode()`의 `S_ISBLK(mode)` 분기에서 `def_blk_fops`를 `inode->i_fop`에 대입하는 경로가 모델에 없었던 것이다. 해당 조건부 대입과 실제 컴파일된 VFS 연산 객체를 연결하고, 함수 호출·특수 inode 생성·장치 존재·열기 성공을 런타임 조건으로 남겼다. 현재 GKI의 `fs/inode.c`, `block/fops.c`, `fs/no-block.c`만 사용한 재현 `block-vfs-subset-analysis.json`에서 두 사례 모두 `CREATION_PATH_FOUND`로 판정되어 원래 소스 라벨과 일치했다. `CONFIG_BLOCK=n` 시험은 `fs/no-block.c` 대체 연산 객체로 연결되고 정상 블록 구현에는 경로를 부여하지 않았다. 전체 소스 재분석 결과로 이 좁은 재현을 대체할 예정이다.

수정에 사용한 원래 블록 holdout은 독립 평가에서 제외했다. 새 device mapper 블록 사례 2건을 원본 소스에서 검토하고 `holdout-block-refresh-freeze.json`에 라벨·스냅샷 SHA-256을 기록한 뒤 탐색 비교했다. 라벨 파일은 변경 없이 별도 커밋 `ad62dbe`로 고정했고, 커밋 이후 비교를 재실행해 탐색 결과와 JSON 단위로 동일함을 확인했다. 새 2건은 소스·핸들러 2/2 일치, 경로 1건 일치·1건 보류다. 나머지 원래 holdout 8건과 합친 9계열 10건은 소스·핸들러 10/10, 경로 9건 판정·9건 일치·1건 보류(`review-comparison-independent-holdout-postcommit.json`). 이 초기 비교에서는 빌드·런타임 축을 채점하지 않았다.

`inventory-link`로 같은 빌드·인벤토리·분석 입력을 연결한 `linkage-current.json`을 생성했다. 2,868개 TU 중 모듈 컴파일 164개 모두에서 `-DKBUILD_MODNAME`, 설정에 따른 Kbuild 규칙, `modules.order`, 해시된 모듈 바이너리 근거가 일치했다. 분석 후보와 TU의 소스 해시 연결은 6,940건, 그중 모듈 소속은 731건이다. 특수 Makefile include가 있는 `geniezone`과 `$(subst ...)` 선택자를 쓰는 `l2tp_ppp`도 확인했다. 이는 소스의 모듈 빌드 소속 근거다. 후보의 활성 분기·최종 ELF 심볼·기기 로드는 계속 `UNKNOWN`이다.

동일 해시의 직접 `.ko`가 존재하는 28개 모듈에서 ELF64 AArch64 심볼과 `R_AARCH64_ABS64` 재배치를 대조했다. 모듈 인터페이스 소스 연결 731건 중 335건은 ELF의 연산 객체 범위 안에서 대응 핸들러 함수 심볼로 향하는 재배치를 확인했다. 나머지는 심볼·객체 이름이 단일하게 복원되지 않거나 모듈 외부 함수 등을 참조할 수 있으므로 `UNKNOWN`이다. 이 검사는 객체 안의 어느 C 필드인지, 소스 분기 활성화, 실제 로드를 증명하지 않는다.

후속 `linkage-btf-current.json`은 같은 빌드의 해시된 `vmlinux`에서 BTF 구조체 크기·필드 오프셋을 읽어 재배치 위치와 대조했다. 위 335건 모두 객체 크기와 필드 오프셋이 일치했다. 이때 대표 AST에는 모듈 TU가 없어 `final_symbol_linkage`는 0건 확정이었다. 아래의 전체 AST 결합 후 재판정 결과를 참조한다. 실제 모듈 로드 여부는 별도 런타임 근거가 필요하다.

빌드 실행 기록 `build-evidence-current.json`의 `.config`·컴파일 DB·산출물 해시를 현재 입력과 대조하고, `inventory-link --build-evidence`를 실행해 `linkage-attested-current.json`을 작성했다. 같은 해시의 `System.map`에서 유일한 핸들러 심볼을 찾은 빌트인 인터페이스 소스 연결 5,012건에 `BUILTIN_LINKED`를 부여했다. 이 상태는 소스 필드의 최종 재배치나 실행을 뜻하지 않는다. 근거가 부족한 나머지 후보는 보류한다.

원본 `.config`·컴파일 명령·Kbuild·`System.map`에서 별도로 검토한 9계열 보류 표본 10건의 빌드 근거를 `evaluation/holdout_build_gold_00ed7c_20261117.json`에 고정했다(커밋 `b2b1ebb`, 표본 정정 `89d29f5`). 수정에 사용한 블록 VFS 사례를 제외하고 compat `openat2`를 포함했다. compat 437번 슬롯은 보존된 Clang 전처리 출력의 `[437]` 초기화, `System.map` 함수 주소와 실제 `vmlinux` 포인터 값도 독립 대조했다. `evaluation.run_build_holdout`을 실행한 `holdout-build-comparison.json`에서 소스·핸들러·빌드 포함은 각각 10/10 일치, 등록 경로는 9건 판정·9건 일치·1건 보류다. 실제 기기 사용 가능성은 채점하지 않았다.

`syscall-link-current.json`은 같은 `build-current.json`과 `sys.c`·`sys32.c`의 보존된 Clang 전처리 기록을 해시 대조한 뒤 현재 `vmlinux`·`System.map`·상대 재배치를 읽어 작성했다. native 451개, compat 451개, 총 902/902개 슬롯의 대상 함수 주소가 일치했다. 대상 심볼 바인딩은 GLOBAL 831건, WEAK 71건이다. 분석기의 ABI·번호별 선언 775건 중 753건은 대상 이름도 같고, 이름이 다른 22건은 설정 제외 선언 21건과 `personality` 매크로 별칭 1건이다. `sys_ni_syscall`의 8바이트 `-38` 반환 코드, 기본 NI 래퍼의 직접 분기, 고유 약한 대상 48개의 동일한 반환 코드, 소스의 `ENOSYS=38`을 확인해 native 180개와 compat 89개를 `ENOSYS_STATIC_BODY_CONFIRMED`로 분류했다. 나머지 633개의 함수 의미와 기기에서의 호출 가능성은 미확인이다.

빌드 연결을 포함한 wheel v7(SHA-256 `ead0da1cc8ed638fa0fc8616f80f221917396f16fb3b8d1ce7def3b1c5773d64`)을 `/tmp/gki-release-check-20261117-v7/venv`에 로컬 휠만으로 설치했다. 저장소 밖 `/tmp`에서 설치된 `gki-surface inventory-link --build-evidence`를 현재 GKI로 실행해 BTF 필드와 빌트인 핸들러 대조를 포함한 JSON이 개발 실행 결과와 바이트 단위로 동일함을 확인했다. 앞선 격리 wheel 검증에서 `syscall-link`도 동일 결과였고, 실제 GKI 3파일 분석의 블록 VFS 두 사례가 모두 `CREATION_PATH_FOUND`였다.

후속 `probe-report`에 동일 빌드 연결 입력을 추가했다. 실행 snapshot과 `vmlinux`의 GNU build ID·분석/빌드/`System.map` 해시가 일치하는 완전 run에서만 빌트인 핸들러 심볼 또는 실행 ABI의 syscall 슬롯을 표시한다. 다른 ABI, 변경된 `System.map`, 상태 변경이 있는 불완전 run은 `UNKNOWN`으로 유지하거나 입력 오류로 중단하는 회귀 시험을 통과했다. 빌드 실행 기록 자체도 현재 `.config`·DB·산출물 계약과 다시 대조한다. 실제 GKI의 `build-evidence-current.json`과 `linkage-attested-current.json`에서도 이 재검증 결과가 일치했다. 실제 기기 run의 검증은 여전히 없다. 이 코드를 포함한 wheel v9(SHA-256 `261fbc988cc133ce7808f7371f15a48d507777450b3e68bbea8c9fc67e142d45`)을 `/tmp/gki-release-check-20261117-v9/venv`에 로컬 wheel만으로 설치했고 저장소 밖 `/tmp`에서 설치된 패키지의 `probe-report` 시험 12개가 통과했다. 이 시험의 `gki_surface` import 경로는 해당 가상환경의 `site-packages`였고 `pip check`도 통과했다.

현재 GKI의 실제 `analysis`·`build`·`vmlinux`·`linkage-attested`·`syscall-link` 파일을 함께 넣어 바이너리 연결 함수의 입력 계약도 확인했다. **기기 snapshot과 run의 build ID 일치 부분만 합성**한 검증에서 빌트인 `aarch32_el0_show` 심볼과 native `getpid` 172번 슬롯이 각각 해당 바이너리 근거로 나왔다. 이는 실제 기기 관측이나 그 두 연산의 실행 증거가 아니다.

## 남은 완료 기준

- 전체 2,868개 TU AST 실행·정식 결합·전체 분석은 완료됐다. 남은 미확인 범위는 아래의 파싱 진단과 실제 기기 실행이다.
- 수작업 평가의 원래 스냅샷은 `drivers/android/binder.c` 해시가 현재 커널과 다르다. 두 커밋의 파일 차이는 인터페이스 근거와 무관한 산술 한 줄이며, 기존 개발 사례의 근거 위치를 현재 소스에서 확인한 뒤 로컬 `source_snapshot_current.json`으로 재검증했다. 원래 라벨과 스냅샷은 변경하지 않았다. 현재 소스에서 45건을 분석 결과 투영 전에 독립 선정·커밋으로 고정했다. 9계열 모두 최소 5건과 holdout 1건을 충족한다(`review-coverage-current.json`). 전체 AST 결과의 45건 비교와 새 독립 holdout 결과는 아래에 기록했다.
- 실제 AVD/기기와 System·Radio 주체 검증이 없으므로 런타임 접근 가능성·정적/동적 불일치를 완료로 판정하지 않는다.

2026-11-17 16:07 KST에 `adb devices -l`을 다시 확인했으나 이 작업 환경에서 ADB 서버의 smartsocket listener 생성이 `Operation not permitted`로 실패했다. `/home/igunis/.android/avd`에도 AVD 파일이 없었다. 이는 기기 부재의 전역 증명이 아니라 현재 실행 환경에서 런타임 검증을 진행할 수 없다는 관측이다.

이 문서는 2026-11-17 당시의 전체 목표 범위와 부분 실행 근거다. 2026-11-18 사용자가 실제 기기를 제외한 소스·`vmlinux`로 완료 범위를 정했으며, 그 판정은 [정적 완료 감사](static-completion-20261118.md)를 따른다.

## 전체 AST 준비와 진행

`scripts/prepare_ast_batch.py`는 실행 전에 선택 명령·도구 버전/해시·강제 헤더의 Clang `-E -dI` 출력과 해석 경로를 기록한다. `scripts/run_ast_campaign.py`는 각 묶음의 v2 복원 결과와 원본 build 명령 ID를 대조하고, 전 명령이 `OK`인 완료 묶음만 건너뛴다. `scripts/finalize_ast_campaign.py`는 전체 묶음의 실행 당시 관측된 증거를 대조하고 정식 `ast-merge`를 실행한다. 부분/실패 묶음을 전체 성공으로 처리하지 않는다.

완료된 캠페인의 재현 명령은 `kernel-source-analyzer` 작업 디렉터리에서 다음과 같다. 기존 출력 경로에는 재실행하지 않는다.

```sh
taskset -c 1 nice -n 19 ionice -c 3 /tmp/gki-analyzer-venv/bin/python scripts/run_ast_campaign.py \
  --build output/verification-20261117/build-current.json \
  --build-evidence output/verification-20261117/build-evidence-current.json \
  --compiler ../android_gki_kernel/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang \
  --output-root output/verification-20261117 --batch-size 8 \
  --start-batch 0 --max-batches 359 --timeout 180

taskset -c 1 nice -n 19 ionice -c 3 /tmp/gki-analyzer-venv/bin/python scripts/finalize_ast_campaign.py \
  --build output/verification-20261117/build-current.json \
  --build-evidence output/verification-20261117/build-evidence-current.json \
  --output-root output/verification-20261117 --batch-size 8 \
  --provenance output/verification-20261117/ast-full-provenance.json \
  --merged-output output/verification-20261117/ast-full-merged
```

작은 실제 Clang fixture 두 종류(강제 헤더 없음/있음)에서 실행 → 복원 → 정식 `ast-merge`가 각각 `VALID`·전 명령 `OK`로 통과했다. 실패 명령을 완료 묶음으로 간주하지 않는 시험과 최종 결합 스크립트의 실제 Clang fixture 시험도 통과했다. 로컬 GKI의 전체 묶음 0~358, 2,868/2,868개 TU는 모두 `OK`이며 AST 캠페인 종료 코드 0을 확인했다. 각 묶음의 실행 전 증거는 v2 저널에 연결됐다. 사용자 요청에 따라 AST 캠페인은 CPU 1개 코어(`taskset -c 1`), 최소 CPU 우선순위(`nice -n 19`), 유휴 I/O 우선순위(`ionice -c 3`)로 실행했다. 중단 중이던 묶음 64·82·85의 부분 결과는 별도 보관하고 각 묶음을 새 실행으로 재개했다. 큰 전체 소스 분석 중에는 AST 작업을 멈춰 메모리 사용을 겹치지 않게 했다.

## 전체 AST 1차 검증

`ast-full-merged/merge-report.json`에서 정식 병합은 `VALID`, 원본 DB 대상 2,868개 명령의 `OK`는 2,868개, 컴파일러·AST 오류와 누락 입력은 각각 0개다. 원본 DB의 소스 범위 밖 생성 C 6개는 제외 근거를 별도로 기록했다. 병합 manifest는 5.3GB이며 SHA-256을 다시 대조했다.

`gki-analysis-full-ast.json`은 전체 소스 61,721개와 전체 AST 2,868/2,868개로 성공했다. 후보 인터페이스 24,177개, 소스 syscall 항목 775개, `CLANG_CONFIRMED` 5,318개, `CLANG_NULL` 264개다. 한 코어·낮은 CPU/I/O 우선순위에서 7분 19초, 최대 RSS 8,069,320KiB를 사용했다. 등록 탐색의 신규 예산 소진 후보는 0개지만 깊이·경로 제한의 `bounded_graph_truncated=true`가 남는다. 색인의 `PARSED_WITH_ERRORS` 10,409개와 진단 169,793개는 모델/문법 미해결을 나타내며 파일 읽기 실패와 구별한다.

새 분석 파일로 재실행한 `linkage-attested-full.json`에서 모듈 TU 164/164개, 모듈 ELF 재배치와 BTF 오프셋 335/335건, Clang과 결합한 모듈 최종 필드 연결 328건, 빌트인 핸들러 심볼 연결 5,020건을 확인했다. 나머지 7개 재배치 관련 소스 필드 연결은 `UNKNOWN`으로 남는다. `syscall-link-full.json`의 native·compat 902/902개 슬롯은 ELF 대상 주소가 일치했다. 이 근거는 기기에서 모듈이 로드되거나 함수가 실행됐다는 뜻이 아니다.

고정한 45개 검토 사례를 전체 AST 결과에 다시 투영해 소스·핸들러·등록 경로가 모두 45/45 일치했다. 이 중 수정에 사용한 원래 블록 사례 2개는 독립 holdout 성적으로 세지 않는다. 독립 빌드 holdout 10건은 소스·핸들러·빌드 포함 각각 10/10, 경로는 판정 9/9 일치·1건 보류였다. 새 블록 holdout 2건은 소스·핸들러 2/2, 경로 판정 1/1 일치·1건 보류였다. 모든 비교는 `full-ast-review/`에 보관했다.

`full-ast-review/final-input-verification.json`에서 소스 61,721개 파일 불일치 0개, `source_digest`·추출기·`.config`·컴파일 DB·`vmlinux`·`System.map`·병합 manifest 해시 일치, 두 연결 결과의 분석 SHA-256 일치를 기록했다. `full-ast-review/gki-report-full.md` 생성도 성공했다. 실제 AVD/기기가 없어 실행·접근제어 검증은 여전히 미완료다.

### AST 위치 결합 보완 후 재검증

첫 전체 분석에서 모듈 필드 335건 중 7건은 AST 바인딩이 `SOURCE_CANDIDATE`로 남았다. 병합된 AST 사실을 확인하니 `pptp_ops`, `gzvm_vm_fops`, `nfc_sock_family_ops`의 파일 위치만 직전 헤더로 기록됐고 컴파일 단위·선언 줄·객체명·구조체·필드 바인딩은 실제 C 선언과 일치했다. AST 요약기의 파일명 계승 경로에서 생기는 이 차이를 분석기에서 처리했다. 정확한 파일 경로의 AST 사실을 우선 사용하고, 그것이 없을 때에만 동일 컴파일 단위·선언 줄·객체명·구조체의 사실을 허용한다. 줄 번호가 없거나 다른 경우를 포함한 회귀 시험을 추가했다.

수정 후 `gki-analysis-full-ast-v2.json`은 전체 2,868/2,868개 AST와 후보 24,177개를 유지한다. `CLANG_CONFIRMED`는 5,403개, `CLANG_NULL`은 265개다. 두 분석의 인터페이스 ID별 비교에서 바인딩 변화는 86건(14개 파일)이며, 그 외 핸들러·등록 상태 변화는 현재 설정에서 `no_llseek`가 `NULL`인 `gnss_fops.llseek` 1건뿐이다. 1개 코어·낮은 우선순위에서 7분 5초, 최대 RSS 8,069,548KiB였다.

`linkage-attested-full-v2.json`의 모듈 필드 재배치/BTF/AST 연결은 335/335건이다. `syscall-link-full-v2.json`의 902/902 슬롯 검증도 유지됐다. 최신 `full-ast-review-v2/` 평가에서 고정 45건 소스·핸들러·경로 45/45, 독립 빌드 10건 소스·핸들러·빌드 10/10과 경로 판정 9/9·1건 보류, 새 블록 2건 소스·핸들러 2/2과 경로 판정 1/1·1건 보류를 재확인했다. `full-ast-review-v2/final-input-verification.json`에서 소스 61,721개와 모든 빌드 입력·병합 AST·v2 연결 분석 해시가 일치했다. `tests` 417개, `baselines` 9개, `evaluation` 23개가 통과했고 `full-ast-review-v2/gki-report-full.md`를 생성했다.

최신 코드의 wheel v10(SHA-256 `d897a4cbafe4a2a2b339e5919b4f928e76a412d8637a56cdd99e20dfa5a766c8`)을 `/tmp/gki-release-check-20261117-v10/venv`에 로컬 wheel만으로 설치했다. import 경로가 이 가상환경의 `site-packages`임을 확인했고 위치 결합 회귀 시험과 `pip check`가 통과했다. 설치된 CLI로 현재 GKI의 `inventory-link --build-evidence`를 다시 실행해 개발 실행의 `linkage-attested-full-v2.json`과 바이트 단위로 동일함을 확인했다.

### AST 생성기의 위치 기록 수정

실제 `pptp.c` Clang JSON을 새로 생성해 `pptp_ops` 정의의 `loc`가 C 파일 621행·바이트 위치를 주지만 `file`을 생략하는 것을 확인했다. 직전 헤더 이름을 그대로 이어받던 AST 요약기에 현재 컴파일 단위의 해당 바이트 위치가 선언 이름인지 확인하는 복귀 규칙을 추가했다. `pptp.c`, `gzvm_vm.c`, `af_nfc.c`를 현재 빌드의 Clang 명령으로 다시 실행해 세 객체의 사실 경로가 모두 해당 C 파일임을 확인했다. 헤더에서 C 파일로 돌아오는 파일명 생략 상황의 회귀 시험을 추가했고 최신 `tests` 418개가 통과했다.

wheel v11(SHA-256 `eab40e805c898ba1cf0c899639dace656db91a46f5fb6dc4e48912395c4b0f19`)을 `/tmp/gki-release-check-20261117-v11/venv`에 로컬 wheel만으로 설치했다. 설치된 패키지의 위치 회귀 시험과 `pip check`가 통과했다. 설치된 CLI로 현재 GKI의 세 TU AST를 새로 생성해 `pptp_ops`는 `drivers/net/ppp/pptp.c:621`, `gzvm_vm_fops`는 `drivers/virt/geniezone/gzvm_vm.c:346`, `nfc_sock_family_ops`는 `net/nfc/af_nfc.c:39`로 기록됨을 확인했다. 세 명령의 성공 상태·manifest SHA-256·설치된 패키지 경로는 `output/verification-20261117/ast-location-fixed-v11/verification.json`에 보존했다. 기존 전체 2,868개 AST 병합은 당시 요약기 출력 그대로 보존한다. `gki-analysis-full-ast-v2.json`은 앞서 검증한 컴파일 단위·선언 줄 기반 결합으로 그 결과를 분석했다. 최신 요약기로 전체 2,868개를 다시 생성했다고 주장하지 않는다.
