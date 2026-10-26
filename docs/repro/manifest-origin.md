# 새 기준 후보의 공식 출처와 한계

상태(2026-10-26): **단일 PC의 컴파일 DB 타깃 빌드와 기존·v2 기록기의 대표 TU 3개 AST 성공 확인**.
전체 AST·실제 커널 강제 중단·다른 PC 재현은 미검증이다. 과거 작업 환경을 복원한 자료가 아니다.
메타데이터 대조·다운로드·첫 빌드 검증일: 2026-10-19. 각 검증의 범위를 구분한다. 실제 취득 과정과 얕은 이력 현황은 [README](README.md#실제-취득-기록과-얕은-이력)에 기록했다.

## 출처와 선택 이유

- [공식 manifest](https://android.googlesource.com/kernel/manifest/+/044de8a1852fcf7cba788c633baf538e440f4f82/default.xml): `kernel/manifest`의 커밋 `044de8a1852fcf7cba788c633baf538e440f4f82`.
- [공식 superproject](https://android.googlesource.com/kernel/superproject/+/98bd9fefd10e7e6bd885a45d96c730d061ca6467/): 커밋 `98bd9fefd10e7e6bd885a45d96c730d061ca6467`에 기록된 프로젝트별 커밋을 사용했다.
- [.supermanifest](https://android.googlesource.com/kernel/superproject/+/98bd9fefd10e7e6bd885a45d96c730d061ca6467/.supermanifest)는 위 manifest 커밋을 가리킨다.
- [공식 커널 준비·빌드 안내](https://source.android.com/docs/setup/build/building-kernels)와 [지원 빌드 시스템](https://source.android.com/docs/setup/reference/bazel-support)은 이 계열에 Kleaf를 안내한다.

manifest는 여러 저장소의 경로와 버전을 지정하는 목록이다. superproject는 하위 저장소의 커밋 조합을 기록한 상위 저장소다. 브랜치는 이후 움직일 수 있으므로 본 후보는 프로젝트별 40자리 커밋으로 고정한다.

manifest 브랜치 `common-android14-6.1`과 common 소스 브랜치 `android14-6.1`은 서로 다른 저장소의 이름이다. 공식 manifest의 기본 빌드 도구 브랜치는 `main-kernel-build-2023`이지만, 본 후보에는 이 이름 대신 실제 커밋을 넣었다.

## 프로젝트 수와 커밋 대조

공식 XML의 활성 `<project>`는 **18개**다. 주석 속 `kernel/tests`는 활성 프로젝트가 아니며, `<superproject>`도 이 수에 포함하지 않는다. 고정 superproject의 디렉터리를 재귀 조회해 얻은 Git 하위 저장소 참조도 동일한 18개 경로다.

| 경로 | 이 후보의 커밋 |
|---|---|
| `build/kernel` | `120ee136dc3b65275b400d51f7292163bb4cb3cd` |
| `common` | `6612ef9d0b09420469e261578372ab3cc9aa9cf1` |
| `kernel/configs` | `bd79f38685cf939ab836dd8ddd2e01506ccff47a` |
| `common-modules/virtual-device` | `529e4edbd01fb9d7c8ace1d006e0976145dcd728` |
| `common-modules/wonder` | `71026f6078ca5c44e173d12151e767781a12beb5` |
| `prebuilts/clang/host/linux-x86` | `382db94fa9597402b69e252c36bf9902cc283b82` |
| `prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8` | `f6d40532273c8bd628b960ecc0970c7294c8d891` |
| `prebuilts/build-tools` | `4649614b4030ad825f2e94401d04526651f44e88` |
| `prebuilts/clang-tools` | `f08a96e4015aed7c0341b880ccd85500b1b44a26` |
| `prebuilts/kernel-build-tools` | `e905be252a53d20c52bd9e59df3ff8fdd46b9eab` |
| `tools/mkbootimg` | `615a1fced5f8e2755642d30357674d3bfa21b85e` |
| `prebuilts/bazel/linux-x86_64` | `7bfbec9e829bbae6816d5f39aba345df76e627c1` |
| `prebuilts/jdk/jdk11` | `649eec4416e2ed6298af49a56876772767a0e5ae` |
| `prebuilts/ndk-r23` | `19ac7e4eded12adb99d4f613490dde6dd0e72664` |
| `external/bazel-skylib` | `f998e5dc13c03f0eae9e373263d3afff0932c738` |
| `build/bazel_common_rules` | `62c496cd1d821948d2f4a7fcf702e54416e5a754` |
| `external/stardoc` | `e83f522ee95419e55d2c5654aa6e0143beeef595` |
| `external/python/absl-py` | `2f199605a9875340569e039657f8b4c72d51b84d` |

17개 커밋은 위 superproject와 일치한다. `common`만 팀의 지정에 맞춰 교체했으며 원래 값은 `48e3cd973485465613da6d71fa17139773546573`이다.

## 공식 XML에서 바꾼 내용

- 전체 18개 프로젝트의 revision을 커밋으로 바꿨다. 프로젝트 이름과 배치 경로는 유지했다.
- remote의 상대 URL `..`을 `https://android.googlesource.com/`로 바꿔 manifest 보관 위치에 의존하지 않게 했다.
- 움직이는 default revision과 superproject 요소를 제외했다. 원래 superproject를 자동 적용하면 지정 common이 다른 커밋으로 바뀔 수 있다.
- 원래의 `clone-depth="1"`을 제외했다. XML 자체는 취득 깊이를 강제하지 않는다. 실제 취득 중 대규모 이력 전송을 중단하고 `repo init --depth=1 --no-clone-bundle`과 누락된 고정 SHA의 직접 얕은 fetch를 사용했다. 이 정책은 프로젝트 revision을 바꾸지 않는다. 최종 이력은 얕음 9개·비얕음 9개로 혼재하며, 새 트리 예시와 실제 재개 이력을 구분해 보존한다.
- `build/kernel`의 linkfile 4개를 유지했다. 각각 `tools/bazel`, `WORKSPACE`, `build/build_test.sh`, `build/config.sh`를 가리킨다.
- 주석 속 `kernel/tests`를 제외했다. 프로젝트를 추가하지 않았다.

## 도구와 호환성 근거

- [기준 common의 설정](https://android.googlesource.com/kernel/common/+/6612ef9d0b09420469e261578372ab3cc9aa9cf1/build.config.constants)은 `CLANG_VERSION=r487747c`를 지정한다.
- [고정 Clang 저장소](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86/+/382db94fa9597402b69e252c36bf9902cc283b82/)에는 해당 디렉터리가 있으며 [AndroidVersion.txt](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86/+/382db94fa9597402b69e252c36bf9902cc283b82/clang-r487747c/AndroidVersion.txt)는 17.0.2라고 기록한다.
- [고정 Kleaf launcher](https://android.googlesource.com/kernel/build/+/120ee136dc3b65275b400d51f7292163bb4cb3cd/kleaf/bazel.py)는 같은 트리의 Bazel과 `prebuilts/jdk/jdk11/linux-x86`을 선택한다. [JDK 메타데이터](https://android.googlesource.com/platform/prebuilts/jdk/jdk11/+/649eec4416e2ed6298af49a56876772767a0e5ae/linux-x86/release)는 11.0.15다.
- [고정 Bazel 저장소](https://android.googlesource.com/platform/prebuilts/bazel/linux-x86_64/+/7bfbec9e829bbae6816d5f39aba345df76e627c1/)는 특정 개발 빌드 바이너리를 가리킨다. 검증하지 않은 정식 버전 번호를 대신 기입하지 않는다.
- [공통 타깃 정의](https://android.googlesource.com/kernel/build/+/120ee136dc3b65275b400d51f7292163bb4cb3cd/kleaf/common_kernels.bzl)와 [컴파일 DB 규칙](https://android.googlesource.com/kernel/build/+/120ee136dc3b65275b400d51f7292163bb4cb3cd/kleaf/impl/kernel_compile_commands.bzl)에서 `kernel_aarch64_compile_commands` 구성을 확인했다.

위 출처는 구성상의 근거다. 이후 이 지정 common과 도구 조합으로 `//common:kernel_aarch64_compile_commands`를 WSL2의 한 PC에서 실제 실행해 종료 코드 0을 확인했다(`run-003`). 유효한 DB 2,873개 항목, 최종 `CONFIG_COMPAT=y`, 커널 이미지·`vmlinux`·모듈 60개 및 모듈 묶음을 확인했다. 실행 명령·시각·종료 코드·자원 표본·파일 경로·SHA-256은 로컬 증거에, 공유 가능한 요약은 [빌드 결과](README.md#첫-기준-후보-빌드의-실제-결과)에 기록했다. 이 타깃의 성공으로 모든 배포 타깃·부팅·실제 커널 AST·독립 재현의 호환성까지 확인한 것은 아니다.

과거 manifest, 커널 수정 13개의 diff, 최종 설정, `resolve_btfids` 실패 로그는 여전히 확보하지 못했다. 이번 깨끗한 소스의 성공으로 과거 실패 원인을 입증하지 않는다. `manifest.xml`은 다운로드 당시와 바이트 단위로 동일하게 보존했으며 첫 주석의 ‘빌드 미검증’은 최초 작성 시점의 기록이다.

## 정적 검사와 실제 검증의 경계

다음 문단들은 2026-10-19 다운로드·첫 빌드 검증 시점의 기록이며, 후속 AST 검증과 구분해 원문을 보존한다.

최초 문서 작성에서는 XML 파싱, 18개 프로젝트의 이름·경로·커밋 대조, remote/default 참조, linkfile 경로의 안전성, 문서와 설정 예시의 일관성만 정적으로 검사했다.

이후 실제 다운로드에서 18개 HEAD 일치·깨끗한 상태, linkfile 4개의 실제 대상, 도구 실행과 주요 실행 파일의 SHA-256을 확인했다. 로컬 `run-001/repositories.json`, `linkfiles.json`, `tool-versions.json`, `tool-hashes.json`, `download-verification.json`에 원본 증거가 있다. Clang 17.0.2, LLD 17.0.2, JDK 11.0.15가 정상 실행됐다. Bazel은 `bazel no_version`을 출력했으며 임의 정식 버전 번호를 붙이지 않았다. Git 커밋 ID와 Git 객체 ID를 실행 파일의 SHA-256으로 취급하지 않는다. 전체 라이브러리 의존성을 모든 호스트에서 검증한 것은 아니다.

기존 환경의 Clang 17.0.2로 통과한 작은 시험은 기존 분석기 기능의 증거다. 2026-10-19 새 트리의 common과 Clang을 지정한 전체 시험도 63개 통과·실패 0·건너뜀 0이었다(`run-002/tests.*`). 버전 문자열이 같다는 이유로 두 도구의 바이너리가 동일하다고 판단하지 않는다. 빌드는 별도 실행인 `run-003`으로 확인했으며 실제 커널 대표·전체 AST, 다른 PC 재현은 아직 확인되지 않았다.

v2 재검증 이전의 후속 검증에서는 기존 분석기 `e86f6e0`과 같은 고정 common·Clang으로 대표 TU 3개(Binder·eventfd·socket)의 AST가 모두 `OK`, 종료 코드 0이었다. 원본은 `run-003/ast-representative-001`의 입력 확인·manifest·실행 검토·출력 해시 자료에 있다. v2 기록기의 실제 커널 적용·전체 AST·다른 PC 재현까지 검증한 것은 아니다. 기존 증거를 새 기록으로 소급 변환하지 않는다.

2026-10-26의 별도 실행은 분석기 `e4b59c7`과 기존 build·고정 Clang으로 대표 3개 모두 `OK`·Clang 종료 코드 0,
복원 `FINISHED`·완료 3개·`OK` 3개를 확인했다. 저널 꼬리 0바이트, manifest `COMMITTED`, 해시 연결 유효이며
stderr 경로를 내용으로 치환하면 기존 AST manifest와 동일했다. 새 로컬 증거 식별자는
`ast-v2-representative-20261026T070213Z-gyde7sm6`이다. [결과와 증거 파일 안내](README.md#2026-10-26-v2-대표-커널-검증-결과)를 따른다.
전체 AST·실제 커널 강제 중단·다른 PC 재현은 여전히 미검증이며 원본 실행 기록은 Git에 포함하지 않는다.
