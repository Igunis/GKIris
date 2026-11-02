# GKI 사용자 공간 인터페이스 분석기

안드로이드 `android14-6.1` GKI `common`의 ARM64 및 AArch32 compat 경로를 대상으로, 사용자 공간 인터페이스 후보와 설정·핸들러·등록 경로의 근거를 분리해 기록하는 정적 분석기다. 현 단계의 결과는 **실기기 접근 가능성이나 취약점 영향 판정이 아니다.**

**현재 통합 상태는 [세 브랜치 통합 보고](docs/branch-integration-20261102.md)를 먼저 보세요.**
sky의 세부 결과는 [1차 제출 요약](docs/sky-submission.md)을 참고한다.
자세한 근거는 [기술 인계](docs/sky-final-handoff.md)와 [작은 CLI 데모](docs/sky-demo.md)에 있다.
S0~S5 재검토에서 확인한 주석·문자열 오탐, 정수 계산, 식별자 토큰 오류를 보완했다.
2026-10-29 물리 행 수정은 [독립 검수](docs/evidence/physical-line-fix-review-20261029.txt)에서
`PASS_FOR_PHYSICAL_LINE_FIX_SCOPE`로 승인됐다. 검수된 전체 시험은 145 PASS / FAIL·ERROR·SKIP 0이며,
고정 입력의 전체 색인·직접 호출 audit·ABI 비교도 해당 범위에서 통과했다.
[sky 개인 1차 기준 대조](docs/sky-phase1-acceptance.md)는 기존 30기준 중 충족27·증거 부족0·후속2·담당 밖1이다.
**sky 개인 기술 완료 기준은 [독립 검수](docs/evidence/phase1-final-20261029/REVIEW.txt)를 통과했다.** 해당 문서의 커밋·push 보류 표기는 당시 기록이며, 현재 코드는 `sky` 브랜치에서 통합됐다. 제출 정리 때 전체 시험/색인을 다시 실행하지 않았다.
touch의 별도 clean 빌드와 대표 AST는 성공했다. 전체 AST·최종 설정 기반 통합 분석과 팀 입력 일치 검증은 별도다.
현재 분석 경로는 AST 명령·소스 근거와 평가 스냅샷의 파일 해시 연결을 검사한다. 세부 조건은 [사용법](docs/phase1-analyzer.md)과 [평가 규약](evaluation/README.md)에 있다.
현재 수치·경로·한계는 최신 인계 문서를 따른다.

## 현재 상태

| 항목 | 상태 |
|---|---|
| Python CLI와 계열별 추출·분석 모델 | 구현됨. 지원 패턴 밖의 경로는 미확인으로 남김 |
| 전체 `common` 소스 후보 색인 | README 커밋 원본의 새 색인 생성. 최신 경로·해시는 인계 문서 참조, Git 제외 |
| sky 입력의 최종 `.config` | 미확보. mini/fragment 실험 설정과 구별 |
| touch의 별도 clean 기준 빌드 | Kleaf 컴파일 DB 타깃 성공. 원본 DB 2,873개 명령과 같은 실행의 최종 설정·산출물 근거를 기록. [재현 자료](docs/repro/README.md) 참조 |
| AST와 결합 | 대표 Binder·eventfd·socket 3개 성공. 실행 기록·부분 결과 결합 코드 있음. 전체 AST는 미실행 |
| 독립 평가 | 수작업 개발 사례 10개와 B0/B1 기준선. 최종 보류 표본·정확도 평가는 미완료 |

기준 커널 HEAD는 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이며 sky가 검증한 소스는 Git clean이다.
**README 커밋 원본을 사용했으며 팀장님의 로컬 수정 13개는 미반영**이다. touch의 clean 빌드도 그 수정 상태를 재현하지 않았다.
팀의 별도 `build-unverified.json` 기록이나 Pixel7 빌드 입력과 혼합하지 않는다.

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

외부 벤더 모듈, 실기기 실행, SELinux·DAC에 따른 주체별 접근 제어, ioctl 명령·인자 구조 복원은 1차 범위 밖이다. 이 단계의 완료 조건은 ‘모든 인터페이스를 증명’하는 것이 아니라, 조사한 범위와 누락·미확인 근거까지 재검토 가능하게 제시하는 것이다.
