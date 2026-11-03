# GKI 사용자 공간 인터페이스 분석기

안드로이드 `android14-6.1` GKI `common`의 ARM64 및 AArch32 compat 경로를 대상으로, 사용자 공간 인터페이스 후보와 설정·핸들러·등록 경로의 근거를 분리해 기록하는 정적 분석기다. 현 단계의 결과는 **실기기 접근 가능성이나 취약점 영향 판정이 아니다.**

## 현재 상태

| 항목 | 상태 |
|---|---|
| Python CLI와 계열별 추출·분석 모델 | 구현됨. 지원 패턴 밖의 경로는 미확인으로 남김 |
| 전체 `common` 소스 후보 색인 | 과거 `output/phase1/source-index.json` 생성 기록. 이번 작업에서는 재생성·재검증하지 않음 |
| 최종 `.config` 기록 | 성공한 run-003 설정·사본의 현재 해시 일치 확인. [전체 AST 증거](docs/repro/full-gki-ast-20261030.md) |
| 기준 빌드와 compilation database | run-003 빌드 종료 0 기록 보존. 원본 DB 2,873개·수집 2,867개·생성 C 제외 6개를 현재 입력에서 재계산 |
| 전체 Clang AST 수집·정식 결합 | run-003 수집 2,867개 모두 OK. 정식 `ast-merge` VALID와 결합 전후 명령·근거 대조 완료([완료 근거](docs/agent-state/recovery.md#완료한-단위와-시험)). 원본 DB 2,873개 중 제외 6개는 유지 |
| syscall 최종 링크 경계 | 2026-11-03 고정 run-003의 native·compat 각 451슬롯을 보존 전처리·AST·ELF·RELR와 대조. 기본 미구현 연결 native 180·compat 89, 그 외 구현 연결 271·362, 연결 미확정 0. weak 여부와 기본 stub 판정을 구분함([조회 근거·절차](docs/repro/README.md#2026-11-03-syscall-최종-링크-확인)) |
| 전체 최종 Analyzer·독립 검토 | 미완료. 옛 `resolve_btfids` 실패 원인도 미완료. 위 syscall 확인은 고정 빌드의 정적 테이블 연결 범위이며, 전체 실행 경로·실기기 접근 성공이나 범용 분석기의 자동 링크 판정을 뜻하지 않음 |

전체 AST 결과는 당시 producer 기준이다. 이번 종료 처리 수정으로 과거 실행·해시를 소급 검증한 것은 아니다. 날짜가 명시된 과거 부분 실행·중단 기록은 당시 범위로 읽는다.

기준 커널 HEAD는 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이다. 초기 문서의 로컬 수정 13개와 과거 실패 로그는 현재 확보하지 못했다. 이번에는 별도 manifest의 깨끗한 기준 트리와 보존된 run-003 입력을 확인했다. 두 환경을 같은 입력으로 간주하지 않는다. 같은 커밋만 체크아웃해도 동일한 입력이 되는 것은 아니다.

## 저장소 구성

```text
src/gki_surface/       후보 색인, 설정·빌드 해석, AST, 등록 경로 분석, CLI
tests/                 작은 커널 fixture와 실제 GKI 소스의 수동 검토 사례
docs/phase1-analyzer.md  설치·실행 방법, 상태 해석, 알려진 한계
docs/WORK_SUMMARY.md     지금까지의 구현·검증 기록
TODO.md                  touch·sky의 병렬 작업과 완료 기준
output/phase1/           생성된 JSON·캐시·빌드 산출물( Git 추적 제외 )
```

커널 소스는 이 저장소에 포함하지 않는다. 현재 작업 공간에서는 `../environ/android-kernel-gki/common`을 입력으로 사용한다. 다른 위치에 둘 경우 `--source`와 실제 소스 시험의 `GKI_COMMON_ROOT`를 지정한다.

## 시작하기

WSL Ubuntu에서 실행한다.

```sh
cd /mnt/d/ssa_android_kernel/gki-surface-analyzer
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/gki-surface --help
```

빌드, 색인, AST, 분석 명령과 판정 상태의 의미는 [사용법](docs/phase1-analyzer.md)에 있다. 현재 작업과 미완료 항목은 [작업 요약](docs/WORK_SUMMARY.md), touch·sky의 분담은 [TODO](TODO.md)를 참고한다.

외부 벤더 모듈, 실기기 실행, SELinux·DAC에 따른 주체별 접근 제어, ioctl 명령·인자 구조 복원은 1차 범위 밖이다. 이 단계의 완료 조건은 ‘모든 인터페이스를 증명’하는 것이 아니라, 조사한 범위와 누락·미확인 근거까지 재검토 가능하게 제시하는 것이다.
