# 세션 인계 컨텍스트 — 2026-11-13

## 시작점

작업 저장소는 `gki-surface-analyzer`이고 인계 브랜치는 `handoff/20261112`다. 원격은 `git@github.com:Igunis/kernel-source-analyzer.git`이다. 현재 작업 목표는 **최종 1차 배포 버전 준비**이며, 이 브랜치의 최신 코드는 아직 정식 배포나 실제 기기 검증을 완료했다는 뜻이 아니다. 새 세션에서는 이 문서보다 실제 Git 상태와 새 원격 커밋을 우선한다.

```sh
git switch handoff/20261112
git status --short --branch
git log -5 --oneline --decorate
git fetch origin
git branch -rvv
```

이 WSL 환경에서 기본 SSH 22번 포트가 막히면 다음처럼 443번 포트를 사용했다.

```sh
git -c core.sshCommand='ssh -p 443 -o HostName=ssh.github.com -o BatchMode=yes' fetch origin
```

2026-11-13 확인 시 원격 추적 참조는 `main=6c68d3a`, `sky=033fdd2`, `t0uch3=583d3e6`이었다. 두 작업 브랜치의 앞선 변경은 `main`에 통합됐고, 현재 개발분은 `handoff/20261112`에 있다. 과거 분석·빌드 입력과 결과는 [2026-11-12 인계](SESSION_CONTEXT_20261112.md)에 자세히 기록돼 있다.

## 이번 인계에서 추가된 코드

- `collect`가 `/dev` 경로 상위 디렉터리의 소유자·mode와 `/sys/kernel/notes`의 GNU build ID를 수집한다. 명령 원본과 오류도 남긴다. [수집 절차](runtime-collector.md)를 따른다.
- `probe-build`는 패키지에 포함된 제한된 C 실행기를 빌드한다. `probe-run`은 고정된 catalog·snapshot·예측의 해시를 대조하고 ADB shell에서 명시한 `/dev` `openat` 또는 `getpid`를 실행한다. 실행기 자체의 자격과 반환값·errno, timeout, 정리 상태, ADB 원시 출력을 기록한다. System·Radio 명세는 현재 `NO_TEST_CONTEXT`로 건너뛴다.
- `build.json`의 `vmlinux` 해시와 커널 GNU build ID를 기기 snapshot과 비교해 `MATCHED`·`MISMATCH`·`UNKNOWN`을 구분한다. 확인된 불일치는 옵션으로 우회하지 않는다. build ID 일치만으로 소스·설정 출처 전체를 증명하지는 않는다.
- `probe-predict`는 실제 실행 전에 직접 열기의 경로 mode·SELinux·seccomp 정보를 사용해 보수적 예측을 고정한다. ACL, SELinux allow 규칙, seccomp 필터 본문이 없으면 관련 판단은 `UNKNOWN`으로 남긴다.
- `probe-report`는 정적 분석, 기기 수집, 예측, 관측을 출처 해시로 연결해 JSON·CSV·정적 HTML을 만든다. 바이너리 포함과 접근 가능성을 정적 후보만으로 단정하지 않는다.
- `examples/probes-shell-smoke.json`은 `/dev/null`, `/dev/zero`, `/dev/urandom`, `getpid`의 배선 점검용 예시다. 이 예시로 특정 AVD의 최종 3개 인터페이스와 syscall 1개 시연을 완료했다고 주장하지 않는다.

명령 예시, 안전 범위와 판정의 의미는 [probe 실행 절차](runtime-probes.md)에 있다. 관련 제품 코드는 `src/gki_surface/{device,build_match,probe,prediction,probe_report,cli}.py`와 `probe_runner.c`다. `pyproject.toml`은 C 소스의 wheel 포함을 설정한다.

## 검증과 로컬 산출물

2026-11-13 WSL에서 Python 3.12.3, 아래 Clang과 대체 GKI 경로를 지정해 `tests` **386개**, `baselines` **9개**, `evaluation` **21개**, 합계 **416개**가 통과했다. 당시 wheel `output/release-prep-20261113/dist-handoff/gki_surface-0.1.0-py3-none-any.whl`의 SHA-256은 `2bb416904a299a31eaaf7c0822f03e3e056937da541bc5ab6abfe5a6c70d6e98`이다. 앞선 합성 CLI 입력은 도구 배선 시험이지 Android 실기기 증거가 아니다. `output/`은 Git에 포함되지 않는다.

**2026-11-15 갱신:** 접근제어 예측과 관측을 비교할 때 `EACCES`·`EPERM` 이외의 실패와 부팅 상태가 바뀐 run은 일치·불일치로 세지 않도록 수정했다. 전체 시험은 `tests` **388개**, `baselines` **9개**, `evaluation` **21개**, 합계 **418개**가 통과했다. 그때의 wheel은 `output/release-prep-20261113/dist-20261115/gki_surface-0.1.0-py3-none-any.whl`, SHA-256 `8f384121b5a20aff4aee42274736c3a240473849d4ca9b263c1501e230b4651e`이다. 별도 설치본과 작업 트리의 Python·C 소스 25개 파일이 바이트 단위로 일치했고 설치본의 보고서 시험 7개가 통과했다. 합성 CLI 보고서는 JSON·CSV·HTML을 만들고 예상대로 `PARTIAL`/종료 코드 2를 반환했다. 로컬 로그는 `output/release-prep-20261113/{tests,baselines,evaluation}-20261115.log`에 있다.

**2026-11-15 후속 검증:** 보고서가 probe 명령의 원시 stdout/stderr 파일 이름·크기·SHA-256을 확인하고 누락·변경·잘못된 명령 참조 시 접근제어 비교를 보류하도록 했다. 전체 시험은 `tests` **391개**, `baselines` **9개**, `evaluation` **21개**, 합계 **421개**가 통과했다. 그때의 wheel은 `output/release-prep-20261115/dist-final/gki_surface-0.1.0-py3-none-any.whl`, SHA-256 `8ab85cc1b6bb734b6a389769baa81daae288b2cb183f8d8808f0f29315ac27f6`이다. 별도 설치본의 보고서 시험 10개가 통과했고 Python·C 소스 25개 파일이 작업 트리와 일치했다. 합성 CLI는 JSON·CSV·HTML을 생성하고 예상된 `PARTIAL`/종료 코드 2를 반환했다. 로컬 로그는 `output/release-prep-20261115/{tests-final,baselines,evaluation}.log`에 있으며 원시 증거 대조는 파일 묶음의 일관성 검사지 서명이나 진위 증명은 아니다.

**2026-11-15 실행기 후속 검증:** 장치 FD `close`까지 실행기 alarm이 유지되도록 수정했다. 호스트의 지연 `close` 통합 시험에서 제한 시간 1초에 종료 코드 124를 확인했다. 최신 Android arm64-v8a 실행기 SHA-256은 `546ab1cf079cd37ba53ea0de8bc3a07446d73a68d26ae10cc7bf281e924fcd2d`, 당시 개발 wheel `output/release-prep-20261115/dist-runner-timeout/gki_surface-0.1.0-py3-none-any.whl`의 SHA-256은 `281ddccd1674be3a19d313f75eb1a72b15a0dc6765d2834792a904ed63f47d38`이다. 별도 설치본과 작업 트리의 Python·C 소스 25개가 일치하며 설치본 probe 시험 12개가 통과했다. 전체 시험은 `tests` **392개**, `baselines` **9개**, `evaluation` **21개**, 합계 **422개** 통과했다. 원본 사용자 커널의 `build.json`에 기록된 `vmlinux`와 `System.map` 경로는 이 환경에서 여전히 존재하지 않아 바이너리 링크 검증은 수행하지 않았다.

**2026-11-15 수송 계층 검증:** ADB 명령 제한 시간 후 프로세스 종료 확인을 최대 2초로 제한하고 `reap_status=REAPED/UNCONFIRMED`를 저널에 기록한다. 전체 시험은 `tests` **393개**, `baselines` **9개**, `evaluation` **21개**, 합계 **423개**가 통과했다. 최신 개발 wheel `output/release-prep-20261115/dist-transport-reap/gki_surface-0.1.0-py3-none-any.whl`의 SHA-256은 `db05bd242cc5c9cfa9b50b3b466d9ffdbccc7294830fa0c096e337de3933aa08`이다. 별도 설치본의 수집·수송 시험 18개가 통과했고 Python·C 소스 25개가 작업 트리와 일치했다. 로컬 로그는 `output/release-prep-20261115/{tests,baselines,evaluation}-transport-reap.log`에 있다. `UNCONFIRMED`는 원격 프로세스 종료를 확증하지 않는다.

```sh
cd /mnt/d/ssa_android_kernel/gki-surface-analyzer
export GKI_COMMON_ROOT=/mnt/d/ssa_android_kernel/environ/android-kernel-gki/common
export GKI_TEST_CLANG=/mnt/d/ssa_android_kernel/environ/android-kernel-gki/prebuilts/clang/host/linux-x86/clang-r487747c/bin/clang
PYTHONPATH=src /mnt/d/ssa_android_kernel/.venv/bin/python -m unittest discover -s tests
PYTHONPATH=src /mnt/d/ssa_android_kernel/.venv/bin/python -m unittest discover -s baselines
PYTHONPATH=src /mnt/d/ssa_android_kernel/.venv/bin/python -m unittest discover -s evaluation
```

다른 환경에서는 위 절대경로를 그 환경의 실제 소스·컴파일러 경로로 바꾼다. 이 환경에는 사용자가 11월 6일 지정한 `/home/igunis/Desktop/SCH/secu/ssa_gki_project/android_gki_kernel/common`의 커널 HEAD `00ed7c2479b4cbaa697060c41f683f2e3666edea`가 없다. 현재 접근 가능한 `environ/android-kernel-gki/common`은 HEAD `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이고 추적 파일 13개가 수정돼 있다. 서로 다른 입력으로 취급하며 기존 분석 JSON의 `source_root`만 바꿔 재사용하지 않는다.

## 아직 완료되지 않은 일

1. 상위 계획서 `/mnt/d/ssa_android_kernel/android_gki_build_inventory_runtime_validation_plan_v4.md`의 1차 배포 범위와 배포 대상을 확정한다. 이 계획서는 Git 저장소 밖에 있다. 첫 통합 시연, 핵심 도구 완료, 사용자 목표 완료는 서로 다른 단계다. 이전 세션에서 실기기 shell 3개 장치+1개 syscall까지를 첫 배포로 볼지 System·Radio 실제 주체 검증까지 포함할지, 태그/wheel·GitHub Release·PyPI 중 어디에 배포할지 질문했으나 답은 없었다.
2. Android NDK로 대상 ABI용 실행기를 빌드하고 실제 AVD/기기에서 새 snapshot, 빌드 대응, 예측, shell probe, 보고서를 한 흐름으로 검증한다. **2026-11-15 보충:** 작업 공간의 NDK r23 arm64 Clang을 찾아 실행기 교차 빌드는 완료했다. [실행 절차](runtime-probes.md)에 ABI·로더·해시 근거가 있다. 이 환경에서 ADB·AVD 연결은 확인되지 않아 기기 실행은 여전히 미완료다. Pixel 7 AVD 프로필 이름만으로 실제 Pixel 7 커널이나 ARM64 빌드 일치를 가정하지 않는다.
3. 실제 System·Radio 서비스 문맥용 실행 경로와 자격 검증, SELinux 정책·ACL·seccomp 자료를 사용한 예측 검증이 필요하다. 현재 System·Radio는 실제 주체로 실행하지 않으며 명세만 허용한다.
4. 사용자 지정 커널의 2,868 TU 전체 AST와 정식 결합, TU·모듈·인터페이스 및 바이너리 syscall 연결, 같은 소스 스냅샷을 사용한 독립 holdout 평가가 남았다. 과거 touch의 별도 `6612ef9…` 빌드 전체 AST 결과를 이 커널의 완료 증거로 옮기지 않는다.
5. 범위와 입력이 정해지면 wheel·CLI·재현 기록을 다시 검증하고 릴리스 버전·태그·게시 위치를 결정한다. 현재 `0.1.0` wheel은 개발 검증용이고 실제 배포를 수행하지 않았다. 과거 `bpf/resolve_btfids` 오류 원인은 당시 원시 로그가 없어 여전히 미확정이다.

완료 근거와 남은 범위는 [구현 완료 추적](IMPLEMENTATION_STATUS.md)을 따른다. 새 세션에서는 실제 입력·기기·출시 범위가 확인되기 전까지 `UNKNOWN`과 `PARTIAL`을 성공으로 바꾸지 않는다.
