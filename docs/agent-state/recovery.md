# 개발 복구 상태 — 2026-10-31

이 문서는 당시 `t0uch3` 작업 트리의 복구 기록이다. 이후 커밋과 `main` 통합 상태는 [2026-11-05 업데이트](../branch-update-20261105.md)를 따른다.

- 폴더 `/home/drg0085/kernel-source-analyzer`, 브랜치 `t0uch3`, HEAD `3a89d41b469a54be1f2a5c624e398ab91ae318b0`.
- `AGENTS.md`는 저장소/상위에서 발견되지 않음. README·TODO·2026-10-30 인계를 확인해 전체 AST 재개를 수행함. 원격 최신 main을 조회하지 않음.
- commit/push/PR/Git merge/pull/rebase/브랜치 변경·다운로드·설치·새 커널 빌드·설정 변경 없음. `output/`은 Git 제외.

## 변경 파일과 보존

- 시작부터 있던 변경: `README.md`, `TODO.md`, `docs/repro/{README.md,ast-run-record.md}`, `src/gki_surface/{ast_merge.py,build.py,cli.py,semantic.py}`. 새 `docs/repro/{HANDOFF-20261030.md,full-gki-ast-20261030.md}`, `tests/{test_ast_compression.py,test_ast_merge_trace_scaling.py}`도 사용자 작업으로 보존.
- 이번 추가: `tests/test_ast_locations.py`, 이 `docs/agent-state/recovery.md`.
- 이번 기존 파일 수정: `build.py`·`semantic.py`의 상대 AST 위치를 실제 컴파일 cwd 기준으로 해석하는 최소 수정뿐. 사용자의 기존 압축/성능 변경 위에 적용. 세션 시작 코드와 일치하는 전 코드 및 작은 diff는 아래 증거 루트의 `../code-before-location-fix/`, `../incremental-location-fix.patch`.
- 보호 대상 280,937개를 전체 내용 해시/링크 대상으로 대조. 변경된 기존 파일은 위 두 개뿐, 새 증거 루트 밖 추가는 위 두 파일뿐. 기존 커널·출력·캐시·로그·분석 결과 보존. `../../preservation.json`·`../../git-{before,after}.json` 참조. HEAD/브랜치/빈 스테이징 유지. 18개 고정 저장소의 HEAD와 clean 상태도 유지.

## 완료한 단위와 시험

1. run-003 고정 입력 대조: DB2,873 / 원본 build2,867 / 소스 밖 생성C 제외6. common `6612ef9d0b09420469e261578372ab3cc9aa9cf1`, Clang17.0.2. 새 빌드가 아닌 과거 성공 빌드 입력 재사용.
2. 상대 생성 헤더 경로 결함을 실제 SELinux AST에서 발견. 최초760명령=OK742/AST_ERROR18·중단4개 run은 그대로 보존. 생성 헤더를 소스에 복사하지 않고 cwd 해석을 고침. 동명 소스의 잘못된 해시 차용도 방지.
3. 회귀2개 수정 전FAIL, 수정 후 관련34개PASS. 수정 전 전체206개PASS와 구분하여 수정 후 전체 **208개PASS / 실패0·오류0·건너뜀0**, 34.961초. 별도 실행 보조 시험7개는 합산 안 함.
4. 원래 오류·중단 run은 재사용하지 않음. 호환성 확인된1,048명령 재사용 + 새1,819명령 = **2,867개 모두OK**. 대표 gate3개는 집계 제외. 새 실제 avc Clang0/OK.
5. 원본 전체 build와356개 완료 run으로 정식 ast-merge **종료0 / VALID / all_build_commands_ok=true**. 제외6개를 유지하므로 `original_database_complete=false`.
6. 결합 전후 entries 순서/metadata 및 명령별 ordered 근거 SHA256 동일, 누락·중복·고아0. facts4,515, functions14,286,600개(고유 함수 개수 아님). 전체 결과의 대표3개 소스 projection을 기존 Analyzer로 소비해 주요 fops 연결 확인. 전체 최종 Analyzer/새 전체 색인은 미실행.

시험 실제 명령/환경: `output/full-ast-20261031-nvgj0djo/location-fix/commands/full-current-test-suite/command.json` (고정 `GKI_COMMON_ROOT=/home/drg0085/environ/gki-kleaf-baseline/common`, `GKI_TEST_CLANG=/home/drg0085/environ/gki-kleaf-baseline/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang`, 기존 `.venv/bin/python -B output/full-ast-20261031-nvgj0djo/location-fix/test_suite.py`). AST·merge·후속 검사는 각 batch, `merge.command.json`, `commands/verify-merged/`에 argv/cwd/시각/종료/전체 로그를 기록. 제품 코드 변경이 더 없으므로 208개 시험은 반복하지 않음.

## 증거와 설명 자료

- 최종 실행 루트: `output/full-ast-20261031-nvgj0djo/location-fix/resume`.
- `final-summary.json`, `FINAL_REPORT.md`: 실제 최종 결과·touch TODO 상태·한계·병합 설명문.
- `EXPLANATION.md`: 기존/이번 작업 구분, 전체 흐름, 함수별 입력/출력·실패/보장·현재 줄 번호·쉬운 설명, 질문10개.
- `merge-verification.json`, `merged/merge-report.json`, `merged/manifest.json`: 정식 검증 및 보존 대조. 과거 stderr 등은 원본 run 경로를 계속 참조하므로 원본/새 실행 디렉터리를 옮기거나 삭제하지 말 것.
- 이전 긴 복구 노트와 중간 체크포인트 원문은 `recovery-before-final.json`에 보존.

## 남은 문제와 범위

- touch1: 옛 resolve_btfids 실패 원인 미확정. 과거 로그·로컬 수정13개 미확보 한계 유지; 복원 시도 안 함.
- touch2: 기존 성공 빌드의 현재 보존 입력·산출물 검증 완료. 이번 새 커널 빌드 없음.
- touch3: 고정 수집2,867명령의 전체 AST·정식 결합·근거 보존 확인 완료. 제외6개와 타 설정/아키텍처는 완료 주장 범위 밖. 기존 TODO 체크박스는 사용자 변경 보존을 위해 수정하지 않음.
- touch4: weak alias/최종 링크 경계 미검증. 장치 실행·다른PC 재현·전체 최종 Analyzer와 sky 작업은 미완료이며 새로 시작하지 않음.
- 현재 결과는 HEAD만이 아니라 현재 미커밋 작업 트리 기준이다. 1차 병합 전 전체 diff에 대한 독립 검토가 남음. 이번 작업에서 Git 병합하지 않음.

## 다음에 실행할 구체적인 한 단계

`sed -n '1,180p' output/full-ast-20261031-nvgj0djo/location-fix/incremental-location-fix.patch`로 **이번 경로 수정의 작은 diff부터 검토**한다. 다음으로 진행할 구현 범위는 남은 touch4/전체 소비 검증과 구분해 결정한다. 이미 끝난 dispatch/AST/merge를 재시작하지 말 것. 별도 요청 전 commit/push/Git merge 또는 전체 최종 Analyzer를 실행하지 않는다.
