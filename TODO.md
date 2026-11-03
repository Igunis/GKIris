# 1차 목표 TODO — touch / sky

touch와 sky는 같은 기준 소스(`android14-6.1` `common`)와 출력 스키마(`gki-surface/1`)를 사용해 병렬로 작업한다. touch는 `feature/build-ast`, sky는 `feature/source-coverage` 브랜치를 사용한다. 두 작업자의 산출물은 나중에 통합할 수 있도록 입력 버전·근거·미확인 사항을 명시한다. 커널 원본의 기존 로컬 수정 13개를 정리·덮어쓰지 않는다. 출력 JSON, 빌드 산출물, SQLite 캐시는 Git에 올리지 않는다.

## touch — GKI 빌드·Clang AST 검증

**소유 파일:** `src/gki_surface/build.py`, `src/gki_surface/semantic.py`, 새 시험 `tests/test_build_pipeline.py`, 빌드·AST 절차 문서. `model.py`의 공용 스키마 변경은 sky와 먼저 합의한다.

- [ ] 기존 `bpf/resolve_btfids` 실패의 실제 원인을 로그와 재현 실험으로 확인한다. 필요하면 대소문자를 구분하는 WSL ext4 작업 복사본에서 재시도하되, 기준 소스의 변경 파일과 입력 해시를 유지한다.
- [x] Kleaf `kernel_aarch64_compile_commands`를 성공시키고 최종 `.config`, `compile_commands.json`, 커널·모듈 산출물, 도구 버전·해시를 한 실행으로 묶는다. run-003의 실제 종료 0 기록과 보존된 설정·DB·산출물·헤더·도구를 2026-10-30에 다시 대조했다. 이번에 빌드를 재실행한 것은 아니다([증거](docs/repro/full-gki-ast-20261030.md)).
- [x] 제공된 Clang 17.0.2로 고정 run-003의 수집 명령 2,867개 전체 AST를 확인했다. OK 2,867·실패 0·미처리 0, 정식 `ast-merge` VALID와 결합 전후 명령·근거 대조 완료([완료 근거](docs/agent-state/recovery.md#완료한-단위와-시험)). 원본 DB 2,873개 중 제외 6개는 유지한다. 생성 헤더·빌드 작업 디렉터리는 이 고정 입력 범위에서 확인했으며 response file 지원 확대를 뜻하지 않는다. 결과는 당시 producer 기준이며 이번 종료 처리 수정으로 과거 실행·해시를 소급 검증하지 않았다. 전체 최종 Analyzer는 미완료다.
- [x] syscall 최종 구현 확인의 weak alias·링크 경계를 명시하고, AST 또는 산출물 근거로 확인 가능한 부분만 확정한다. 2026-11-03 고정 run-003의 native·compat 실제 테이블 각 451슬롯(0–450)을 보존 전처리·결합 AST·최종 ELF·RELR·System.map과 읽기 전용 대조했다. 기본 NI 연결은 native 180(직접 146+weak 34)·compat 89(직접 52+weak 37), 그 외 구현 연결은 271·362, 연결 또는 대상 성격 미확정은 0이다. arm64의 조건부 기본값은 generic weak alias 대신 weak 함수 본문이며 소스·기계어로 NI를 확인했다. 실제 슬롯의 설정상 구현 비활성은 NI에 포함하고 빈·예약 번호와 구분했다. 원본 DB 제외 6개는 유지하며, 전체 실행 경로·ARM private 호출·다른 설정/아키텍처·전체 최종 Analyzer와 범용 자동 링크 판정은 완료 범위 밖이다. 기존 AST producer의 재실행·소급 검증은 하지 않았다.

4번의 입력 식별자·조회 방법·판정별 집계·대표 연결·한계는 [2026-11-03 점검 근거와 재조회 절차](docs/repro/README.md#2026-11-03-syscall-최종-링크-확인)에 남겼다.

**완료 기준:** `compile_commands.json`과 산출물의 출처가 같은 빌드로 증명되고, 최소 Binder·eventfd·socket 관련 TU의 AST 확인 결과와 전체 성공/실패 목록이 재생성된다. 빌드가 불가능하면 실패 원인과 대체 가능한 증거 범위를 재현 로그로 남긴다.

## sky — 전체 소스 후보·설정 모델의 누락 줄이기

**소유 파일:** `src/gki_surface/source.py`, `config.py`, `kbuild.py`, `syscalls.py`, `rules.py`, 새 시험 `tests/test_source_coverage.py`. 등록 그래프의 최종 의미 판정은 이 작업의 범위가 아니다.

- [ ] 이미 생성된 전체 색인의 계열별 후보 수, 파싱 실패, 미지원 언어·매크로, `NO_MODELED_INTERFACE_PATTERN`을 집계해 **조사한 범위와 미지원 범위**를 공개한다.
- [ ] 파일 전체 Kbuild 제외와 같은 파일의 `#if` 콜백 제외·대체를 구분한다. `y/m/n`, built-in/module 문맥, `CONFIG_COMPAT`, `IS_ENABLED`·`IS_REACHABLE` fixture를 보강한다.
- [ ] fops/ioctl, socket/proto, procfs·debugfs, sysfs·configfs, sysctl, Netlink, syscall native/compat별 추출 규칙의 정상·제외·미해결 사례를 실제 `common`에서 회귀 시험으로 확인한다.
- [ ] 미지원 매크로·동적 대입·다른 아키텍처 제외 이유를 기계적으로 조회할 수 있게 하고, 규칙을 추가해 색인을 다시 만들 때 기존 후보가 사라지지 않도록 회귀 시험을 만든다.

**완료 기준:** 지정 계열마다 소스 후보와 제외/미확인 사례가 최소 하나씩 검토되어 근거 위치가 있고, 전체 색인 요약에 파싱·모델 미지원량이 표시된다. 누락을 곧바로 ‘설정상 제외’로 바꾸지 않는다.

## touch·sky 공통 인계 기준

1. 각자 소유 파일과 새 시험 파일에서 작업한다. `model.py`·JSON 스키마·공통 시험을 바꿔야 하면 먼저 서로 변경 계약을 합의한다.
2. 두 결과는 같은 소스 커밋, 로컬 수정 상태, 대상 아키텍처와 설정을 명시한다. 정적 근거와 실제 실행 결과를 혼동하지 않는다.
3. 각 브랜치에 재현 명령, 도구 버전, 변경 전후 시험 결과, 실패·미지원 목록을 남긴다. 생성된 대용량 산출물은 Git에 넣지 않고 위치와 해시를 기록한다.
4. 한쪽의 결과가 준비되지 않아도 다른 쪽은 독립적으로 완료할 수 있다. 결과를 넘길 때 출력 스키마와 상태값의 의미, 남은 불확실성을 함께 설명한다.
