# 1차 목표 TODO — 3인 분담

세 작업은 같은 기준 소스(`android14-6.1` `common`)와 출력 스키마(`gki-surface/1`)를 공유한다. 담당자별 브랜치는 `feature/build-ast`, `feature/source-coverage`, `feature/registration-eval`로 둔다. 커널 원본의 기존 로컬 수정 13개를 정리·덮어쓰지 않는다. 출력 JSON, 빌드 산출물, SQLite 캐시는 Git에 올리지 않는다.

## 담당 1 — 재현 가능한 GKI 빌드와 Clang 검증

**소유 파일:** `src/gki_surface/build.py`, `src/gki_surface/semantic.py`, 새 시험 `tests/test_build_pipeline.py`, 빌드·AST 절차 문서. `model.py`의 공용 스키마 변경은 세 명이 먼저 합의한다.

- [ ] 기존 `bpf/resolve_btfids` 실패의 실제 원인을 로그와 재현 실험으로 확인한다. 필요하면 대소문자를 구분하는 WSL ext4 작업 복사본에서 재시도하되, 기준 소스의 변경 파일과 입력 해시를 유지한다.
- [ ] Kleaf `kernel_aarch64_compile_commands`를 성공시키고 최종 `.config`, `compile_commands.json`, 커널·모듈 산출물, 도구 버전·해시를 한 실행으로 묶는다.
- [ ] 제공된 Clang 17.0.2로 선택한 TU와 전체 컴파일 명령을 확인하고, 성공·실패·미처리 파일 수를 기록한다. 생성 헤더, response file, 빌드 작업 디렉터리의 재사용 가능성을 검증한다.
- [ ] syscall 최종 구현 확인의 weak alias·링크 경계를 명시하고, AST 또는 산출물 근거로 확인 가능한 부분만 확정한다.

**완료 기준:** `compile_commands.json`과 산출물의 출처가 같은 빌드로 증명되고, 최소 Binder·eventfd·socket 관련 TU의 AST 확인 결과와 전체 성공/실패 목록이 재생성된다. 빌드가 불가능하면 실패 원인과 대체 가능한 증거 범위를 재현 로그로 남긴다.

## 담당 2 — 전체 소스 후보·설정 모델의 누락 줄이기

**소유 파일:** `src/gki_surface/source.py`, `config.py`, `kbuild.py`, `syscalls.py`, `rules.py`, 새 시험 `tests/test_source_coverage.py`. 등록 그래프의 의미 판정은 담당 3과 경계를 맞춘다.

- [ ] 이미 생성된 전체 색인의 계열별 후보 수, 파싱 실패, 미지원 언어·매크로, `NO_MODELED_INTERFACE_PATTERN`을 집계해 **조사한 범위와 미지원 범위**를 공개한다.
- [ ] 파일 전체 Kbuild 제외와 같은 파일의 `#if` 콜백 제외·대체를 구분한다. `y/m/n`, built-in/module 문맥, `CONFIG_COMPAT`, `IS_ENABLED`·`IS_REACHABLE` fixture를 보강한다.
- [ ] fops/ioctl, socket/proto, procfs·debugfs, sysfs·configfs, sysctl, Netlink, syscall native/compat별 정상·제외·미해결 후보를 실제 `common`에서 표본 검토한다.
- [ ] 미지원 매크로·동적 대입·다른 아키텍처 제외 이유를 기계적으로 조회할 수 있게 하고, 규칙을 추가해 색인을 다시 만들 때 기존 후보가 사라지지 않도록 회귀 시험을 만든다.

**완료 기준:** 지정 계열마다 소스 후보와 제외/미확인 사례가 최소 하나씩 검토되어 근거 위치가 있고, 전체 색인 요약에 파싱·모델 미지원량이 표시된다. 누락을 곧바로 ‘설정상 제외’로 바꾸지 않는다.

## 담당 3 — 등록 경로 연결·독립 평가·최종 보고

**소유 파일:** `src/gki_surface/analysis.py`, `report.py`, `cli.py`, 새 시험 `tests/test_registration_eval.py`, 평가 표본·보고서 문서. 새 등록 규약이 필요하면 담당 2의 `rules.py`와 충돌하지 않도록 별도 모듈 또는 합의된 인터페이스로 제안한다.

- [ ] `miscdevice → fops → unlocked_ioctl`의 소스 후보, 빌드 상태, 등록 경로, 설정 조건, 근거 출력까지 한 사례를 끝까지 확인한다.
- [ ] 익명 FD·fops 교체, 블록 장치, 소켓 위임, proc/sysfs/configfs/sysctl/Netlink의 객체→콜백→등록 그래프를 확장한다. 동일 핸들러의 여러 인터페이스 연결을 합치지 않는다.
- [ ] `module_init`·initcall·probe·마운트·장치 매칭을 조건부로 표시하고, 설정상 빈 등록 스텁과 단순 오류 반환 처리 함수를 구분한다. 경로 미발견과 불가능 증명을 구분한다.
- [ ] 계열별 실제 소스에서 정상 연결·제외·조건부·미확인을 수작업 판정한 독립 표본을 만들고, 오연결·잘못된 제외를 수정한다. 정확도와 판단 가능 비율, 계열별 미확인율을 함께 보고한다.

**완료 기준:** 전체 색인과 검증된 빌드 입력을 대상으로 분석·보고서를 생성하고, 확정 판정마다 재검토 가능한 소스·설정·빌드 근거가 있다. 표본 평가에서 발견한 잘못된 확정/제외를 수정하고 남은 한계를 명시한다.

## 공동 통합 규칙

1. 담당 1·2는 독립적으로 진행하고, 담당 3은 작은 fixture로 그래프와 평가틀을 먼저 만든다. 빌드/색인 결과가 준비되면 통합한다.
2. `model.py` 및 JSON 스키마 변경, 공통 시험 수정은 짧은 설계 합의 후 한 사람이 반영한다. 각 담당자는 자기 소유의 새 시험 파일을 우선 추가한다.
3. 각 브랜치에는 재현 명령, 입력 커밋·dirty 상태, 변경 전후 시험 결과, 미확인 목록을 남긴다. 세 브랜치 통합 후 전체 시험과 표본 검토를 다시 수행한다.
4. 최종 보고서는 정적 ‘경로 존재’와 실기기 ‘실제 등록·접근’을 혼동하지 않고, 외부 벤더 모듈·주체별 권한·ioctl 명령 복원은 다음 단계로 남긴다.
