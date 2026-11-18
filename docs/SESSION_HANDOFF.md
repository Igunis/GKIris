# 다음 세션 인계 — 2026-11-06

> 이 문서는 2026-11-06까지의 인계 기록이다. 현재 다운로드한 GKI의 전체 AST 2,868/2,868개 실행·정식 결합·전체 분석은 2026-11-17에 완료됐다. 최신 결과와 남은 실제 기기 검증은 [로컬 GKI 검증](local-verification-20261117.md) 및 [구현 완료 추적](IMPLEMENTATION_STATUS.md)을 따른다.

**2026-11-15 갱신된 인계:** [최신 세션 컨텍스트와 배포 준비 상태](SESSION_CONTEXT_20261113.md)를 먼저 읽는다. [2026-11-12 인계](SESSION_CONTEXT_20261112.md)에는 이전 작업의 상세 근거가 있다. 아래 내용은 11월 6일까지의 기록이다.

## 현재 로컬 기준 — 사용자 지정 커널

2026-11-06부터 로컬 분석에는 사용자가 지정한 `/home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel/common`을 사용한다. HEAD는 `00ed7c2479b4cbaa697060c41f683f2e3666edea`다. 아래의 touch run-003 기준 `6612ef9…`와 구분한다.

- 원격을 다시 조회했으며 `main=6c68d3a`, `sky=033fdd2`, `t0uch3=583d3e6`으로 신규 변경은 없었다.
- 초기 통합본은 332개 시험을 통과했다. 후속 수집 기능을 포함한 최신 검증은 **391개 통과**(`tests` 361, `baselines` 9, `evaluation` 21), 실패·오류·건너뜀 0개다. 아래 정적 분석 완료 당시 검증은 374개였다.
- 사용자가 컴파일 DB를 생성한 뒤 새 `.config`, `vmlinux`, `System.map`과 함께 등록했다. 원본 DB 2,874개 중 소스 내부 2,868개를 수집하고 소스 밖 생성 C 6개는 제외 사유를 남겼다. 생성 헤더와 컴파일 작업 경로도 확인했다.
- Binder·eventfd·socket 관련 C 파일 4개의 AST가 모두 `OK`다. 후보 88개 중 `CLANG_CONFIRMED` 80개, `CLANG_NULL` 1개, `SOURCE_CANDIDATE` 7개다. 실제 기기 접근 시험은 수행하지 않았다.
- 현재 출력은 `output/ast-20261106-qNxhfW/`이며 `build.json`, `ast/manifest.json`, `analysis.json`, `report.md`, `focus.json`, `verification.json`을 보관했다. AST 실행은 41.52초, `/usr/bin/time -v`의 최대 RSS는 120,224 KiB였다. 전체 실행의 비용으로 일반화하지 않는다.
- 후속 전체 색인은 61,721파일·411,904객체이며 전체 소스+대표 AST 분석은 후보 24,105개를 생성했다. 최신 출력은 `output/implementation-20261106-LQn0x3/{analysis-final.json,inventory-final.json,report-final.md,focus-final.json,verification-final.json}`이다. 37.56초·최대 RSS 8,069,888 KiB로 완료됐고 전체 소스·설정·DB·제공 산출물 해시를 다시 대조했다.
- 지정 배열 원소·지역 별칭을 통한 `f_op` 연결, 디스크 기반 AST 함수 조회, Kbuild 중복 계산 재사용, 등록 탐색 자원 상한과 미확인 사유, `inventory` CLI를 추가했다. 콜백 미해석 테이블도 등록 근거를 유지한다. 기존 경로 깊이/개수 제한은 여전히 남는다.
- wheel은 `output/implementation-20261106-LQn0x3/dist-final/gki_surface-0.1.0-py3-none-any.whl`이다. 별도 경로에 설치해 실제 산출물 목록과 보고서 명령을 실행했고, 패키지의 Python 소스와 현재 작업 트리 해시가 일치한다.
- 다음 단계는 전체 AST 실행·재개·정식 결합과 런타임 도구 구현이다. 현재 AST는 대표 4개뿐이며 전체 2,868개 완료나 정식 전체 결합 `VALID`를 뜻하지 않는다. touch의 기존 AST 확보를 이 로컬 실행의 필수 조건으로 삼지 않는다.
- 평가 스냅샷 31개 파일 중 30개가 일치하고 `drivers/android/binder.c`가 다르다. 기존 정답 자료를 자동 변경하지 않는다.

입력 해시, 결과 위치, 제한 사항과 재실행 방법은 [2026-11-06 로컬 검증 기록](session-progress-20261106.md)에 있다. 미구현 요구사항은 [구현 완료 추적](IMPLEMENTATION_STATUS.md)을 따른다. 사용자가 컴파일 DB 타깃을 빌드하면서 `vmlinux`와 Bazel 출력 경로가 갱신됐고 이를 새 기록으로 수집했다. 후속 작업은 분석기 제품 코드를 수정했으며 커널 소스·빌드 출력은 변경하지 않았다. commit·push는 수행하지 않았다.

실기기는 아직 선정하지 않았다. 사용자는 Android Studio의 Pixel 7 계열 AVD를 향후 후보로 제시했다. AVD 하드웨어 프로필과 시스템 이미지의 ABI·커널을 따로 수집해야 하며, Pixel 7 프로필을 실제 Pixel 7 벤더 커널로 해석하지 않는다. AVD 생성·시작이나 ADB 접속은 수행하지 않았다. 실제 System·Radio 문맥 검증은 별도 미완료다.

후속으로 [`collect` CLI](runtime-collector.md)를 추가했다. 후보에 독립적인 `/dev` 열거, 객체·모듈·기기 식별·수집기 자격 표본, 원시 stdout/stderr와 명령 저널을 보존한다. 모의/로컬 수집 시험 17개를 포함해 전체 391개가 통과했다. `output/runtime-20261106/missing-adb/`는 없는 실행 파일의 실패를 검증한 자료이며 실제 기기 스냅샷이 아니다. 최신 wheel은 `output/runtime-20261106/dist/gki_surface-0.1.0-py3-none-any.whl`이며 별도 설치·부분 실패 처리·소스 일치를 검증했다. 위 정적 분석 당시 wheel과 구분한다.

## 이전 인계 — 2026-11-05

이 문서를 먼저 읽고 저장소 상태를 확인한다. 현재 작업의 상세 근거는 [브랜치 업데이트](branch-update-20261105.md), 사용법은 [분석기 안내](phase1-analyzer.md), touch 실행 기록은 [재현 문서](repro/README.md)에 있다. 날짜가 붙은 과거 중단 문서는 당시 상태의 기록이다.

## 저장소와 브랜치

- 이 인계 문서를 작성하기 직전의 기준은 `main` 커밋 `2e99844c24e9efeaf2833fa423f5ddab94b47d2c`이며 `origin/main`에도 푸시돼 있었다. 인계 문서를 포함한 최신 커밋은 아래 `git log`로 확인한다.
- 마지막 원격 확인에서 `sky`는 `033fdd2`, `t0uch3`는 `583d3e6`이었다. `t0uch3`의 신규 커밋 `214126e`와 `583d3e6`은 병합 커밋 `b6cdf22`로 `main`에 반영했다. 다음 세션에서는 원격을 다시 조회한다.
- 로컬 `feature/independent-evaluation`의 `6514cdc`는 보존돼 있으나 원격 `main`에 병합되지 않은 별도 커밋이다. 그 브랜치는 오래된 공통 출발점에서 갈라졌으므로 전체 병합 전에 고유 파일과 현재 `main` 구현을 직접 비교한다.
- 저장소는 커널 원본, 대용량 AST, 빌드 산출물을 Git에 담지 않는다. 다른 환경의 경로는 이 문서의 절대경로를 복사하지 말고 실제 위치를 확인한다.

```sh
git status --short
git branch -vv
git log -5 --oneline --decorate
git fetch origin
```

이 환경에서는 GitHub SSH 22번 포트가 시간 초과됐다. 같은 증상이면 이번에 성공한 443번 포트를 일회성으로 사용할 수 있다.

```sh
git -c core.sshCommand='ssh -p 443 -o HostName=ssh.github.com -o BatchMode=yes' fetch origin
```

## 확인된 구현과 검증

- `sky`의 소스 후보·설정/Kbuild·ABI 모델과 독립 검수 근거, `t0uch3`의 빌드/AST 실행 기록·복원·정식 결합, 독립 평가 도구가 `main`에 들어 있다.
- `5702bb3`에서는 분석기가 AST 소스 루트·설정·컴파일 명령·TU와 파일 해시를 대조하고, 평가 투영기가 분석 항목의 소스 해시를 검토 스냅샷과 대조하도록 했다. 해시가 맞지 않는 항목은 `UNKNOWN`으로 보류한다.
- `214126e`에서는 선택적 `ast --compress-ast`, Clang 작업 디렉터리 기준 상대 AST 위치 해석, 압축 작업자·자식 프로세스 정리와 회귀 시험을 추가했다.
- 2026-11-05 통합본에서 Python 3.12.3, 현재 작업 공간의 GKI `common`, Android Clang 17.0.2를 지정해 `tests` 302개, `baselines` 9개, `evaluation` 21개, 총 **332개 통과**를 확인했다. 실패·오류·건너뜀은 0개였다. `ast --help`의 `--compress-ast`도 확인했다.

다른 환경에서 시험을 재실행할 때는 사용할 Python에 `pyproject.toml`의 고정 의존성을 설치하고 두 경로를 실제 위치로 지정한다.

```sh
export GKI_COMMON_ROOT=/actual/path/to/common
export GKI_TEST_CLANG=/actual/path/to/clang
PYTHONPATH=src python -m unittest discover -s tests
PYTHONPATH=src python -m unittest discover -s baselines
PYTHONPATH=src python -m unittest discover -s evaluation
```

## touch 결과와 증거 경계

- touch의 문서는 고정 run-003 원본 DB **2,873개 = 수집 2,867개 + 소스 밖 생성 C 6개 제외**, 수집 명령 AST **2,867개 OK**, 정식 `ast-merge` `VALID`를 보고한다. 후속 문서는 그 빌드의 native·compat syscall 각 451슬롯을 전처리·AST·ELF·RELR·System.map으로 대조했다고 기록한다. [원본 식별자·해시·재조회 절차](repro/README.md#2026-11-03-syscall-최종-링크-확인)와 [전체 AST 완료 기록](agent-state/recovery.md#완료한-단위와-시험)을 따른다.
- touch의 원본 `build.json`, 최종 `.config`, 컴파일 DB, 결합 `manifest.json`, `merge-report.json`, `vmlinux`와 실행 로그는 **이번 작업 공간에 없었다**. 위 수치는 touch 환경의 기록을 인계한 것이며 이번 세션에서 원시 산출물을 독립 재대조한 값은 아니다.
- touch 환경에서 기록한 주요 위치는 `environ/gki-evidence/run-003/build-import-001/build.json`과 분석기 저장소의 `output/full-ast-20261031-nvgj0djo/location-fix/resume/merged/{manifest.json,merge-report.json}`이다. 파일의 정확한 경로와 SHA-256은 위 재현 문서 및 원본 `final-summary.json`으로 확인한다. 두 경로의 상위 디렉터리는 환경마다 다르다.
- 커널 기준 HEAD는 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이다. HEAD만 같아도 파일 내용·생성 헤더·설정·컴파일 cwd가 같다는 뜻은 아니다. sky 색인, touch의 build/AST, 평가 스냅샷을 결합할 때 실제 파일 해시와 경로를 확인한다. 원본 JSON의 `source_root`를 단순 수정해 일치시켜서는 안 된다.
- `Analyzer`는 index/build/AST의 소스 루트와 AST/build의 설정 해시가 일치해야 입력을 받는다. touch 기록의 결합 결과에는 함수 레코드 14,286,600개가 있어 전체 분석의 메모리·시간과 증거 위치를 먼저 확인한다. 이 수는 고유 함수 개수가 아니다.

## 다음 작업 순서

1. 새 환경의 원격 브랜치와 작업 트리를 확인하고 새 커밋이 있으면 변경 범위부터 비교한다. 현재 `main`을 덮어쓰지 않는다.
2. touch가 보관한 run-003 원본 입력·결합 결과의 경로와 해시를 [기록](repro/README.md#2026-11-03-syscall-최종-링크-확인)에 따라 확인한다. 필요한 파일이 없다면 해당 결과의 재검증과 전체 Analyzer 실행 가능 여부를 분리해 기록한다.
3. 같은 소스 내용과 설정을 사용하는 index/build/AST를 준비하고 출처를 대조한다. 먼저 대표 Binder·eventfd·socket의 제한된 분석으로 연결 상태를 확인한 뒤 전체 분석의 자원 비용을 측정한다. 생성 결과는 새 출력 디렉터리에 저장한다.
4. [평가 스냅샷](../evaluation/source_snapshot.json)의 파일 해시와 분석 입력을 맞춘다. 현재 pilot 3건과 개발용 10건은 최종 성능 표본이 아니다. 보류 표본을 독립적으로 고정한 뒤 분석 결과와 기준선을 비교한다.
5. 결과에는 확인된 소스 후보, 빌드/AST 근거, 정적 등록 경로, syscall 정적 링크, 실기기 접근 여부를 각각 다른 축으로 기록한다. 고정 빌드의 syscall 링크 판정을 범용 자동 판정이나 실행 성공으로 확장하지 않는다.

이번 인계 문서 작성은 제품 코드나 원본 증거를 변경하지 않는다. 다음 세션에서 수정이 필요하면 해당 입력과 결과를 새 커밋·출력 경로로 남긴다.
