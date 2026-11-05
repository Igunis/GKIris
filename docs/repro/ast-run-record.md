# AST 실행 기록 버전 2

`gki-surface ast`는 공용 AST `manifest.json` 옆에 실행 기록을 자동 생성한다.
공용 `gki-surface/1`·Analyzer·기존 CLI 옵션은 유지한다. 정식 결합은 아래 `ast-merge` 계약을 따르며,
자동 재실행·자동 재개는 제공하지 않는다.
버전 1 기록은 변경하지 않으며, 아래 복원기는 버전 2만 지원한다. 기존 결과를 새 기록으로 소급 작성하지 않는다.

## 실행과 읽기 전용 복원

```sh
"$ANALYZER_ROOT/.venv/bin/gki-surface" ast \
  --build "$BUILD_JSON" --compiler "$GKI_TEST_CLANG" \
  --file fs/eventfd.c --output-dir "$NEW_AST_OUTPUT" \
  --evidence "$EXISTING_INPUT_EVIDENCE"
```

`--evidence`는 선택 사항이며 반복할 수 있다. 환경변수 전체나 토큰을 자동 수집하지 않는다.
원본 인자는 기록하므로 비밀을 인자에 넣지 않고 공유 전에 검토한다.
복원은 실행이 끝나거나 중단된 디렉터리에서만 수행한다. 동시 읽기는 파일들의 일관된 스냅샷이 아니다.

```sh
"$ANALYZER_ROOT/.venv/bin/python" - "$NEW_AST_OUTPUT" <<'PY'
import json
import sys
from pathlib import Path
from gki_surface.ast_recovery import recover_run
print(json.dumps(recover_run(Path(sys.argv[1])), ensure_ascii=False, indent=2))
PY
```

복원 함수는 상태 확인만 수행한다. Clang 실행·파일 교체·잘린 줄 삭제·자동 재개를 하지 않는다.

## 선택적 임시 AST 압축

`ast --compress-ast`는 Clang stdout을 1MiB 버퍼와 gzip level 1로 임시 저장하고,
같은 JSON을 풀어 기존 요약기로 읽는다. 기본값은 기존 일반 JSON 저장이다.
Clang 인자·제한 시간·공용 manifest·v2 출처 및 복원 계약은 유지한다.
성공 시 임시 파일을 삭제하고, 컴파일/AST 오류 시 `.ast.json.gz`를 보존한다.
저장 오류는 실제 프로세스 종료 코드와 함께 `AST_ERROR`로 남긴다.
압축 여부는 보존한 CLI invocation에서 확인하며, 실패 원시 파일은 `gzip.open(..., 'rb')`로 읽는다.

실제 Clang fixture에서 일반/압축 manifest의 전체 내용, 컴파일 진단 보존, 저장 오류,
시간 초과와 중단 시 직접 자식 회수를 검증했다. 실제 GKI 대표 TU 3개도 stderr 경로만
정규화한 manifest가 동일했다. 압축이 불완전 실행의 결합 승인을 허용하지 않는다.
전체 실행의 상태·앞선 자원 정체와 재개 기록은 [2026-10-30 보고](full-gki-ast-20261030.md)를 따른다.

## 세 파일의 필수 계약

| 파일 | 필수 항목과 저장 시점 |
|---|---|
| `run-input.json` | 한 번 저장. `header`의 format/version/run_id/started_at/build_input/cli_directory/timeout_seconds/source_root/config_sha256/command_count, `commands` 배열 |
| 입력의 각 명령 | selection_index/build_command_index/id/file/arguments/requested_directory/directory. 원본 build 순번과 선택 순번은 별개이며 원래 순서를 유지 |
| `run-events.jsonl` | 상태 변화마다 한 줄 추가. seq/run_id/event/observed_at. 명령 이벤트에는 selection_index/build_command_index/command_id/phase/delta |
| `run-record.json` | 작은 요약. format/version/run_id/state/initialized/input/journal/manifest/counts. 시작 두 번, 정상 종료 한 번 저장하며 진행 중에는 재저장하지 않음 |
| 요약의 `input` | 입력 파일의 path/sha256. 초기화 중에는 아직 해시가 없을 수 있음 |
| 요약의 `journal` | 마지막 승인 seq/bytes/sha256. 현재 파일 전체가 아니라 승인된 접두부의 정확한 바이트 해시 |
| 요약의 `manifest` | path/state/entry_count, 확정 시 sha256. 아직 쓰지 않았으면 NOT_WRITTEN_BY_THIS_RUN이며 해시를 만들지 않음 |
| 실패 요약 | recording_failure의 stage/operation/path/failed_at/error_type/error. 가능하면 active_command와 unacknowledged_event도 별도 보존 |

입력과 요약의 format은 각각 `gki-surface/ast-run-input`, `gki-surface/ast-run-record`, version은 2다.
이벤트는 연결된 입력·요약의 버전을 따른다. 초기화 요약은 INITIALIZING/initialized=false이며,
새 입력 게시와 저널 초기화가 끝난 후 RUNNING/initialized=true로 저장한다.
기존 경로를 재사용하더라도 초기화 중인 실행에서 이전 입력·저널을 새 근거로 읽지 않는다.

CLI의 build_input은 실제 읽고 해석한 동일 바이트의 FILE_BYTES 해시다.
사전만 받는 Python API는 IN_MEMORY_CANONICAL_JSON이며, 전체 JSON 문자열을 만들지 않고
정렬된 키·공백 없는 UTF-8 표현을 순회하며 한 번 해시한다. 두 표현을 같은 파일 해시로 취급하지 않는다.
입력 파일의 명령은 한 개씩 직렬화하고 저장하며 별도 전체 명령 복사본을 유지하지 않는다.

## 이벤트와 관찰 시점

| 이벤트 | 의미 |
|---|---|
| RUN_START | 입력 파일 해시 연결 |
| INPUT_OBSERVED | 실행 전 설정·DB·추가 증거의 관찰 시각·경로·해시 또는 UNAVAILABLE·예상 해시 |
| COMMAND/PREPARING | 명령 선택 참조, 실행 직전 소스 관찰과 예상 소스 해시 |
| COMMAND/PREPARED | 실제 AST 명령, launcher 관찰. 원본 인자는 입력에 있고 이곳에 반복하지 않음 |
| COMMAND/STARTING | 이번 실행이 연 stderr 경로 |
| COMMAND/RUNNING | Popen 이후 관찰한 PID. 없는 PID는 만들지 않음 |
| COMMAND/PROCESS_EXITED | wait로 관찰한 process_returncode. 정상 종료의 compiler_status 또는 시간 초과의 timed_out |
| COMMAND/FINISHED | AST 처리 status, 오류 정보, 이번 stderr의 처리 후 관찰 |
| MANIFEST_PENDING/COMMITTED | 같은 임시 manifest의 예정·확정 해시와 결과 수 |
| RUN_END | 처리 종료 상태. FINISHED도 모든 명령의 OK를 뜻하지 않음 |

관찰 정보는 해당 이벤트에 포함한다. 과거 관찰 사전을 메모리에 누적하지 않는다.
같은 경로를 나중에 다시 관찰했으면 시각도 따로 남긴다. 관찰 해시는 불변 스냅샷 보장이 아니다.
launcher 하나의 해시로 도구체인 전체·라이브러리·생성 헤더의 동일성을 증명하지 않는다.
그 범위는 별도 검증 증거를 --evidence로 연결한다.

## 추가 쓰기와 P1 중단 정책

각 이벤트를 UTF-8 JSON과 줄 끝 개행으로 직렬화한다. write가 반환한 실제 길이만큼 반복하고,
짧은 쓰기도 처리한다. 후보 해시는 실제로 쓴 바이트만 반영한다.
write/flush/close가 성공한 뒤에만 승인 seq/bytes/누적 SHA-256을 갱신한다.
해시 객체·바이트 수·순번은 하나의 커서로 함께 게시한다. 파일 저장 후 이 커서 게시 직전·직후에
Ctrl+C가 발생해도 아래 중단 재구성으로 실제 저장된 완전한 이벤트를 확인한다.
전체 입력·저널을 이벤트마다 다시 읽거나 해시하지 않는다.

기록 오류는 별도 RecordingError로 전달한다. 다음 명령을 실행하지 않고,
직접 실행한 자식이 미회수 상태이면 kill 후 wait한다. 이미 회수한 자식을 다시 종료하지 않는다.
관찰한 종료 코드·AST 결과를 COMPILER_ERROR/AST_ERROR로 바꾸지 않는다.
오류 단계는 PREPARATION/EXECUTION/POST_EXECUTION/MANIFEST_CHECKPOINT/FINALIZATION이다.

실패 요약 저장은 한 번 시도한다. 이것도 실패하면 반복하지 않고 CLI stderr·종료 코드 2로 알린다.
마지막 저장본·남아 있는 임시 파일·저널 꼬리를 보존한다. 저장 불가 시 실패 표시 자체가 없을 수 있다.
쓰기 도중 Ctrl+C도 기록을 안전하게 이어 쓸 수 없으므로 RECORDING_FAILED로 중단한다.
Clang 대기 중 Ctrl+C는 직접 자식을 정리한 뒤 INTERRUPTED를 기록한다.
프로세스 그룹 전체·후손 프로세스 종료까지 보장하지 않는다.

Ctrl+C의 중단 요약은 메모리의 counts·manifest 사본을 그대로 저장하지 않는다.
직접 자식 정리 후 기존 시작 요약과 저장된 저널을 엄격한 복원기로 검증하고, 완전한 접두부의
바이트·순번·해시와 집계·마지막 확정/예정 manifest를 재구성한다. 이때만 저널을 다시 순회하고
접두부 해시 객체를 복구하므로 중단 시 선형 읽기 비용이 추가되며 정상 명령별 비용은 바뀌지 않는다.
완전한 이벤트가 저장됐다면 그 관찰을 보존하고, manifest가 교체됐지만 COMMITTED 이벤트가 없으면
PENDING_MATCH로 남긴다. COMMITTED 이벤트를 추측해 추가하지 않는다.
부분 꼬리·손상·기존 기록 실패가 있으면 정상 종료 이벤트를 덧붙이지 않고 기록 오류로 중단한다.
복원기의 종료 집계·manifest 불일치 검사는 그대로 유지한다. 재구성은 Clang 자동 재실행이 아니다.

## 중단 복원 규칙

- 입력 해시·run ID, 이벤트 연속 순번·run ID, 명령 원본 순번·ID·선택 순번·허용 상태 전이를 검사한다.
- active_command와 unacknowledged_event의 명령 참조도 입력 목록의 정확히 한 명령에 대응해야 한다.
  범위 밖·자료형 오류·ID와 순번 불일치·매칭되지 않은 참조를 거부한다. 미승인 이벤트가 아직 한 바이트도
  쓰이지 않았더라도 같은 검사를 적용하며, 승인된 진행 상태에서 가능한 다음 전이인지 확인한다.
  실패 스냅샷은 승인된 상태 또는 그 미승인 관찰과 일치해야 한다. 정상 RECORDING_FAILED는 계속 복원한다.
- 입력의 예상 명령 목록을 순회한다. 실행되지 않은 명령도 PENDING으로 추적하며 파일명으로 중복 제거하지 않는다.
- 마지막 개행 없는 줄은 tail_bytes로 보고하고 그 앞의 완전한 줄만 복원한다. 개행으로 끝난 손상된 줄은 위치와 무관하게 거부한다.
- 오래된 RUNNING 시작 요약은 정상이다. 그 요약의 접두부 길이·순번·해시가 맞고 이후 이벤트가 유효하면 INCOMPLETE로 복원한다.
- 요약의 접두부 해시·길이·순번이 틀리면 정상 미완료와 구분해 ValueError로 거부한다.
- FINISHED/INTERRUPTED/PREPARATION_FAILED 요약은 전체 저널 길이·해시·RUN_END 상태·집계·확정 manifest와 일치해야 한다.
- RECORDING_FAILED는 승인된 접두부와 그 뒤의 미승인 이벤트를 구분한다. 완전한 미승인 줄은 실패 요약의 이벤트와 일치해야 하고,
  부분 꼬리는 그 이벤트 직렬화 바이트의 접두부여야 한다. 실패 뒤의 추가 이벤트는 거부한다.
- 복원의 counts/completed_count는 실패 실행에서 승인된 접두부만 집계한다. observed_counts에는 완전하지만 미승인인 관찰이 포함될 수 있다.
  실패 요약의 active_command에도 실제 관찰이 남을 수 있지만 AST 검증 성공으로 자동 집계하지 않는다.
- 선택 callback인 on_command/on_observation은 순회하며 관찰을 전달한다. 전체 검증이 끝나기 전 값은 잠정 자료다.
  callback이 모든 값을 수집하면 그 메모리는 호출자 부담이며, 기본 복원기는 한 명령과 작은 집계만 보관한다.

## manifest와의 연결

1. 같은 디렉터리에 임시 manifest를 완성하고 정확한 해시를 계산한다.
2. MANIFEST_PENDING 이벤트를 저장·flush한다.
3. manifest.json으로 교체한다.
4. 같은 링크의 MANIFEST_COMMITTED 이벤트를 저장·flush한다.

예정·확정 링크의 경로·해시·결과 수와 순서를 검사하고 현재 manifest 해시를 대조한다.
COMMITTED는 확정 링크와 일치, PENDING_MATCH는 예정 내용이 게시됐으나 확정 기록이 없음을 뜻한다.
NOT_PUBLISHED는 첫 게시 전 파일 부재다. 재사용 경로에서 이전 manifest가 남으면
UNLINKED_EXISTING_MANIFEST로 표시하며 새 실행의 성공 근거로 사용하지 않는다.
이미 확정한 manifest가 어느 알려진 해시와도 맞지 않으면 거부한다.
예정·확정 해시가 같으면 내용의 일치까지만 확인할 수 있고 어느 교체가 수행됐는지 단정하지 않는다.
JSON 세 파일과 manifest는 하나의 트랜잭션이 아니다. fsync 기반 전원 장애 내구성은 제공하지 않는다.
동시 실행 잠금·기존 결과 보관·자동 재개를 추가하지 않았다. 실행마다 새 출력 경로를 사용한다.

## 성능 검증과 남는 비용

`tests/test_ast_run_performance.py`는 Clang 실행·도구 바이너리 읽기 없이 동일 크기 인자와 고정 크기
모의 체크포인트 이벤트를 기록한다. 실제 AST manifest 생성·누적 비용은 측정에 포함하지 않는다.
입력 build와 선택 목록을 먼저 할당한 후 tracemalloc으로 기록기의 추가 Python 할당 최대값을 잰다.
누적 쓰기량은 입력·이벤트·요약에 쓴 논리 바이트 합이며 물리 디스크 쓰기량·RSS·최대 디스크 점유량과 다르다.

```sh
"$ANALYZER_ROOT/.venv/bin/python" "$ANALYZER_ROOT/tests/test_ast_run_performance.py"
```

이번 로컬 독립 측정 결과(바이트, 실행마다 경로·시각·할당자 상태에 따른 작은 차이 가능):

| 명령 수 | 누적 기록 바이트 | 추가 Python 메모리 최대 | 요약 저장 횟수 |
|---:|---:|---:|---:|
| 64 | 276194 | 1134114 | 3 |
| 128 | 550531 | 1110964 | 3 |
| 256 | 1101315 | 1096731 | 3 |

각 규모에서 전체 build의 정규 표현 순회는 한 번, 입력 명령 직렬화는 명령당 한 번,
기록 파일 전체 재해시는 0회였다. 테스트는 쓰기량 증가율과 추가 메모리 증가 한계도 검사한다.
이 수치는 전체 커널 AST 실행의 성능 보장이 아니다.

남은 비용은 기존 CLI의 build 전체 읽기, facts/functions 누적, 명령별 전체 manifest 재저장·해시,
실제 실행에서 launcher를 매번 해시하는 비용, 후속 Analyzer 메모리다. 이번 P2는 실행 기록의 반복 저장만 개선한다.

## 기존 대표 3개 결과와 향후 결합

기존 run-003/ast-representative-001에는 별도 실행 전후 증거·manifest·해시 목록이 있지만
이번 버전 2의 입력·저널·요약은 없다. 기존 결과를 수정하거나 소급 변환하지 않는다.
이 증거는 기존 분석기 e86f6e0으로 대표 3개(Binder·eventfd·socket)가 모두 OK, 종료 코드 0이었음을 확인한 것이다.
위 기존 실행은 v2 기록기의 실제 커널 적용을 검증한 결과가 아니다. fixture 테스트 성공과 이 범위를 구분한다.
정식 결합기는 원본 build·선택 명령·directory/arguments·설정·소스 해시와 기록/manifest 연결을 검증한다.
같은 ID가 다른 작업 경로·인자를 뜻하면 충돌로 거부해야 하며 파일명·함수명으로 근거를 합치면 안 된다.
현재 복원 함수는 결합기나 전체 도구체인 검증기가 아니며, 기존 결과의 자동 승인을 제공하지 않는다.

2026-10-26에는 분석기 `e4b59c7`로 같은 대표 TU 3개를 별도 실행했다. 모두 `OK`·Clang 종료 코드 0이며
복원은 `FINISHED`, 완료 3개·`OK` 3개, 저널 꼬리 0바이트, manifest `COMMITTED`였다. 입력·저널·manifest
해시 연결이 유효하고 기존 AST와 의미상 동일했다. 로컬 증거 식별자는
`ast-v2-representative-20261026T070213Z-gyde7sm6`이며 [재현 문서의 증거 안내](README.md#2026-10-26-v2-대표-커널-검증-결과)에 파일별 역할을 기록했다.
전체 AST·실제 커널 강제 중단·다른 PC 재현은 미검증이다. 이 정상 실행 성공으로 중단 정책 전체의 실제 커널 검증을 대신하지 않는다.

## 정식 ast-merge의 v2 설계 변경안

이 절은 기존 메모리 기반 `merge_for_experiment()`에서 정식 기능으로 옮기는 계약이다.
기존 설계의 제목 앵커는 링크를 위해 유지한다. 정식 결합은 묶음별 Analyzer 결과가 아니라
각 실행의 AST 근거를 검사해 하나의 공용 manifest로 만든다. 파일명·함수명으로 근거를 줄이지 않는다.

| 항목 | 기존 시험용 결합에서 정식 v2 결합으로 바꿀 부분 |
|---|---|
| 입력 검증 | manifest만 받는 대신 실행이 끝난 각 디렉터리의 `run-input.json`·`run-events.jsonl`·`run-record.json`·manifest를 연결해 `recover_run()`으로 검증한다. callback 값은 복원이 끝날 때까지 잠정 자료로 취급한다. |
| 원본 build 대응 | 원본 build의 전체 예상 명령을 기준으로 `build_command_index`·ID·file·arguments·requested_directory·실제 directory를 대조한다. 실행 내부의 `selection_index`를 원본 순번으로 사용하지 않는다. CLI 입력의 `FILE_BYTES` 해시를 원본 build와 대조하고 API의 `IN_MEMORY_CANONICAL_JSON`을 같은 바이트 해시로 간주하지 않는다. 초기 CLI 범위는 `FILE_BYTES`로 한정한다. |
| 출처 확인 | 설정·소스 루트·원본 DB·소스와 헤더 근거의 해시, 원본 인자와 compiler override를 반영한 실제 AST 명령, launcher 관찰과 별도 도구·생성 헤더 증거를 대조한다. `recover_run()`의 구조·해시 검증만으로 같은 빌드 출처가 입증되지는 않는다. 성공 근거에 필요한 예상값과 관찰값의 불일치·`UNAVAILABLE`·필수 출처 증거 부재를 거부하며, `--evidence` 파일의 해시 존재만으로 그 내용까지 검증됐다고 간주하지 않는다. |
| 중복·누락 | 원본 build 자체의 중복 ID와 실행 사이의 중복 명령을 거부한다. 같은 ID인데 directory나 인자가 다르면 충돌이다. 입력 선택 목록·저널의 최종 명령·manifest entry·facts/functions의 command_id와 TU를 서로 대조해 고아 근거·과잉/누락 명령을 거부하고, 최종 출력은 원본 build 순서로 정렬한다. |
| 실패 상태 보존 | 실행의 `FINISHED`와 명령의 `OK`를 구분한다. 정상적으로 기록된 `COMPILER_ERROR`·`AST_ERROR`, 오류 정보·관찰된 종료 코드·stderr를 유지한다. 종료 코드를 관찰하지 못한 실패에 코드를 만들어 넣지 않는다. 명령 오류 때문에 CLI가 2로 끝난 실행도 기록이 완전하면 결합 대상이 될 수 있다. |
| 순차 처리 | 부분 실행을 하나씩 복원하고 큰 JSON 배열은 스트리밍으로 읽는다. 모든 facts/functions나 callback 결과를 리스트로 모으지 않는다. 명령 대응·원본 순서 정렬·입력 해시 조회는 임시 SQLite 저장소를 사용한다. 단일 명령/레코드와 파서·캐시·설정·실행별 도구/루트 목록의 메모리 비용은 남는다. |
| 안전한 출력 | 입력과 겹치지 않는 새 출력 경로만 허용한다. 같은 파일시스템의 임시 디렉터리에서 결과·검증 보고·출처 연결과 해시를 완성한 후 최종 경로에 게시한다. 게시 직전 입력 해시를 재확인하고 변경을 거부한다. 출력 경로의 동시 선점도 덮어쓰지 않도록 처리하며 오류 시 성공 결과를 게시하지 않는다. 원본을 수정하거나 실행·결합을 자동 재개하지 않는다. |

초기 정식 결합은 복원 `FINISHED`·꼬리 0바이트·manifest `COMMITTED`인 완전한 실행만 받는다.
`INTERRUPTED`·`INCOMPLETE`·`RECORDING_FAILED`·`PENDING_MATCH`는 진단으로 남기고 정상 결합을 거부한다.
완료된 명령의 컴파일/AST 오류를 보존하는 것과 불완전한 실행을 승인하는 것은 별개다.
출처 검사의 필수 필드는 명령이 실제 도달한 단계에 따라 정한다. 실행 파일 부재 등으로 끝난 `AST_ERROR`는
그 부재·오류 관찰을 보존하며, 존재하지 않는 launcher 해시·PID·종료 코드나 성공 근거를 요구하거나 만들어내지 않는다.
중단 실행의 일부 결과를 가져오는 기능은 별도 후속 설계로 미룬다.

결합 출력의 AST 스키마는 기존 `gki-surface/1`을 유지하고, 별도 결합 보고서에 원본 build와 각 입력 실행의
run ID·입력/저널/manifest 해시·명령 대응·상태별 수를 연결한다. 결합을 새 Clang 실행으로 표현하거나
원본 실행의 v2 저널을 합쳐 새 실행 기록처럼 만들지 않는다. stderr 참조는 유효성을 검사하고 원본 경로와 해시를 보존한다.
초기 출력은 원본 증거를 함께 보존하는 사용을 전제로 하며, 독립 배포를 위한 stderr 복사는 별도 범위다.

일반 결합의 누락 검사는 제공된 원본 build 전체를 기준으로 하며, 이번 build에서는 2,867개 명령이다.
원본 컴파일 DB 2,873개 중 가져오기에서 제외된 생성 C 파일
6개는 별도 제외 목록으로 계속 집계한다. 결합 성공을 이 6개의 AST 성공이나 원본 DB 전체 검증 완료로 표시하지 않는다.

다음 계약은 공용 모델·Analyzer·v2 기록 형식·`recover_run()` API를 바꾸지 않는다.

### 사용법과 승인 범위

```sh
"$ANALYZER_ROOT/.venv/bin/gki-surface" ast-merge \
  --build "$ORIGINAL_BUILD" \
  --run "$AST_PART_A" --run "$AST_PART_B" \
  --provenance "$MERGE_PROVENANCE" \
  --output-dir "$NEW_MERGED_OUTPUT"
```

`--run`은 반복할 수 있다. 파일 내용으로 식별하는 원본 build와 모든 부분 실행을 전달한다.
원본 build를 결합할 부분에 맞춰 축소하거나 다시 쓰지 않는다. build 전체가 정확히 한 번씩 대응해야 한다.
현재 대표 커널 3개만 원본 build와 대조하면 나머지 명령 누락으로 거부하는 것이 정상이다.
첫 입력 범위는 CLI가 `FILE_BYTES`로 기록한 v2 실행이다. 메모리 사전의 `IN_MEMORY_CANONICAL_JSON`은 받지 않는다.

각 run에는 `run-input.json`, `run-events.jsonl`, `run-record.json`, `manifest.json`이 있어야 한다.
완료 명령 수가 선택 명령 수와 같고 위 복원 조건을 만족해야 한다. `selection_index`는 실행 내부 순번이며
원본 순번은 `build_command_index`다. 원본 인자·파일·요청/실제 작업 디렉터리·ID·소스 해시를 대조한다.
실제 AST 명령은 원본 인자와 명시적인 compiler override로 다시 계산하고 저널·entry와 비교한다.
facts/functions는 해당 실행의 `command_id`·TU·실제 소스/헤더의 해시에 연결돼야 한다.
명령·해시 연결뿐 아니라 실제 producer가 만드는 레코드 구조도 한 항목씩 검사한다.
fact의 `struct`·`name`·`bindings`와 function의 `trivial_stub`·`calls` 등 Analyzer가 소비하는
필수 필드 및 자료형이 잘못되면, 기록 파일의 해시가 서로 맞더라도 거부한다.
각 명령 안의 근거 순서도 유지하며 Clang이 성공 처리하지 않은 명령에 AST 근거를 붙이지 않는다.
Clang 종료 코드 0·`compiler_status=OK` 뒤 원시 AST 파일 삭제 같은 후처리에서 실패하면
`AST_ERROR`이면서 이미 수집한 근거가 남을 수 있다. 이때는 실제 근거와 오류 상태를 함께 보존하며 전체 성공으로 표시하지 않는다.
Analyzer는 기존 정책대로 entry가 `OK`인 명령의 근거만 사용한다. 오류 명령의 근거를 보존하는 것이
그 근거를 성공한 분석 입력으로 승인한다는 뜻은 아니다.

CLI 종료 코드는 결합 검증과 AST 성공을 구분한다.

| 종료 코드 | 의미 |
|---|---|
| 0 | 결합 검증 성공, 원본 build의 모든 명령이 `OK` |
| 1 | 결합 검증 성공, 완전하게 기록된 `COMPILER_ERROR` 또는 `AST_ERROR` 포함 |
| 2 | 입력·출처·명령 대응 검증 실패 또는 출력 실패. 최종 출력 미게시 |

종료 코드 0도 가져오기에서 제외된 원본 DB 항목의 AST 성공을 뜻하지 않는다.
제외 목록과 원본 DB·build·결합 명령 수는 입력에서 계산하며 2,873/2,867/6을 제품 코드에 고정하지 않는다.

### 출처 증거의 형식과 내용 검사

모든 증거 참조 `ref`는 `{"path": "절대경로", "sha256": "64자리 소문자 SHA-256"}` 형식이다.
실행 증거에는 실제 로컬 절대경로를 사용하되 공유 문서에 개인 경로를 고정하지 않는다.
지원하는 출처 프로필은 `local-build-v1`이다. 이 이름은 같은 PC의 보존된 입력을 검사한다는 뜻이며,
도구를 실행하거나 파일을 다운로드하지 않는다. 모르는 format/version/profile은 거부한다.

| JSON 자료 | format / version | 필수 필드 |
|---|---|---|
| `--provenance` 목록 | `gki-surface/ast-merge-provenance` / 1 | `profile="local-build-v1"`, `build` ref, `build_evidence` ref, `runs` 배열 |
| build 증거 | `gki-surface/ast-merge-build-evidence` / 1 | `source_root`, `target`, `config` ref, `compile_database` ref, `artifacts` ref 배열, `invocation` |
| run 증거 | `gki-surface/ast-merge-run-evidence` / 1 | `build` ref, `build_evidence` ref, `source_root`, `config` ref, `compile_database` ref, `tools`, `generated_roots`, `generated_headers`, `commands` |

목록의 각 `runs` 항목은 `directory`, `run_id`, `evidence` ref를 가진다. 전달한 run 디렉터리와
정확히 대응하며 run ID의 중복·누락·예상 밖 항목을 거부한다. 목록과 증거의 build 참조는
`--build`의 경로·바이트 해시와 같아야 한다. build 증거의 `target`은 build의 타깃과 같아야 하고,
`source_root`·config·원본 DB·산출물 목록도 build에 연결된 실제 내용과 대조한다.
`invocation`은 `argv` 문자열 배열, 절대경로 `cwd`, 실제 기록된 `exit_code=0`을 요구한다.
빌드 성공을 단순히 `ARTIFACTS_PROVIDED` 표시만으로 판단하지 않는다.

run 증거는 **AST 실행 전에 작성해 `ast --evidence "$RUN_EVIDENCE"`로 관찰에 연결**한다.
결합기는 해당 파일 해시가 실행의 `INPUT_OBSERVED`에 성공 관찰로 기록됐는지도 검사한다.
현재 새 형식과 연결되지 않은 과거 preflight 자료를 나중에 새 형식으로 작성해 실행 전에 존재한 것처럼 승인하지 않는다.
기존 대표 3개의 preflight·검증 결과는 그 당시 형식과 범위의 증거로 계속 보존한다.

run 증거의 내용은 다음처럼 검사한다.

| 필드 | 내용 검사 |
|---|---|
| `commands` | 선택 명령마다 `build_command_index`, `id`, `file`, 실제 `directory`, `source_sha256`, `compiler_override`(문자열 또는 null). run 입력·원본 build·실행 직전 소스 관찰·AST 명령을 대조 |
| `tools` | 실제 실행 단계에 도달한 도구의 `launcher` ref, `real_binary` ref, `version`의 `exit_code=0`·비어 있지 않은 `stdout`. launcher는 실제 AST 명령에서 찾은 실행 파일과 같아야 함. 이 프로필의 real_binary는 launcher 옆의 `이름.real` 파일이 있으면 그 실제 경로, 없으면 launcher 자체의 실제 경로. 둘의 실행 권한·파일 해시를 확인하며 다른 중계기 형식은 자동 추측하지 않음. 결합 중 `--version`을 다시 실행하지 않음 |
| `generated_roots` | 보존된 생성 헤더 루트의 절대경로 배열. 선언한 루트가 접근 가능한 디렉터리인지 검사. `-I경로`·`-I 경로`·`-isystem 경로`·`-iquote 경로`의 존재하는 디렉터리 중 경로 요소에 `generated`가 있으면 해당 run 자체의 선언 루트가 포함해야 함 |
| `generated_headers` | 선언 루트 아래 `*.h` 목록의 ref 배열. 실제 목록과 정확히 대응하고 각 파일 해시가 맞아야 함. 빈 배열도 확인 범위를 뜻하며 임의로 파일이 있다고 채우지 않음 |
| config·DB·build 증거 | 서로의 경로와 해시를 대조하고 설정·DB 관찰 및 build 내용과 연결. JSON 해시가 맞아도 필드·명령·출처 불일치는 거부 |

#### 강제 포함 헤더의 실행 전 증거

실제로 실행한 명령에 `-include`·`-imacros`가 있으면 해당 `commands` 항목에는 다음 증거가 추가로 필요하다.
강제 헤더가 없는 명령은 `forced_headers`를 생략하거나 빈 배열로 기록할 수 있다.

| 필드 | 필수 내용 |
|---|---|
| `forced_headers` | 강제 옵션마다 원본 `arguments`에서 옵션이 있는 `argument_index`, `option`(`-include` 또는 `-imacros`), 옵션 다음 인자 그대로인 `spelling`, 실제 파일의 `resolved` ref |
| `forced_header_scan` | `format="gki-surface/clang-forced-header-scan"`, `version=1`, 실제 `argv` 문자열 배열, 절대경로 `directory`, `exit_code=0`, 보존된 전처리 `stdout`·`stderr` ref |

경로를 해석하는 별도 준비 실행은 **AST보다 먼저 같은 Clang·작업 디렉터리에서 수행**한다.
`ast_command(original, compiler_override)`가 덧붙인 마지막 네 AST 옵션을 제외하고
`-E`, `-dI`, `-Wno-error`를 붙인 정확한 명령을 사용한다. 준비할 인자 배열은 다음과 같다.

```python
scan_argv = ast_command(command, compiler_override)[:-4] + ["-E", "-dI", "-Wno-error"]
```

`-E`는 전처리만 실행하고, `-dI`는 어떤 include를 처리했는지 출력에 남기게 한다.
그 실행의 stdout·stderr·종료 코드와 강제 헤더의 실제 파일·해시를 보존한 뒤 run 증거를 작성하고,
`ast --evidence`가 이 증거 파일의 해시를 AST 명령 전에 관찰하도록 한다.
결합기는 준비 실행을 대신 수행하거나 Clang 검색 순서를 흉내 내지 않는다.
보존된 명령·작업 디렉터리·종료 코드와 출력 해시를 대조한다. 전처리 출력의 첫 파일 표시는
실제 TU와 같아야 하며, `<built-in>` 준비 영역을 지난 뒤 주 소스로 돌아오는 flag `2` 표시도 필요하다.
두 경로는 실행 작업 디렉터리를 기준으로 실제 위치로 정규화해 TU와 정확히 비교한다.
파일명만 같거나 경로 문자열에 TU가 포함되는 것으로 승인하지 않으며, 다른 소스이거나 표시가 빠지면 거부한다.
그 뒤 전처리 출력의 `<built-in>` 영역에서
`#include` 또는 `#__include_macros`와 그 뒤의 파일 진입 표시를 읽어 옵션의 철자와 실제 선택 경로를 연결한다.
따라서 `-Iinclude -include forced.h`처럼 작업 디렉터리 밖의 검색 경로에서 찾은 헤더도,
실제 Clang 출력으로 입증된 경로이면 검증할 수 있다. 절대경로 옵션도 같은 증거를 요구한다.

옵션·철자·실제 경로·파일 해시가 하나라도 다르거나, 파일 진입 표시가 없거나 중복되어 모호하면 거부한다.
지원하지 않는 출력 형식·문자열 escape도 추측해서 해석하지 않는다. include guard 등으로 파일 진입 표시가
생략된 경우에는 이 첫 증거 계약으로 해석을 입증할 수 없어 거부할 수 있다.
이 계약은 옵션과 피연산자가 분리된 형태만 지원한다. `-include파일`, `-imacros파일`, `-include-pch` 같은
형태와 같은 옵션·철자가 반복돼 대응을 구분할 수 없는 경우도 명확히 거부한다.
실제 AST 명령에 남는 `-Wp,`, `-Xpreprocessor`, `-Xarch_`, `-Xclang`, `-Xopenmp-target` 접두사의
전달 형식도 거부한다. 이 페이로드를 해석하지 않으므로 강제 헤더가 없다고 승인하지 않으며,
`-Wp,@response-file`·`-Xclang=...`도 거부 대상이다. 검사는 기록기가 덧붙인 AST 옵션을 제외한
실제 실행 명령에 적용한다. 원본 명령의 의존성 옵션을 `ast_command()`가 제거해 실제 AST에 남지 않는
경우까지 거부하지는 않는다. 기존 `@response-file` 거부 정책은 유지한다.
현재 헤더의 해시만 구해 과거 AST 입력으로 대신하는 경로는 없다.
컴파일러 실행 전 끝난 `AST_ERROR`에 관찰하지 못한 파일 해시나 준비 실행 결과를 만들어 넣지 않는다.
run 증거에 필요한 필드를 추가하는 계약이며 v2 기록 형식·`recover_run()` API는 바꾸지 않는다.
기존 증거를 소급 변환하거나 과거 실행에 준비 기록이 있었다고 주장하지 않는다.

실행 파일 부재로 끝난 명령에는 부재 관찰과 오류를 보존하고 존재하지 않는 도구·PID·종료 코드를 만들지 않는다.
도구 버전의 저장값은 보존된 관찰이며, 결합기가 과거 프로그램 실행 자체를 다시 증명한다는 뜻은 아니다.
build 증거의 성공 명령 기록도 저장된 선언과 입력 사이의 일관성을 검사하며, 서명된 실행 증명이나 실제 빌드 재실행을 제공하지 않는다.
생성 헤더 검증 범위는 **선언된 루트와 파일**이다. 모든 include 의존성·도구체인 전체·시스템 라이브러리의 완전한 목록을
입증하지 않는다. 근거가 직접 가리키는 소스·헤더는 이 목록과 별개로 각각 해시를 검사한다.

### 출력 보고서와 큰 자료 처리

최종 디렉터리에는 공용 AST `manifest.json`과 별도 `merge-report.json`을 게시한다.
보고서 format은 `gki-surface/ast-merge-report`, version은 1이다. 원본 build·출처 목록·각 실행의 기록과
manifest 해시, run ID, 원본 순서별 명령 대응, 상태별 집계, 제외 목록, 출력 manifest 해시와 검사 범위를 담는다.
`validation_status="VALID"`와 `all_build_commands_ok`를 분리하고, 원본 DB 제외 항목이 있으면
`original_database_complete`를 성공으로 표시하지 않는다. 결합기는 새 AST를 실행하지 않으며 새 v2 run을 생성하지 않는다.

`ijson`으로 큰 배열을 한 항목씩 읽고, 복원 callback·명령별 근거는 디스크 기반 임시 SQLite 저장소에 기록한다.
복원 전체가 성공하기 전 자료는 잠정 자료이며 출력으로 승인하지 않는다. 원본 순서로 임시 구획을 읽어 JSON을 완성한다.
전체 facts/functions 배열과 callback 결과를 Python 리스트에 모으지 않는다. 명령 메타데이터·입력 해시·정렬 인덱스는
디스크에서 명령/파일 수에 비례해 증가한다. Python 메모리는 단일 명령·이벤트·근거 레코드, 파서 버퍼,
설정 객체, 한 실행의 도구/생성 루트 목록과 CLI의 run 목록에 필요하다. 큰 단일 함수 요약은 한 레코드만큼 메모리를 쓴다.
SQLite는 표준 라이브러리의 임시 내부 저장 수단이며 외부 입력·출력 형식이 아니다. 캐시는 약 2MiB로 설정하고
정렬 임시 저장을 디스크로 지정한다. 이 네이티브 캐시·할당은 Python `tracemalloc` 측정에 포함되지 않는다.
임시 디스크·원본 입력 반복 읽기 비용도 남는다. 후속 Analyzer의 전체 manifest 읽기·분석 메모리는 해결하지 않는다.

보고서 `metrics.bytes_written`은 보고서 쓰기 전까지 SQLite에 넘긴 JSON 본문과 완성 manifest의 논리 바이트 합이다.
보고서 자체·명령 대응 보고 줄·SQLite 페이지/인덱스·물리 디스크 쓰기·입력 읽기는 제외하며 `bytes_written_scope`에 범위를 남긴다.
`elapsed_seconds`는 출력 작성·최종 입력 재검사·게시 전까지의 검증/임시 저장 시간이다.
성능 시험은 이 값과 별도로 `merge_ast()` 전체 호출 시간을 측정한다. 전체 시간·디스크 점유·RSS를 이 필드로 대신하지 않는다.

stderr의 원본 참조와 해시를 검사·보존하므로 결합 후에도 원본 실행 디렉터리를 보관한다.
원본 manifest의 상대 stderr 경로는 그 실행의 `cli_directory` 기준으로 해석하고 같은 파일의 절대경로로 결합 출력에 남긴다.
원본 manifest·stderr는 변경하지 않는다. 보고서의 `checked_inputs`·`unavailable_inputs`는 `MERGE_VALIDATION` 관찰임을 표시하며,
과거 AST 실행에서 관찰된 해시·PID·종료 코드를 새로 만들어내지 않는다.
stderr·도구·헤더를 독립 배포 묶음으로 복사하는 기능은 이번 범위에서 제외한다.

### 입력 변경 감지와 게시 안전성

종료된 입력만 사용하며 읽기 전후 및 게시 직전에 입력 해시를 확인해 변경이 발견되면 거부한다.
여러 파일을 동시에 고정하는 스냅샷이나 동시 실행 잠금은 아니다. 입력을 다른 프로세스가 변경하지 않아야 한다.
출력 보호 범위는 build·출처 목록·run 디렉터리뿐 아니라 `source_root`, 선언된 생성 루트,
부재로 추적하는 입력 경로도 포함한다. 보호 경로와 출력의 부모 심볼릭 링크를 실제 위치로 해석해
어느 쪽이 다른 쪽을 포함하는지 검사한다. 문자 접두사가 같은 별도 형제 디렉터리는 포함 관계가 아니다.
출력 또는 임시 디렉터리의 부모가 입력 트리 안에 있으면 **임시 파일·디렉터리를 만들기 전에 거부**한다.
입력과 겹치지 않는 새 출력만 허용하고, 최종 출력과 같은 파일시스템의 임시 디렉터리에서
manifest·보고서·해시를 완성한 다음 Linux `renameat2(AT_FDCWD, ..., RENAME_NOREPLACE)`로 디렉터리를 게시한다.

**원자적 게시**는 결과 두 파일이 완성된 디렉터리를 한 번에 공개하는 성질이다.
**기존 출력 미덮어쓰기**는 대상이 이미 존재하거나 다른 작업이 먼저 선점하면 실패시키는 별도 성질이다.
일반 `replace()`나 `exists()` 검사 후 이름 변경으로 둘째 조건을 대체하지 않는다.
지원 함수·파일시스템이 안전한 연산을 지원하지 않으면 오류로 종료하고 덮어쓰기로 후퇴하지 않는다.
쓰기·검증·게시 실패 시 최종 결과를 게시하지 않고 원본과 기존 출력은 보존한다.
이 보장은 정상 파일시스템 연산 기준이며 `fsync` 기반 전원 장애 내구성은 제공하지 않는다.

전용 시험은 실제 Clang의 작은 fixture 동등성, 같은 index/build의 Analyzer 결과 동등성,
충돌 근거·오류 상태 보존, 중복·누락·참조/출처 변조·불완전 실행 거부와 입력 변경·출력 충돌·쓰기/게시 실패를 다룬다.
성능은 Clang 없는 합성 자료로 메모리·논리 쓰기량·시간을 측정한다. 기록기 성능 수치를 결합기 성능이나
전체 커널 AST·전체 Analyzer의 성능 증거로 재사용하지 않는다.

### 리뷰 수정 전 첫 구현의 실제 검증 결과

2026-10-26, 기준 common과 고정 Clang을 지정한 전체 시험은 **169개 통과·실패 0·건너뜀 0**이었다
(14.591초, 종료 코드 0). 기존 112개에 결합 전용 55개와 합성 성능 시험 2개가 더해졌으며,
기존 분할 실험 7개는 정식 결합기를 직접 호출하도록 바꿔 통과했다. 작은 fixture에서 실제 Clang의
일괄/분할 결과와 같은 index/build를 사용한 Analyzer 결과의 동등성, 충돌 근거 보존을 확인했다.
해시를 재연결한 참조/출처 변조, 완전한 오류 결과, 불완전 실행, 입력 변경, 출력 선점·쓰기·게시 실패도 검사했다.
이 수치는 이후 리뷰에서 발견한 강제 헤더·레코드 구조·출력 보호 문제를 수정하기 전의 과거 결과다.
당시 합성 fixture의 잘못된 fact 구조도 뒤의 회귀 수정에서 바로잡았으며, 아래 수치를 수정 후 성능으로 재사용하지 않는다.

별도 성능 실행은 Clang 없이 준비한 합성 자료의 `merge_ast()` 호출만 측정했다.
명령 수는 4개로 고정하고 각 레코드에 약 1KiB의 측정용 문자열을 넣었다. 단위는 바이트다.

| facts 수 / functions 수 | 입력 manifest 크기 | 논리 쓰기량 | Python 최대 할당 | 전체 결합 시간 |
|---:|---:|---:|---:|---:|
| 128 / 128 | 335999 | 680369 | 1551565 | 0.073초 |
| 1024 / 1024 | 2678503 | 5363585 | 2226268 | 0.475초 |
| 8192 / 8192 | 21431215 | 42854673 | 2220858 | 3.763초 |

명령 메타데이터를 따로 확인한 16/64개 명령 시험에서는 논리 쓰기량 123312/486241바이트,
Python 최대 할당 1269815/1443082바이트, 전체 시간 0.046/0.148초였다.
합성 입력 생성은 측정에서 제외했고, Python 최대 할당은 `tracemalloc` 값이다. SQLite 네이티브 메모리·RSS·
물리 디스크 쓰기·최대 디스크 점유량은 이 값이 아니며 시간은 호스트 상태에 따라 달라진다.

기존 대표 커널 v2 실행의 3개 결과만 원본 build 전체와 대조하면 **누락으로 거부하고 출력하지 않음**도 확인했다.
이는 전체 커널 결합 성공이나 과거 preflight의 새 출처 형식 승인을 뜻하지 않는다.
기존 v2 증거 19개와 이전 실행 증거 106개 파일의 해시가 보존됐는지도 확인했다.
이번 구현·시험의 로컬 증거 식별자는 `ast-merge-validation-lfdhseor`이며 `output/` 아래 Git 제외 자료다.
`final-tests.exit.json`·`final-tests.stderr.log`, `final-performance.json`, `kernel-subset-refusal.json`,
`preservation.json`에서 실제 명령·종료 코드·수치·검증 범위를 확인한다. 원본 로그·대용량 자료는 Git에 넣지 않는다.

### 리뷰 재현 문제 수정 후 검증 결과

2026-10-26, `t0uch3`의 `dc830d2` 이후 미커밋 구현에서 발견한 네 문제를 회귀 시험으로 먼저 재현했다.
강제 헤더의 과거 해시 미검사와 `-I` 상대 경로 오거부는 수정 전 6개 시험에서 실패 6건·오류 2건으로,
레코드 구조 미검사는 잘못된 입력을 승인하는 하위 사례 48건으로, 출력 보호 누락은 실패 8건으로 확인했다.
로그는 각각 `forced-before.log`, `records-before.log`, `output-before.log`에 보존했다.

수정 후 관련 시험은 **82개 통과**, 기준 common과 고정 Clang을 지정한 전체 시험은
**194개 통과·실패 0·건너뜀 0**이었다(23.217초, 종료 코드 0).
추가 회귀 시험은 `test_ast_merge_forced_headers.py` 9개, `test_ast_merge_records.py` 6개,
`test_ast_merge_output.py` 10개다. 실제 작은 Clang 실행으로 `-include`·`-imacros`의 `-I` 상대 경로 정상 처리,
변경 헤더·해시가 맞는 잘못된 내부 참조 거부, 완전한 컴파일 오류 보존을 확인했다.
정상 및 후처리 오류가 있는 결합 manifest를 기존 Analyzer에 전달해 `OK` 명령의 근거만 사용하는 것도 확인했다.
출력 보호 시험은 소스·외부 생성 루트·부재 경로·부모 심볼릭 링크의 포함 관계를 검사하며,
거부 전에 임시 디렉터리 생성 함수가 호출되지 않는지도 확인한다.
기존 중복·누락·출처·오류 보존·동시 선점·쓰기/게시 실패 시험은 그대로 유지했다.

수정 후 별도 합성 측정도 실행했다. 단위는 바이트이며 명령 4개와 약 1KiB 측정 문자열을 사용했다.

| facts 수 / functions 수 | 입력 manifest 크기 | 논리 쓰기량 | Python 최대 할당 | 전체 결합 시간 |
|---:|---:|---:|---:|---:|
| 128 / 128 | 335999 | 680369 | 1553375 | 0.090초 |
| 1024 / 1024 | 2678503 | 5363585 | 2228975 | 0.505초 |
| 8192 / 8192 | 21431215 | 42854673 | 2222347 | 4.091초 |

16/64개 명령의 메타데이터 시험에서는 논리 쓰기량 123312/486241바이트,
Python 최대 할당 1271497/1444255바이트, 전체 시간 0.062/0.178초였다.
Python 할당량은 `tracemalloc` 결과이며 **RSS는 측정하지 않았다**. SQLite 네이티브 캐시·실제 프로세스 메모리,
물리 디스크 쓰기량·최대 디스크 점유량·전체 Analyzer의 메모리 사용량을 보장하는 수치가 아니다.

이번 수정의 로컬 증거 디렉터리는 `output/ast-merge-review-fixes-5oi3l4sv`다.
`validation.json`, `related-tests.log`, `full-tests.log`, `performance.json`, `preservation.json`을 확인한다.
기존 대표 실행의 19개와 이전 실행 증거 106개 파일의 해시는 모두 유지됐고, 커널 소스 변경도 없었다.
기존 증거를 새 출처 계약으로 소급 변환하지 않았다. 전체 커널 AST·재빌드·다른 PC 재현은 실행하지 않았다.

### 전달 형식과 주 TU 집중 수정 후 검증

앞선 검증 이후 집중 리뷰에서 재현한 전달 옵션 우회와 다른 TU의 전처리 기록 승인을 추가 수정했다.
`test_ast_merge_header_boundaries.py`의 최초 4개 시험은 수정 전 하위 사례 16건에서 실패했고,
수정 후에는 의존성 옵션 정상 보존 시험을 더한 **5개 시험이 통과**했다.
실제 고정 Clang으로 `-Wp,-include`·`-Wp,-imacros`, `-Wp,@response-file`, `-Xpreprocessor`,
`-Xclang=`, `-Xarch_host`의 실행을 확인한 뒤, 결합에서 이 불투명 전달 형식을 명시적으로 거부하는지 검사했다.
다른 디렉터리의 같은 파일명·TU 문자열을 포함한 다른 파일·최초/복귀 표시 누락·잘못된 복귀 경로도 거부한다.
같은 TU의 `./`·`..` 경로 정규화와 정상 `-include`·`-imacros`·`-I` 상대 헤더는 유지한다.
기록기가 제거한 `-Wp,-MMD,...` 의존성 옵션 때문에 정상 실행을 거부하지 않는지도 확인했다.
새 시험은 결합 중 subprocess 실행을 차단하므로 Clang을 새로 실행해 증거를 보완할 수 없다.

기준 common과 고정 Clang을 지정한 관련 시험은 **87개 통과**, 전체 시험은
**199개 통과·실패 0·건너뜀 0**이었다(30.813초, 종료 코드 0).
이번 수정에서는 별도 성능 수치나 RSS를 새로 측정하지 않았다. 위 성능 표는 각각 당시 측정값으로 유지한다.
로컬 증거는 `output/ast-merge-boundary-fixes-xn8_s0s5`의 `validation.json`, `regression-before.log`,
`regression-after.log`, `related-tests.log`, `full-tests.log`, `preservation.json`에서 확인한다.
기존 증거 19개·106개의 해시와 커널 트리는 보존했다. 저장된 실행 선언의 진실성에 대한 증명,
동시 입력 변경을 막는 스냅샷·잠금, 모든 Clang 옵션과 전처리 출력 형식의 지원은 제공하지 않는다.
