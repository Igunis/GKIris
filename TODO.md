# 1차 목표 TODO — touch / sky

2026-11-06부터 사용자가 요청한 전체 미구현/TODO 해결은 [구현 완료 추적](docs/IMPLEMENTATION_STATUS.md)에서 요구사항별로 관리한다. 아래 체크는 과거 팀 작업의 증거 범위를 보존한다. 새 로컬 실행과 과거 run-003을 합쳐 완료로 간주하지 않는다.

touch와 sky는 같은 기준 소스(`android14-6.1` `common`)와 출력 스키마(`gki-surface/1`)를 사용해 병렬로 작업했다. 실제 개발 브랜치는 `t0uch3`와 `sky`다. 두 작업자의 코드는 이 저장소의 `main`에 통합되었으나, 생성 산출물은 각각의 입력·실행 환경에 묶여 있다. 커널 원본의 기존 로컬 수정 13개를 정리·덮어쓰지 않는다. 출력 JSON, 빌드 산출물, SQLite 캐시는 Git에 올리지 않는다. 현재 통합 범위와 남은 검증은 [2026-11-05 업데이트](docs/branch-update-20261105.md)를 따른다.

## touch — GKI 빌드·Clang AST 검증

**소유 파일:** `src/gki_surface/build.py`, `src/gki_surface/semantic.py`, 새 시험 `tests/test_build_pipeline.py`, 빌드·AST 절차 문서. `model.py`의 공용 스키마 변경은 sky와 먼저 합의한다.

- [ ] 기존 `bpf/resolve_btfids` 실패의 실제 원인을 로그와 재현 실험으로 확인한다. 필요하면 대소문자를 구분하는 WSL ext4 작업 복사본에서 재시도하되, 기준 소스의 변경 파일과 입력 해시를 유지한다.
- [x] 별도 clean 입력에서 Kleaf `kernel_aarch64_compile_commands`를 성공시키고 최종 `.config`, `compile_commands.json`, 커널·모듈 산출물, 도구 버전·해시를 한 실행으로 묶었다. run-003의 보존 입력을 다시 대조했다([증거](docs/repro/full-gki-ast-20261030.md)). 초기 팀 로컬 수정 13개가 있는 입력의 빌드 완료를 뜻하지 않는다.
- [x] Clang 17.0.2로 고정 run-003의 수집 명령 2,867개 AST를 확인했다. OK 2,867·실패 0·미처리 0, 정식 `ast-merge` VALID와 결합 전후 명령·근거 대조 완료([완료 근거](docs/agent-state/recovery.md#완료한-단위와-시험)). 원본 DB 2,873개 중 소스 밖 생성 C 6개는 제외 목록으로 유지한다. 결과는 당시 producer 기준이다.
- [x] 고정 run-003의 native·compat syscall 실제 슬롯 각 451개의 정적 연결을 전처리·AST·ELF·RELR·System.map과 대조했다. 기본 NI 연결은 180·89, 그 외 구현 연결은 271·362, 연결 미확정은 0이다. weak 기본 함수 본문과 직접 NI 연결을 구분했다([조회 근거](docs/repro/README.md#2026-11-03-syscall-최종-링크-확인)). 전체 실행 경로·다른 설정·범용 자동 링크 판정은 이 확인에 포함되지 않는다.

**완료 기준:** `compile_commands.json`과 산출물의 출처가 같은 빌드로 증명되고, 최소 Binder·eventfd·socket 관련 TU의 AST 확인 결과와 전체 성공/실패 목록이 재생성된다. 고정 run-003에서 입력 출처와 전체 수집 명령의 AST 상태 목록을 확인했다. 전체 최종 Analyzer 및 독립 평가 입력의 일치 검증은 후속 통합 작업이다.

## sky — 전체 소스 후보·설정 모델의 누락 줄이기

2026-10-29: 아래 네 항목은 [30기준·11계열 근거 대조](docs/sky-phase1-acceptance.md)에 따라
기술 완료 기준의 [독립 검수](docs/evidence/phase1-final-20261029/REVIEW.txt)를 통과했다.
[최종 제출 요약](docs/sky-submission.md)을 준비했다. touch/공통 통합/실제 전달 완료를 뜻하지 않는다.
sky 입력은 README clean 원본이며 팀 로컬 수정13개는 미반영이다.

**소유 파일:** `src/gki_surface/source.py`, `config.py`, `kbuild.py`, `syscalls.py`, `rules.py`, 새 시험 `tests/test_source_coverage.py`. 등록 그래프의 최종 의미 판정은 이 작업의 범위가 아니다.

- [x] 이미 생성된 전체 색인의 계열별 후보 수, 파싱 실패, 미지원 언어·매크로, `NO_MODELED_INTERFACE_PATTERN`을 집계해 **조사한 범위와 미지원 범위**를 공개한다.
- [x] 파일 전체 Kbuild 제외와 같은 파일의 `#if` 콜백 제외·대체를 구분한다. `y/m/n`, built-in/module 문맥, `CONFIG_COMPAT`, `IS_ENABLED`·`IS_REACHABLE` fixture를 보강한다.
- [x] fops/ioctl, socket/proto, procfs·debugfs, sysfs·configfs, sysctl, Netlink, syscall native/compat별 추출 규칙의 정상·제외·미해결 사례를 실제 `common`에서 회귀 시험으로 확인한다.
- [x] 미지원 매크로·동적 대입·다른 아키텍처 제외 이유를 기계적으로 조회할 수 있게 하고, 규칙을 추가해 색인을 다시 만들 때 기존 후보가 사라지지 않도록 회귀 시험을 만든다.

**완료 기준:** 지정 계열마다 소스 후보와 제외/미확인 사례가 최소 하나씩 검토되어 근거 위치가 있고, 전체 색인 요약에 파싱·모델 미지원량이 표시된다. 누락을 곧바로 ‘설정상 제외’로 바꾸지 않는다.

## touch·sky 공통 인계 기준

1. 각자 소유 파일과 새 시험 파일에서 작업한다. `model.py`·JSON 스키마·공통 시험을 바꿔야 하면 먼저 서로 변경 계약을 합의한다.
2. 두 결과는 같은 소스 커밋, 로컬 수정 상태, 대상 아키텍처와 설정을 명시한다. 정적 근거와 실제 실행 결과를 혼동하지 않는다.
3. 각 브랜치에 재현 명령, 도구 버전, 변경 전후 시험 결과, 실패·미지원 목록을 남긴다. 생성된 대용량 산출물은 Git에 넣지 않고 위치와 해시를 기록한다.
4. 한쪽의 결과가 준비되지 않아도 다른 쪽은 독립적으로 완료할 수 있다. 결과를 넘길 때 출력 스키마와 상태값의 의미, 남은 불확실성을 함께 설명한다.
