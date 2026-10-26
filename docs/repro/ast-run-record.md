# AST 실행 기록 버전 2

`gki-surface ast`는 공용 AST `manifest.json` 옆에 실행 기록을 자동 생성한다.
공용 `gki-surface/1`·Analyzer·기존 CLI 옵션은 유지한다. 결합기·SQLite·자동 재실행은 제공하지 않는다.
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
향후 결합기는 원본 build·선택 명령·directory/arguments·설정·소스 해시와 기록/manifest 연결을 검증해야 한다.
같은 ID가 다른 작업 경로·인자를 뜻하면 충돌로 거부해야 하며 파일명·함수명으로 근거를 합치면 안 된다.
현재 복원 함수는 결합기나 전체 도구체인 검증기가 아니며, 기존 결과의 자동 승인을 제공하지 않는다.

2026-10-26에는 분석기 `e4b59c7`로 같은 대표 TU 3개를 별도 실행했다. 모두 `OK`·Clang 종료 코드 0이며
복원은 `FINISHED`, 완료 3개·`OK` 3개, 저널 꼬리 0바이트, manifest `COMMITTED`였다. 입력·저널·manifest
해시 연결이 유효하고 기존 AST와 의미상 동일했다. 로컬 증거 식별자는
`ast-v2-representative-20261026T070213Z-gyde7sm6`이며 [재현 문서의 증거 안내](README.md#2026-10-26-v2-대표-커널-검증-결과)에 파일별 역할을 기록했다.
전체 AST·실제 커널 강제 중단·다른 PC 재현은 미검증이다. 이 정상 실행 성공으로 중단 정책 전체의 실제 커널 검증을 대신하지 않는다.

## 정식 ast-merge의 v2 설계 변경안

**아직 구현하지 않은 계획**이다. 기존 설계 근거는 `tests/test_ast_partition_experiment.py`의 메모리 기반
`merge_for_experiment()`와 위 결합 요구사항이다. 일괄·분할의 의미상 동등성, 원본 순서 복원,
파일명·함수명으로 근거를 합치지 않는 원칙은 유지하고 v2 때문에 달라지는 계약만 아래에 정리한다.

| 항목 | 기존 시험용 결합에서 정식 v2 결합으로 바꿀 부분 |
|---|---|
| 입력 검증 | manifest만 받는 대신 실행이 끝난 각 디렉터리의 `run-input.json`·`run-events.jsonl`·`run-record.json`·manifest를 연결해 `recover_run()`으로 검증한다. callback 값은 복원이 끝날 때까지 잠정 자료로 취급한다. |
| 원본 build 대응 | 원본 build의 전체 예상 명령을 기준으로 `build_command_index`·ID·file·arguments·requested_directory·실제 directory를 대조한다. 실행 내부의 `selection_index`를 원본 순번으로 사용하지 않는다. CLI 입력의 `FILE_BYTES` 해시를 원본 build와 대조하고 API의 `IN_MEMORY_CANONICAL_JSON`을 같은 바이트 해시로 간주하지 않는다. 초기 CLI 범위는 `FILE_BYTES`로 한정한다. |
| 출처 확인 | 설정·소스 루트·원본 DB·소스와 헤더 근거의 해시, 원본 인자와 compiler override를 반영한 실제 AST 명령, launcher 관찰과 별도 도구·생성 헤더 증거를 대조한다. `recover_run()`의 구조·해시 검증만으로 같은 빌드 출처가 입증되지는 않는다. 성공 근거에 필요한 예상값과 관찰값의 불일치·`UNAVAILABLE`·필수 출처 증거 부재를 거부하며, `--evidence` 파일의 해시 존재만으로 그 내용까지 검증됐다고 간주하지 않는다. |
| 중복·누락 | 원본 build 자체의 중복 ID와 실행 사이의 중복 명령을 거부한다. 같은 ID인데 directory나 인자가 다르면 충돌이다. 입력 선택 목록·저널의 최종 명령·manifest entry·facts/functions의 command_id와 TU를 서로 대조해 고아 근거·과잉/누락 명령을 거부하고, 최종 출력은 원본 build 순서로 정렬한다. |
| 실패 상태 보존 | 실행의 `FINISHED`와 명령의 `OK`를 구분한다. 정상적으로 기록된 `COMPILER_ERROR`·`AST_ERROR`, 오류 정보·관찰된 종료 코드·stderr를 유지한다. 종료 코드를 관찰하지 못한 실패에 코드를 만들어 넣지 않는다. 명령 오류 때문에 CLI가 2로 끝난 실행도 기록이 완전하면 결합 대상이 될 수 있다. |
| 순차 처리 | 부분 실행을 하나씩 복원하고 큰 JSON 배열은 스트리밍으로 읽는다. 모든 facts/functions나 callback 결과를 리스트로 모으지 않고 임시 파일에 순차 기록한다. 원본 순서 정렬에는 디스크 기반 임시 구획을 사용하고, 중복·누락 검사용 명령 메타데이터의 메모리 비용은 명령 수에 비례함을 명시한다. |
| 안전한 출력 | 입력과 겹치지 않는 새 출력 경로만 허용한다. 같은 파일시스템의 임시 디렉터리에서 결과·검증 보고·출처 연결과 해시를 완성한 후 최종 경로에 게시한다. 게시 직전 입력 해시를 재확인하고 변경을 거부한다. 출력 경로의 동시 선점도 덮어쓰지 않도록 처리하며 오류 시 성공 결과를 게시하지 않는다. 원본을 수정하거나 실행·결합을 자동 재개하지 않는다. |

초기 정식 결합은 복원 `FINISHED`·꼬리 0바이트·manifest `COMMITTED`인 완전한 실행만 받는 것으로 제안한다.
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

구현 시에는 새 결합 모듈·CLI 연결·전용 시험을 추가하되 공용 모델과 핵심 Analyzer 변경은 우선 요구하지 않는다.
기존 동등성 시험을 유지하면서 v2 참조/해시 변조, 같은 ID의 경로 충돌, 중복·누락, 오류 명령 보존,
불완전 실행 거부, 순차 처리의 메모리 비용, 입력 변경·출력 충돌·게시 실패 시 원본 보존을 검증해야 한다.
이번 문서 반영에서는 결합 명령·제품 코드·실행 기록 형식을 변경하지 않았다.
