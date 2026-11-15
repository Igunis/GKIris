# 세션 인계 컨텍스트 — 2026-11-12

## 먼저 확인할 것

현재 작업은 `gki-surface-analyzer`의 **최종 1차 배포 버전** 준비다. 저장소는 `/mnt/d/ssa_android_kernel/gki-surface-analyzer`, 인계 브랜치는 `handoff/20261112`다. 이 브랜치는 `main`의 `6c68d3a`에서 출발해 2026-11-06에 다른 환경에서 진행한 미커밋 구현과 이 인계 문서를 보존한다. 새 세션에서는 먼저 `git status`, `git log -3 --oneline`, `git fetch origin`으로 실제 상태를 확인한다. 이 문서의 커밋 시점 뒤에 생긴 변경이 있으면 현재 상태를 우선한다.

```sh
git switch handoff/20261112
git status --short --branch
git log -3 --oneline --decorate
```

마지막 확인의 원격 추적 참조는 `main=6c68d3a`, `sky=033fdd2`, `t0uch3=583d3e6`이었다. `sky`와 `t0uch3`의 코드 변경은 이전에 `main`에 통합됐다. 이 환경에서 GitHub SSH 22번 포트가 시간 초과되면 다음 방식으로 443번 포트를 사용했다.

```sh
git -c core.sshCommand='ssh -p 443 -o HostName=ssh.github.com -o BatchMode=yes' fetch origin
```

## 현재 구현과 검증

기존 미커밋 변경은 제품 코드 10개 파일, 시험 5개, 문서와 평가 기록 8개를 포함했다. 주요 추가 모듈은 `array_flow.py`, `ast_store.py`, `inventory.py`, `device.py`, `device_transport.py`다. 기존 `analysis.py`, `cli.py`, `kbuild.py`, `report.py`, `source.py`도 수정했다. `git show --stat`과 [구현 완료 추적](IMPLEMENTATION_STATUS.md)에서 범위를 확인한다.

- 전체 소스 색인, 배열 원소와 지역 별칭을 통한 `f_op` 연결, SQLite 기반 AST 함수 조회, 등록 탐색 자원 상한과 진단, `inventory` 명령을 구현했다.
- `collect` 명령은 ADB를 통해 기기 식별, `/dev` 항목, 모듈, 수집기 자격 표본을 기록하고 명령별 원시 stdout/stderr와 저널을 보존한다. [수집 절차](runtime-collector.md)에 입력과 출력이 있다.
- 2026-11-12 이 환경에서 재실행한 시험은 `tests` **361개**, `baselines` **9개**, `evaluation` **21개**, 총 **391개 통과**였다. 실패·오류·건너뜀은 없었다. 시험 통과는 실제 기기 검증이나 독립 평가 완료의 증거가 아니다.
- `git diff --check`는 인계 작업 전 변경에 대해 통과했다. 2026-11-06에 빌드한 최신 wheel은 `output/runtime-20261106/dist/gki_surface-0.1.0-py3-none-any.whl`에 있다. 그때 별도 설치와 소스 일치가 검증됐으며, 다음 릴리스 후보에서는 다시 빌드·검증해야 한다.

다음은 현재 WSL에서 시험할 때 사용한 명령이다. 루트의 `.venv`는 Python 3.12.3과 필요한 의존성을 갖췄다. 저장소의 `.venv-local`은 Python 3.14.4다.

```sh
cd /mnt/d/ssa_android_kernel/gki-surface-analyzer
export GKI_COMMON_ROOT=/mnt/d/ssa_android_kernel/environ/android-kernel-gki/common
export GKI_TEST_CLANG=/mnt/d/ssa_android_kernel/environ/android-kernel-gki/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang
PYTHONPATH=src /mnt/d/ssa_android_kernel/.venv/bin/python -m unittest discover -s tests
PYTHONPATH=src /mnt/d/ssa_android_kernel/.venv/bin/python -m unittest discover -s baselines
PYTHONPATH=src /mnt/d/ssa_android_kernel/.venv/bin/python -m unittest discover -s evaluation
```

## 분석 입력과 결과의 경계

2026-11-06 검증의 **사용자 지정 커널**은 당시 `/home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel/common`의 `00ed7c2479b4cbaa697060c41f683f2e3666edea`였다. 이 절대경로는 현재 WSL에 없다. 현재 접근 가능한 `/mnt/d/ssa_android_kernel/environ/android-kernel-gki/common`은 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이고, 추적 파일 13개가 수정돼 있다. 서로 다른 입력으로 취급한다. 기존 분석 JSON의 `source_root`만 바꿔 재사용하지 않는다.

- 사용자 지정 커널의 컴파일 DB 2,874개 중 소스 내부 2,868개를 등록했고, 소스 밖 생성 C 6개는 제외 사유를 보존했다. Binder·eventfd·socket 관련 4개 TU의 AST만 `OK`다. 따라서 **전체 2,868개 AST와 정식 `ast-merge`는 미완료**다.
- 같은 커널의 전체 소스 색인은 61,721파일·411,904객체, 전체 소스와 대표 AST의 분석은 후보 24,105개다. `output/implementation-20261106-LQn0x3/`에 `analysis-final.json`, `inventory-final.json`, `report-final.md`, `verification-final.json` 등이 있다. 목록은 TU 2,868개, 산출물 항목 2,410개, 모듈 근거 1,476개다. 1,476은 고유 드라이버 수가 아니다.
- `output/ast-20261106-qNxhfW/`에는 당시 `build.json`, AST manifest, 대표 분석·검증 기록이 있다. 입력 해시와 실행 절차는 [2026-11-06 로컬 검증 기록](session-progress-20261106.md)을 따른다. 이 `output/` 자료는 Git 추적 대상이 아니므로 다른 컴퓨터에는 자동으로 전달되지 않는다.
- 과거 touch run-003은 별도 `6612ef9…` clean 빌드에서 2,867개 AST와 정식 결합 `VALID`를 기록한 결과다. 그 근거를 사용자 지정 커널의 전체 AST 완료로 합치지 않는다. [이전 인계](SESSION_HANDOFF.md)와 [재현 기록](repro/README.md)에 근거 경계가 있다.
- 평가 스냅샷 31개 파일 중 사용자 지정 커널과 다른 파일은 `drivers/android/binder.c` 하나다. 현재 pilot 3건과 개발 사례 10건은 최종 holdout이 아니다. 기존 정답·스냅샷을 자동 수정하거나 이 커널의 최종 정확도 점수로 발표하지 않는다.
- `output/runtime-20261106/missing-adb/`는 없는 ADB 실행 파일의 오류 처리를 시험한 자료다. **실제 기기 스냅샷이 아니다.** 현재 WSL에서 `adb`도 발견되지 않았다.

## 1차 배포에서 아직 필요한 일

상위 작업 공간의 계획서 `/mnt/d/ssa_android_kernel/android_gki_build_inventory_runtime_validation_plan_v4.md` 3.2절은 첫 통합 시연, 핵심 도구 완료, 사용자 목표 완료를 구분한다. 계획서는 이 Git 저장소 밖에 있으므로 다른 컴퓨터에서는 별도로 받아야 한다. 이번 세션에서는 1차 배포 범위를 **ADB shell에서 장치 인터페이스 3개와 일반 syscall 1개의 첫 통합 시연**까지 볼지, **System·Radio 실제 주체 검증**까지 볼지, 그리고 GitHub Release·태그/wheel·PyPI 중 배포 대상을 어디로 할지 질문했으나 답을 받지 못했다. 새 세션에서 결정해야 한다. `README.md`의 마지막 문단은 이전 정적 분석 1차 범위를 설명하므로 v4의 런타임 계획과 함께 읽고, 릴리스 범위가 정해지면 갱신한다. 범위가 정해지기 전에도 아래 공통 구현은 진행할 수 있다.

1. [구현 완료 추적](IMPLEMENTATION_STATUS.md)의 I07: 근거 있는 probe 명세, 실행기, 주체별 실행 경로, timeout·정리·실패 격리를 구현한다. 무작위 syscall/ioctl 전수 탐색으로 대체하지 않는다.
2. I08: 직접 `openat`의 DAC·SELinux 근거를 사용해 `ALLOW`·`DENY`·`UNKNOWN`·도구 오류를 보수적으로 구분하고, 예측과 실제 관측을 분리한다.
3. I09: 정적 분석, 기기 수집, probe 관측을 연결한 주체별 JSON·CSV·정적 HTML 보고서를 만든다. 원시 관측과 재현 입력을 따라갈 수 있어야 한다.
4. I02·I04·I05: 사용자 지정 커널의 전체 AST/정식 결합, TU·모듈·인터페이스와 바이너리 syscall 연결, 새 소스 스냅샷을 사용한 독립 holdout 평가를 완료한다. 현재 커널 입력이 없으므로 이를 다른 커널의 결과로 대체하지 않는다.
5. 실제 AVD/기기를 확보한 뒤 ABI·커널·빌드 일치를 먼저 확인하고 shell에서 3개 장치와 1개 syscall을 시험한다. System·Radio 검증은 해당 자격으로 **실제로 실행한 증거**가 있어야 완료다. Pixel 7 AVD 하드웨어 프로필 이름만으로 실제 Pixel 7 커널로 간주하지 않는다.
6. 릴리스 범위가 정해지면 wheel 재빌드·별도 설치, CLI end-to-end, 문서·버전·산출물·재현 자료를 최종 감사한다. 현재 `pyproject.toml` 버전은 `0.1.0`이며 첫 배포 아티팩트로 확정하지 않았다.

과거 `bpf/resolve_btfids` 실패 원인은 원시 로그가 없어 미확정이다. 현재 시험 391개 통과와 이전 빌드 성공만으로 과거 실패 원인을 확정하지 않는다. 자세한 보류 이유와 완료 근거는 [구현 완료 추적](IMPLEMENTATION_STATUS.md)을 따른다.
