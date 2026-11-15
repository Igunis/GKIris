# GKI 사용자 공간 인터페이스 분석기

안드로이드 `android14-6.1` GKI `common`의 ARM64 및 AArch32 compat 경로를 대상으로, 사용자 공간 인터페이스 후보와 설정·핸들러·등록 경로의 근거를 분리해 기록하는 정적 분석기다. 현 단계의 결과는 **실기기 접근 가능성이나 취약점 영향 판정이 아니다.**

**현재 로컬 작업은 [구현 완료 추적](docs/IMPLEMENTATION_STATUS.md)과 [다음 세션 인계](docs/SESSION_HANDOFF.md)를 먼저 보세요.**
이전 브랜치 통합 기록은 [2026-11-05 업데이트](docs/branch-update-20261105.md)에 있다.
다른 세션에서 이어갈 때는 [다음 세션 인계](docs/SESSION_HANDOFF.md)를 읽는다.
sky의 세부 결과는 [1차 제출 요약](docs/sky-submission.md)을 참고한다.
자세한 근거는 [기술 인계](docs/sky-final-handoff.md)와 [작은 CLI 데모](docs/sky-demo.md)에 있다.
S0~S5 재검토에서 확인한 주석·문자열 오탐, 정수 계산, 식별자 토큰 오류를 보완했다.
2026-10-29 물리 행 수정은 [독립 검수](docs/evidence/physical-line-fix-review-20261029.txt)에서
`PASS_FOR_PHYSICAL_LINE_FIX_SCOPE`로 승인됐다. 검수된 전체 시험은 145 PASS / FAIL·ERROR·SKIP 0이며,
고정 입력의 전체 색인·직접 호출 audit·ABI 비교도 해당 범위에서 통과했다.
[sky 개인 1차 기준 대조](docs/sky-phase1-acceptance.md)는 기존 30기준 중 충족27·증거 부족0·후속2·담당 밖1이다.
**sky 개인 기술 완료 기준은 [독립 검수](docs/evidence/phase1-final-20261029/REVIEW.txt)를 통과했다.** 해당 문서의 커밋·push 보류 표기는 당시 기록이며, 현재 코드는 `sky` 브랜치에서 통합됐다. 제출 정리 때 전체 시험/색인을 다시 실행하지 않았다.
touch의 별도 clean 빌드에서 수집한 명령 2,867개의 AST와 정식 결합이 완료됐다. 이 결과를 사용한 전체 최종 Analyzer와 sky·평가 입력의 일치 검증은 별도다.
현재 분석 경로는 AST 명령·소스 근거와 평가 스냅샷의 파일 해시 연결을 검사한다. 세부 조건은 [사용법](docs/phase1-analyzer.md)과 [평가 규약](evaluation/README.md)에 있다.
현재 수치·경로·한계는 최신 인계 문서를 따른다.

## 현재 상태

| 항목 | 상태 |
|---|---|
| Python CLI와 계열별 추출·분석 모델 | 구현됨. 지원 패턴 밖의 경로는 미확인으로 남김 |
| 제공 산출물·모듈 목록 | `inventory` 명령 구현. 패키지/릴리스별 근거를 보존하고 배치·로드 여부는 별도로 남김 |
| AVD·기기 메타데이터 수집 | [`collect`](docs/runtime-collector.md) 구현·모의/로컬 검증. 실제 AVD 및 System·Radio 검증은 미완료 |
| 선택적 정상 probe 실행 | [`probe-build`·`probe-run`](docs/runtime-probes.md) 초안 구현. C 실행기와 모의 ADB 검증; 실제 기기·빌드 대응 검증은 미완료 |
| 직접 open 예측과 주체별 보고서 | [`probe-predict`·`probe-report`](docs/runtime-probes.md) 초안 구현. 미수집 정책 조건은 `UNKNOWN`, JSON·CSV·정적 HTML 출력 |
| sky `common` 소스 후보 색인 | README 커밋 원본의 전체 색인·독립 검수 완료. 생성 JSON은 Git 제외 |
| touch의 최종 `.config`와 기준 빌드 | 별도 clean run-003의 설정·DB·커널·모듈 산출물 해시 기록. 원본 DB 2,873개 중 수집 2,867개·소스 밖 생성 C 6개 제외 |
| 전체 Clang AST 수집·정식 결합 | run-003 수집 2,867개 모두 OK, `ast-merge` VALID. 결합 전후 근거 대조 완료([완료 근거](docs/agent-state/recovery.md#완료한-단위와-시험)) |
| syscall 최종 링크 경계 | 고정 run-003의 native·compat 각 451슬롯을 전처리·AST·ELF·RELR와 대조. 기본 미구현 연결 180·89, 그 외 구현 연결 271·362, 연결 미확정 0([조회 근거](docs/repro/README.md#2026-11-03-syscall-최종-링크-확인)) |
| 독립 평가 | 수작업 개발 사례 10개와 B0/B1 기준선. 최종 보류 표본·정확도 평가는 미완료 |
| 전체 최종 Analyzer | touch의 결합 AST와 sky 색인·평가 입력을 같은 스냅샷으로 대조한 전체 분석은 미완료 |

기준 커널 HEAD는 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이다. sky와 touch는 각각의 clean 소스에서 검증했다. 초기 문서의 팀 로컬 수정 13개는 두 실행에 반영되지 않았다. 전체 AST 결과는 당시 producer 기준이며 이후 종료 처리 수정으로 과거 결과를 소급 검증하지 않았다. syscall 점검은 해당 고정 빌드의 정적 연결 범위다.

## 저장소 구성

```text
src/gki_surface/       후보 색인, 설정·빌드 해석, AST, 등록 경로 분석, CLI
tests/                 작은 커널 fixture와 실제 GKI 소스의 수동 검토 사례
evaluation/            분석기와 분리한 수작업 평가 규약·개발용 사례
baselines/             분석기를 import하지 않는 단순 텍스트 검색 기준선
docs/phase1-analyzer.md  설치·실행 방법, 상태 해석, 알려진 한계
docs/WORK_SUMMARY.md     지금까지의 구현·검증 기록
TODO.md                  touch·sky의 병렬 작업과 완료 기준
output/phase1/           생성된 JSON·캐시·빌드 산출물( Git 추적 제외 )
```

커널 소스는 이 저장소에 포함하지 않는다. sky의 WSL Pixel7-Build 입력은
`/home/sky/android-kernel/readme-common-6612ef9d0b09`다. 다른 위치에서는 `--source`와
실제 소스 시험의 프로세스 환경변수 `GKI_COMMON_ROOT`를 지정한다.

## 시작하기

WSL Ubuntu에서 실행한다.

```sh
cd /absolute/path/to/kernel-source-analyzer
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m unittest discover -s baselines -v
.venv/bin/python -m unittest discover -s evaluation -v
.venv/bin/gki-surface --help
```

빌드, 색인, AST, 분석 명령과 판정 상태의 의미는 [사용법](docs/phase1-analyzer.md)에 있다. 현재 작업과 미완료 항목은 [작업 요약](docs/WORK_SUMMARY.md), touch·sky의 분담은 [TODO](TODO.md)를 참고한다.

과거 정적 분석 1차 범위는 외부 벤더 모듈, 실기기 실행, SELinux·DAC에 따른 주체별 접근 제어, ioctl 명령·인자 구조 복원을 포함하지 않았다. 현재 배포 준비에서는 기기 수집과 선택적 probe 실행을 추가하고 있으며, 실제 기기·System·Radio 검증과 접근제어 모델의 완료 여부는 [구현 완료 추적](docs/IMPLEMENTATION_STATUS.md)에 따로 기록한다.
