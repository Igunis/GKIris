# GKI 사용자 공간 인터페이스 분석기

안드로이드 `android14-6.1` GKI `common`의 ARM64 및 AArch32 compat 경로를 대상으로, 사용자 공간 인터페이스 후보와 설정·핸들러·등록 경로의 근거를 분리해 기록하는 정적 분석기다. 현 단계의 결과는 **실기기 접근 가능성이나 취약점 영향 판정이 아니다.**

**현재 로컬 작업은 [구현 완료 추적](docs/IMPLEMENTATION_STATUS.md)과 [2026-11-17 로컬 GKI 검증](docs/local-verification-20261117.md)을 먼저 보세요.**
2026-11-18에 사용자가 정한 **GKI 소스·`vmlinux`까지의 1차 범위는 [항목별 감사](docs/static-completion-20261118.md)에서 완료**로 판정했다. 실제 기기 검증은 이 범위에 포함되지 않는다.
이전 브랜치 통합 기록은 [2026-11-05 업데이트](docs/branch-update-20261105.md)에 있다.
다른 세션에서 이어갈 때는 [구현 완료 추적](docs/IMPLEMENTATION_STATUS.md)과 [로컬 GKI 검증](docs/local-verification-20261117.md)을 읽는다. [이전 세션 인계](docs/SESSION_HANDOFF.md)는 과거 실행 기록이다.
sky의 세부 결과는 [1차 제출 요약](docs/sky-submission.md)을 참고한다.
자세한 근거는 [기술 인계](docs/sky-final-handoff.md)와 [작은 CLI 데모](docs/sky-demo.md)에 있다.
S0~S5 재검토에서 확인한 주석·문자열 오탐, 정수 계산, 식별자 토큰 오류를 보완했다.
2026-10-29 물리 행 수정은 [독립 검수](docs/evidence/physical-line-fix-review-20261029.txt)에서
`PASS_FOR_PHYSICAL_LINE_FIX_SCOPE`로 승인됐다. 검수된 전체 시험은 145 PASS / FAIL·ERROR·SKIP 0이며,
고정 입력의 전체 색인·직접 호출 audit·ABI 비교도 해당 범위에서 통과했다.
[sky 개인 1차 기준 대조](docs/sky-phase1-acceptance.md)는 기존 30기준 중 충족27·증거 부족0·후속2·담당 밖1이다.
**sky 개인 기술 완료 기준은 [독립 검수](docs/evidence/phase1-final-20261029/REVIEW.txt)를 통과했다.** 해당 문서의 커밋·push 보류 표기는 당시 기록이며, 현재 코드는 `sky` 브랜치에서 통합됐다. 제출 정리 때 전체 시험/색인을 다시 실행하지 않았다.
touch의 별도 clean 빌드에서 수집한 명령 2,867개의 AST와 정식 결합은 과거 실행이다. 현재 다운로드한 GKI에서는 같은 로컬 소스·설정·DB의 2,868개 명령을 새로 실행·결합하고 전체 Analyzer와 평가 입력을 대조했다.
현재 분석 경로는 AST 명령·소스 근거와 평가 스냅샷의 파일 해시 연결을 검사한다. 세부 조건은 [사용법](docs/phase1-analyzer.md)과 [평가 규약](evaluation/README.md)에 있다.
현재 수치·경로·한계는 [로컬 GKI 검증](docs/local-verification-20261117.md)을 따른다.

## 현재 상태

| 항목 | 상태 |
|---|---|
| Python CLI와 계열별 추출·분석 모델 | 구현됨. 지원 패턴 밖의 경로는 미확인으로 남김 |
| 제공 산출물·모듈 목록 | `inventory`·`inventory-link` 구현. 현재 GKI의 모듈 TU 164/164개에 Kbuild·산출물 근거 연결. 모듈 ELF 재배치/BTF/전체 AST 필드 연결 335/335건, 빌드 실행 기록과 대조한 빌트인 핸들러 심볼 5,020건 확인. 기기 배치·로드는 별도 |
| 현재 GKI syscall 테이블 | `syscall-link`로 native·compat 902/902개 ELF 슬롯과 전처리 대상·`System.map`·상대 재배치 일치 확인. 정적 `-ENOSYS` 반환 180·89개 분리. 다른 함수 의미와 기기 호출은 별도 |
| AVD·기기 메타데이터 수집 | [`collect`](docs/runtime-collector.md) 구현·모의/로컬 검증. 실제 AVD 및 System·Radio 검증은 미완료 |
| 선택적 정상 probe 실행 | [`probe-build`·`probe-run`](docs/runtime-probes.md) 초안 구현. C 실행기와 모의 ADB 검증; 실제 기기·빌드 대응 검증은 미완료 |
| 직접 open 예측과 주체별 보고서 | [`probe-predict`·`probe-report`](docs/runtime-probes.md) 초안 구현. 미수집 정책 조건은 `UNKNOWN`; 일치하는 실행 커널과 동일 빌드 연결 근거가 있으면 바이너리 심볼·슬롯을 별도 표시. JSON·CSV·정적 HTML 출력 |
| 과거 sky `common` 소스 후보 색인 | README 커밋 원본의 전체 색인·독립 검수 완료. 생성 JSON은 Git 제외 |
| 과거 touch의 최종 `.config`와 기준 빌드 | 별도 clean run-003의 설정·DB·커널·모듈 산출물 해시 기록. 원본 DB 2,873개 중 수집 2,867개·소스 밖 생성 C 6개 제외 |
| 전체 Clang AST 수집·정식 결합 | 현재 로컬 GKI의 2,868개 TU 모두 OK, `ast-merge` VALID. 소스·도구·빌드·병합 manifest 해시 재대조 완료([로컬 검증](docs/local-verification-20261117.md#전체-ast-1차-검증)) |
| 과거 run-003 syscall 링크 | 고정 run-003의 native·compat 각 451슬롯을 전처리·AST·ELF·RELR와 대조. 기본 미구현 연결 180·89, 그 외 구현 연결 271·362, 연결 미확정 0([조회 근거](docs/repro/README.md#2026-11-03-syscall-최종-링크-확인)) |
| 독립 평가 | 현재 GKI의 고정 45건을 전체 AST 분석과 대조해 소스·핸들러·등록 경로 각각 45/45 일치. 별도 빌드 holdout 10건은 소스·핸들러·빌드 10/10, 경로 9/9 판정 일치·1건 보류. 실제 런타임 평가는 별도 |
| 전체 최종 Analyzer | 현재 로컬 소스 61,721파일·AST 2,868/2,868개로 분석 완료. 후보 24,177개·syscall 소스 항목 775개. 분석·연결·평가 해시를 같은 입력에서 재대조했다. 파싱·모델 한계와 기기 실행은 미확인 |

현재 로컬 기준 커널 HEAD는 `00ed7c2479b4cbaa697060c41f683f2e3666edea`다. 과거 sky·touch의 별도 clean 소스 기준 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`과 구분한다. 초기 문서의 팀 로컬 수정 13개는 두 과거 실행에 반영되지 않았다. 새 전체 AST 결과는 현재 로컬 입력에서 별도 생성했다. syscall 점검은 해당 빌드의 정적 연결 범위다.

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

커널 소스는 이 저장소에 포함하지 않는다. 과거 sky의 WSL Pixel7-Build 입력은
`/home/sky/android-kernel/readme-common-6612ef9d0b09`다. 다른 위치에서는 `--source`와
실제 소스 시험의 프로세스 환경변수 `GKI_COMMON_ROOT`를 지정한다.

## 시작하기

Linux 또는 WSL Ubuntu에서 실행한다.

```sh
cd /absolute/path/to/kernel-source-analyzer
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m unittest discover -s baselines -v
.venv/bin/python -m unittest discover -s evaluation -v
.venv/bin/gki-surface --help
```

빌드, 색인, AST, 분석 명령과 판정 상태의 의미는 [사용법](docs/phase1-analyzer.md)에 있다. 현재 소스·`vmlinux` 완료 근거는 [정적 완료 감사](docs/static-completion-20261118.md)를, 이전 팀 작업은 [작업 요약](docs/WORK_SUMMARY.md)과 [TODO](TODO.md)를 참고한다.

과거 정적 분석 1차 범위는 외부 벤더 모듈, 실기기 실행, SELinux·DAC에 따른 주체별 접근 제어, ioctl 명령·인자 구조 복원을 포함하지 않았다. 현재 배포 준비에서는 기기 수집과 선택적 probe 실행을 추가하고 있으며, 실제 기기·System·Radio 검증과 접근제어 모델의 완료 여부는 [구현 완료 추적](docs/IMPLEMENTATION_STATUS.md)에 따로 기록한다.
