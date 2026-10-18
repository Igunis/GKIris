# GKI 사용자 공간 인터페이스 분석기

안드로이드 `android14-6.1` GKI `common`의 ARM64 및 AArch32 compat 경로를 대상으로, 사용자 공간 인터페이스 후보와 설정·핸들러·등록 경로의 근거를 분리해 기록하는 정적 분석기다. 현 단계의 결과는 **실기기 접근 가능성이나 취약점 영향 판정이 아니다.**

## 현재 상태

| 항목 | 상태 |
|---|---|
| Python CLI와 계열별 추출·분석 모델 | 구현됨. 지원 패턴 밖의 경로는 미확인으로 남김 |
| 전체 `common` 소스 후보 색인 | 이 작업 공간의 `output/phase1/source-index.json` 생성됨. Git 추적 제외 |
| 최종 `.config` 기록 | `output/phase1/build-unverified.json`에 있음. `BUILD_NOT_VERIFIED` |
| 기준 빌드와 compilation database | 성공 미확인. `compile_commands.json` 없음 |
| 전체 Clang AST 확인·최종 분석·독립 검토 | 미완료 |

기준 커널 HEAD는 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이다. 로컬 커널 수정 13개는 기존 상태 그대로 보존했으며, 빌드 기록에 Git 상태와 diff를 담았다. 색인 파일에는 조사한 소스의 내용 해시가 있다. 같은 커밋만 체크아웃해도 동일한 입력이 되는 것은 아니다.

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
