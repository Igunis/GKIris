# 다음 세션 인계 — 2026-11-05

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
