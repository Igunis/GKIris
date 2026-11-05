> 2026-10-30 중단 시점의 기록이다. 2026-10-31에 고정 run-003의 전체 수집 2,867개와 정식 결합을 완료한 후속 상태는 [복구 기록](../agent-state/recovery.md#완료한-단위와-시험)과 [현재 통합 상태](../branch-update-20261105.md)를 따른다.

# run-003 전체 GKI AST의 부분 실행과 정식 결합

2026-10-30, `t0uch3`의 시작 HEAD `3a89d41`에서 진행한다. 이번 AST 실행과 과거 빌드 기록을 구분한다.
과거 run-003의 빌드를 다시 수행하지 않았으며, 보존된 입력을 재사용했다.
로컬 증거 디렉터리는 Git 제외 `output/full-ast-20261030/`이다.

## 입력과 출처

`run-003/build-import-001/build.json`과 원본 DB를 축소하거나 덮어쓰지 않았다.
원본 DB를 `load_commands()`로 다시 읽어 build의 명령·제외 목록과 일치하는지 검사했다.
입력에서 계산한 DB 항목 수는 2,873, 수집 명령은 2,867이다.
제외 6개는 `OUTSIDE_COMMON_SOURCE`인 생성 C 파일이다: `fs/unicode/utf8data.c`,
`crypto/{rsapubkey,rsaprivkey}.asn1.c`, `crypto/asymmetric_keys/{x509,x509_akid,pkcs7}.asn1.c`.
이들은 AST 성공·실패나 미처리 명령에 합산하지 않는다.

| 입력 | SHA-256 |
|---|---|
| 원본 DB | `385ae63e4badeca5c1541982e2d14b0fa6154a834571f7805d45fc545b689c00` |
| 원본 build.json | `aac06a833f9650f71ca6dda86e852df7c87238681c1d7c1309e01fd20a4c3ae7` |
| 최종 설정 | `78d2cbfe7f00fbd663f0096682b6c46a26f367b143da3c330ff85d25d4cc9528` |
| vmlinux | `e9b14175b7d5b5599c0461a0c17a6425fa88b9a91cdd0d2f1f16cfabb878cf42` |

설정·DB·기존 build에 연결된 커널·모듈 산출물 7개의 실제 해시를 모두 대조했다.
Clang은 manifest에 고정된 `clang-r487747c/bin/clang`이며 실제 `--version`에서 17.0.2를 확인했다.
launcher와 `.real` 바이너리 해시는 각 run 증거에 기록했다.
작업 디렉터리가 존재하고 모든 수집 소스 해시가 build와 일치하는지 확인했다.
보존된 빌드의 헤더 아카이브에 있는 1,046개 헤더도 현재 작업 디렉터리와 모두 일치했다.
`archive-linkage.json`에는 run-003의 원래 해시 목록 23개 전체 대조도 기록했다.
작업 트리의 `.ko` 60개 해시는 과거 목록과 모두 일치하며, 모듈 아카이브의 전체 해시와 멤버명 60개도 일치한다.
패키징된 모듈 바이트와 작업 트리 `.ko` 바이트는 다르므로 둘을 동일 해시로 주장하지 않는다(`module-linkage.json`).
이 추가 대조는 기록된 현재 관찰 시각의 확인이며 과거 실행 전 관찰을 소급 생성한 것이 아니다.
18개 저장소의 현재 HEAD·깨끗한 상태는 `repositories-now.json`에 있다.
이는 과거 로컬 수정 13개의 복원 증거가 아니다.

`build-evidence.json`은 보존된 run-003의 실제 `build.command.json`, `build.exit.json`,
`build.log` 등에 연결하는 **이번에 작성한 locator**다. 빌드 성공을 새로 관찰한 것으로 표현하지 않는다.
과거 대표 실행에는 새 계약의 실행 전 증거가 없으므로 이번 결합 입력으로 사용하지 않는다.

각 새 실행 전에 같은 Clang·cwd에서 `ast_command(...)[:-4] + ['-E', '-dI', '-Wno-error']`를
실제로 실행했다. stdout·stderr·시각·종료 코드·해시와 TU 표시, 강제 포함 헤더의 실제 해석 경로를 검사하고
`evidence.json`을 완성한 뒤 `ast --evidence`로 관찰에 연결했다.
준비 실패를 AST 성공으로 바꾸거나 결합 중 Clang을 실행하여 증거를 보충하지 않는다.

## 배치와 실행 기록

시작 시 여유 디스크 약 856GiB, MemAvailable 약 12GiB였다.
대표 3개 새 실행은 AST CLI 약 42.36초, OK 3개였고 복원도 FINISHED·COMMITTED·꼬리 0바이트였다.
이 시간의 단순 선형 환산은 전체 순차 AST 약 11.2시간이며, 실제 TU 비용은 달라질 수 있다.
32명령을 상한으로 파일 단위 선택을 구성해 90개 배치를 만들었다.
이 입력에는 파일당 명령 중복이 없지만, 준비 코드는 같은 파일의 복수 명령을 한 배치에 배치한다.
원본 build 순번·ID가 정확히 한 번씩 포함되는지 실행 전에 검사했다.
`raw-command-map.json`은 원본 DB 순번과 build 순번·ID를 연결한다.

대표 점검 뒤 배치 작업자 3개를 사용한다. 최초 순차 coordinator의 batch-000은 완료까지 기다리고,
batch-001은 병렬 coordinator가 먼저 선점한다. 최초 coordinator는 다음 디렉터리의 배타적 생성 실패로
멈추며 기존 파일을 덮어쓰지 않는다. coordinator 정지는 AST run 중단과 구분한다.
초기 동시 AST 4개에서도 MemAvailable 약 12GiB가 남아 추가 작업자 5개를 뒤쪽 배치부터 투입했다.
이후 8개 수준으로 동작했고, 여유 메모리 표본을 근거로 중간 배치 작업자 7개를 더해
최대 16개(첫 순차 배치 종료 뒤 15개) 수준까지 늘렸다. 시간 초과 관찰 뒤 미시작 배치는 상한 8개로 낮췄다.
추가 worker 근거는 `middle-coordination.json`에 있다.
배타적 디렉터리 생성에 실패한 coordinator 작업은 AST를 실행하지 않는다.
마지막 coordinator는 모든 배치의 완전 종료를 다시 검사한 뒤 결합한다.
실제 조정 내용·자원 판단은 `parallel-coordination.json`, `supplement-coordination.json`, `resources.jsonl`에 기록한다.
batch-000의 생성 헤더 목록은 명시적 generated include 루트의 47개이며,
후속 배치는 `include/generated` 전체를 추가한 59개 목록을 실행 전에 연결한다.
16개 수준의 동시 작업 중 원본 순번 87(`arch/arm64/kvm/arm.c`)에서 첫 180초 시간 초과가 관찰됐다.
저널의 실제 종료 코드는 -9, `timed_out=true`이며 stderr는 비어 있었다.
이를 컴파일 진단으로 만들어내거나 성공 재실행으로 대체하지 않는다.
I/O 경합 표본을 고려해 미시작 배치를 선점하고, 기존 실행이 끝나면 동시 실행 상한 8개로 이어간다.
제한 시간 180초와 컴파일 인자는 유지한다. 조정 근거는 `remaining-coordination.json`에 있다.

각 `batch-NNN/`에는 전처리 준비 명령별 invocation/stdout/stderr, 실행 전 `evidence.json`,
AST CLI invocation/stdout/stderr, `ast/`의 v2 기록·manifest·명령별 stderr,
`recover_run()`의 `recovery.json`을 보존한다.
완료·선택 수, 상태, 저널 꼬리, manifest 확정 연결을 확인한 완전한 실행만 결합한다.
대표 점검은 전체 배치와 별도이며 전체 집계에 중복 합산하지 않는다.

## 압축 임시 저장으로 재개

최초 중단 뒤 I/O 대기가 0으로 회복됐다. 정상 종료한 첫 32개만 재사용하고
`output/full-ast-20261030-retry/`에서 2개 작업자·8명령 배치로 재개했다.
10개 배치 80개 명령이 모두 OK·FINISHED였고, 추가 배정은 빈 디렉터리 선점으로 멈춰
진행 중 AST를 중단하지 않았다. 이 80개도 정상 결합 대상이다.

낮은 병렬도에서도 일부 임시 JSON이 1.5GiB를 넘어, 선택적 `ast --compress-ast`를 추가했다.
Clang stdout을 1MiB 버퍼로 gzip(level 1)에 저장하고 같은 스트림을 풀어 기존 AST 요약기로 읽는다.
Clang argv·제한 시간·공용 스키마·Analyzer 의미는 유지한다. 성공 시 임시 파일은 기존처럼 삭제하고,
오류 시 `.ast.json.gz`·실제 stderr·저널을 보존한다. 저장 오류도 관찰된 프로세스 종료와 구분한다.

압축 경로의 작은 실제 Clang 시험 5개는 결과 동일성, 컴파일 진단, 저장 오류, 시간 초과와 중단·자식 회수를 검사했다.
전체 시험은 **206개 통과·실패 0·건너뜀 0**, 35.660초, 종료 코드 0이었다.
새 대표 3개는 모두 OK·복원 FINISHED였으며, stderr 경로만 정규화한 전체 manifest가 최초 새 대표 실행과 동일했다.
확인 파일은 `output/full-ast-20261030-compressed/tests*`, `representative-comparison.json`이다.

최종 실행은 같은 원본 build에서 위 정상 112개를 재사용하고 나머지 2,755개를
8명령 배치·작업자 8개·같은 180초 제한과 컴파일 인자로 실행한다.
압축 단계의 표본에서 I/O 대기 0과 임시 압축 파일 수십 MiB를 관찰했지만 모든 TU의 비용을 보장하지 않는다.
각 새 실행에는 실제 실행 전 run 증거와 producer 코드 해시 파일을 `--evidence`로 연결했다.
불완전한 최초 15개 실행과 그 시간 초과 30개는 이 정상 실행 집합으로 바꾸거나 소급 승인하지 않는다.

## 결과

사용자 요청으로 2026-10-30 한국 시각 14:57에 배정을 정지하고 AST CLI에 SIGINT를 보냈다.
14:59 최종 프로세스 확인에서 추적한 배정기·부모·Clang 자식 14개가 모두 사라졌다.
압축 단계는 FINISHED 26개·INTERRUPTED 8개이며, 전체 정식 결합은 실행하지 못했다.
최종 부분 실행 집합은 선택 384·완료 351·OK 351·명령 오류 0, 원본 build 미처리 2,516개다.
정상 종료한 37개 run의 320개만 결합 후보이며, 나머지 2,547개는 새 실행이 필요하다.
최초 시도의 INCOMPLETE 15개·시간 초과 30개는 별도 증거로 보존한다.
최신 기계 판독 자료는 `output/full-ast-20261030-compressed/handoff-inventory.json`이며,
[중단 인계 문서](HANDOFF-20261030.md)가 배치별 집계·정확한 다음 실행 명령을 제공한다.
이 문서 앞부분의 진행 중 관찰은 당시 기록이며 중단 스냅샷으로 소급 바꾸지 않는다.

## 검증과 재실행

같은 기준 common·고정 Clang을 환경변수로 지정한 전체 unittest는 이번에
**199개 통과, 실패 0, 건너뜀 0**이었다(39.704초, 종료 코드 0).
`tests.stdout`, `tests.stderr`에서 실제 결과를 확인한다.
파서 수정 후 같은 입력을 지정한 전체 시험은 **201개 통과, 실패 0, 건너뜀 0**이었다
(381.687초, 종료 코드 0; 전체 AST와 동시 실행 중). `tests-after.*`, `parser-tests-passed.json`에 기록했다.
준비 중 전처리 추적 파서의 불필요한 파일시스템 조회를 재현하고 수정했다.
회귀 fixture의 일반 include 표시가 16개에서 512개로 늘 때 수정 전 경로 해석은 38→1,030회였고,
수정 후에는 필요한 TU·강제 헤더 경로만 해석한다. 뒤쪽 기록 전체 순회와 escape·늦은 강제 include 거부는 유지한다.
같은 실제 Binder 추적에서 경로 결과는 동일했고, 단일 표본의 처리 시간은 약 0.828초→0.098초였다.
이는 공유 부하 아래 한 기록의 보조 관찰이며 전체 AST 성능 보장이 아니다.
`trace-regression-before.stderr`, `trace-parser-comparison.json`을 참조한다.
공용 스키마·Analyzer·AST 실행 인자와 상태 의미는 변경하지 않았다.
환경은 `environment.json`에 있다. 보조 아카이브 검사 첫 시도는 Python 3.10에 없는
`hashlib.file_digest` 사용으로 실패했고, 읽기 전용 스트리밍 해시로 바꾼 두 번째 검사는 완료했다.
두 시도의 스크립트·stdout·stderr를 남겼으며 AST·제품 시험 실패와 구분한다.

```sh
GKI_COMMON_ROOT="$KLEAF_ROOT/common" \
GKI_TEST_CLANG="$KLEAF_ROOT/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang" \
.venv/bin/python -B -m unittest discover -s tests -v
```

실제 전체 실행의 명령·cwd·시각·종료 코드는 `*.invocation.json`에 있다.
새 AST 재실행은 기존 출력에 실행하지 않는다. 로컬 보존 스크립트 `execute.py`를 새 Git 제외 디렉터리에
복사하고 입력 경로를 확인해 실행하면, 같은 원본 build 전체를 순차 배치하고 새 run 증거를 만든다.
`parallel.py`, `supplement.py`는 이번 실행의 coordinator 인계용이며 기존 디렉터리에 다시 실행하지 않는다.

```sh
NEW=$(mktemp -d "$PWD/output/full-ast-replay-XXXXXXXX")
cp output/full-ast-20261030/execute.py "$NEW/execute.py"
.venv/bin/python -B "$NEW/execute.py" > "$NEW/driver.stdout" 2> "$NEW/driver.stderr"
```

결합 재검토는 완료한 원본 run을 보존한 상태에서 `merge.invocation.json`의 argv 중
`--output-dir`만 존재하지 않는 새 경로로 바꿔 실행한다.
복원은 `.venv/bin/python`에서 `recover_run(Path('배치/ast'))`로 읽기 전용 수행한다.

## 확인 범위의 한계

이 작업은 같은 PC의 `local-build-v1` 출처와 AST 레코드의 검증이다.
동시 변경을 막는 파일시스템 스냅샷·독립 도구체인 배포·다른 PC 재현을 제공하지 않는다.
기존 캐시 전체를 해시한 것으로 표현하지 않는다.
과거 resolve_btfids 실패 원인, 최종 링크·weak alias, 실기기 접근 가능성은 별도 증거 없이 확정하지 않는다.
