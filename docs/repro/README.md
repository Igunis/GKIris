# GKI 빌드·Clang AST 재현 준비안

상태(2026-10-26): **단일 PC의 컴파일 DB 타깃 빌드와 대표 TU 3개 AST 성공, 분석기 `e4b59c7`의 v2 기록·복원 검증 확인**.
전체 AST·실제 커널 강제 중단·다른 PC 재현은 이 2026-10-26 기록의 검증 범위 밖이다. 과거 실행과 이번 검증은 아래에서 구분한다.

2026-10-30 후속 작업은 [전체 AST 부분 실행·정식 결합 보고](full-gki-ast-20261030.md)에 분리한다.
실행 전 local-build-v1 증거, 최초 I/O 정체·불완전 실행의 결합 거부와 압축 임시 저장을 이용한 재개를 기록한다.

이 문서는 팀원이 같은 소스·도구 버전을 준비하고 빌드·분석 근거를 남기기 위한 후보 절차다. 2026-10-19에 고정 18개 저장소의 취득·HEAD·깨끗한 상태·도구 실행을 확인했다. 다운로드 증거는 `run-001`, 새 도구 시험과 빌드 기록 보조 프로그램의 중단 증거는 `run-002`, 같은 구성의 빌드 재시도는 `run-003`에 분리한다. 아래 절차와 실제 관찰 기록을 구분하며, 다운로드 성공이 빌드 호환성 확인을 뜻하지 않는다.

## 목적과 현재 증거

기준 커널은 공식 `kernel/common`의 `6612ef9d0b09420469e261578372ab3cc9aa9cf1`이다. 기존 소스 분석용 common과 다른 커널 트리는 보존하고 새 빌드 트리를 만든다.

- manifest는 여러 Git 저장소의 경로와 버전을 지정하는 목록이다. [manifest.xml](manifest.xml)은 18개 프로젝트를 정확한 커밋으로 고정한다.
- Kleaf는 Bazel을 이용하는 Android 커널 빌드 체계다. 도구체인은 Clang·링커·헤더·라이브러리 등을 포함하는 컴파일 도구 묶음이다.
- 컴파일 DB인 `compile_commands.json`은 파일별 컴파일 명령 목록이다. TU(번역 단위)는 C 파일과 포함 헤더를 합친 컴파일 단위이고 AST는 Clang이 읽은 코드의 타입·구조 정보다.
- [manifest-origin.md](manifest-origin.md)에 공식 출처, 프로젝트별 커밋, common 교체 내역과 호환성 한계를 기록했다. 이 자료를 과거 환경 복원의 증거로 사용하지 않는다.

기존 도구의 이전 실행 기록은 63개 통과·실패 0·건너뜀 0이었다. 2026-10-19에는 분석기 `e86f6e06a6429126f32336a4c823829624a712dd`에서 **새 트리의 common과 Clang을 지정해 전체 시험을 실제 실행했고 63개 통과·실패 0·건너뜀 0**을 확인했다(1.823초, 종료 코드 0). `run-002/tests.log`와 `tests.exit.json`에 명령·입력 경로·시각을 기록했다. 작은 AST 시험과 일부 실제 소스 시험이며 전체 커널 빌드·AST 검증의 증거는 아니다.

과거 문서의 로컬 수정 13개, 최종 설정, 대용량 색인, `resolve_btfids` 실패 로그는 확보하지 못했다. 기존 README와 docs의 과거 환경 설명을 현재 PC의 상태로 가정하지 않는다.

2026-10-27에는 기존 TODO의 touch 1번만 별도로 재조사했다. 접근 가능한 프로젝트·증거·Git 이력에서도
과거 원본 로그와 입력을 확보하지 못해 원인은 미확정이다. 문서의 절차를 출발점으로 새 환경을 준비했지만,
그 사실만으로 과거 수정 13개·설정·도구·작업 파일시스템이 같아지지는 않는다.
[검색 범위·현재 성공 증거와의 비교·다음 재현 조건](resolve-btfids-investigation.md)을 따르며 TODO 1번은 미완료로 유지한다.

같은 날 후속 [현재 조건 최소 실험](resolve-btfids-current-experiment.md)에서는 별도 소스 사본·빈 출력에서
`resolve_btfids`와 libbpf·libsubcmd를 새로 빌드하고, 기존/새 바이너리로 ELF 복사본의 BTF ID 119개 처리를 확인했다.
실험용 소스 복사의 x86 헤더 누락은 보완했지만, 과거 실패 원인을 확인하거나 전체 커널을 다시 빌드한 결과는 아니다.

## 경로와 사전 준비

Linux x86_64와 대소문자를 구분하는 파일시스템을 출발점으로 한다. Git·Repo·Bash·Python 3과 호스트 라이브러리의 실행 가능성을 확인한다. 호스트 패키지 전체 목록과 모든 Linux 배포판 지원은 아직 검증하지 않았다. 필요한 패키지가 없으면 설치 전에 별도로 확인한다. Clang·Bazel·JDK와 관련 빌드 도구는 고정 manifest의 저장소를 사용한다.

권장 배치는 다음과 같다. 각 경로는 변경할 수 있으며 `$HOME` 아래를 강제하지 않는다.

```text
선택한 작업 공간/
├── kernel-source-analyzer/       분석기
├── 기존-common/                 기존 소스 분석용 체크아웃, 변경하지 않음
├── 기존-다른-커널/              변경하지 않음
├── gki-kleaf-baseline/           새 소스·도구 트리
├── gki-kleaf-output/             새 빌드 출력·캐시
└── gki-evidence/run-001/         실행별 증거
```

[local.env.example](local.env.example)을 저장소 밖의 개인 설정 파일로 복사하고 경로를 수정한다. 예를 들면 `$HOME/.config/gki-surface/local.env`다. 해당 개인 파일을 Git에 추가하지 않는다. 예시 파일을 읽는 것만으로는 다운로드나 빌드가 시작되지 않는다.

```sh
# Bash에서 각자 수정한 설정 파일을 읽는다. 실제 위치는 변경 가능하다.
source "$HOME/.config/gki-surface/local.env"
```

환경변수의 역할은 다음과 같다.

| 설정 | 사용처 |
|---|---|
| `ANALYZER_ROOT` | 분석기 위치. 실행 디렉터리로부터 추측하지 않고 명시한다. |
| `KLEAF_ROOT` | 기존 트리와 분리한 새 소스·도구 위치 |
| `KLEAF_OUTPUT_ROOT` | Kleaf의 `--output_root`에 전달할 출력 위치 |
| `EVIDENCE_ROOT` | 실행별 새 로그·설정·결과 위치 |
| `GKI_COMMON_ROOT` | 실제 소스 테스트 입력. 이번 실행에서는 새 트리의 common |
| `GKI_TEST_CLANG` | 테스트용 Clang. 실제 CLI에는 `--compiler`로 따로 전달 |

분석기 CLI는 `GKI_COMMON_ROOT`를 자동으로 `--source`에 대입하지 않으며 `GKI_TEST_CLANG`도 자동 사용하지 않는다. 이후 예시처럼 명시적으로 전달한다.

다음은 최초 다운로드 전에 실행할 경로 검사 예시다. 기존 트리를 덮어쓰지 않도록 새 경로는 아직 존재하지 않아야 한다. 재개 작업에서는 아래 검사를 우회하지 말고 기존 실행의 상태와 기록을 먼저 확인한다.

```sh
python3 - <<'PY'
import os
from pathlib import Path

keys = ('ANALYZER_ROOT', 'KLEAF_ROOT', 'KLEAF_OUTPUT_ROOT', 'EVIDENCE_ROOT')
paths = {}
for key in keys:
    value = os.environ.get(key)
    if not value or not Path(value).is_absolute():
        raise SystemExit(f'{key}: 비어 있거나 절대경로가 아닙니다.')
    paths[key] = Path(value).resolve()
for key in keys[1:]:
    path = paths[key]
    if any(c.isspace() for c in str(path)):
        raise SystemExit(f'{key}: 이번 Kleaf 후보는 공백 없는 경로를 사용하세요.')
    if path.exists():
        raise SystemExit(f'{key}: 기존 경로입니다. 먼저 내용을 점검하세요.')
for i, key in enumerate(keys):
    for other in keys[i + 1:]:
        a, b = paths[key], paths[other]
        if a == b or a in b.parents or b in a.parents:
            raise SystemExit(f'{key}와 {other}: 서로 포함되지 않는 경로를 선택하세요.')
root = paths['ANALYZER_ROOT']
if not (root / 'docs/repro/manifest.xml').is_file():
    raise SystemExit('분석기 경로 또는 재현 자료가 없습니다.')
if Path(os.environ.get('GKI_COMMON_ROOT', '')).resolve() != paths['KLEAF_ROOT'] / 'common':
    raise SystemExit('GKI_COMMON_ROOT를 새 빌드 트리의 common으로 지정하세요.')
print('최초 준비용 경로 검사 통과. 다운로드·빌드는 아직 실행하지 않았습니다.')
PY
```

쉘 인자는 모두 따옴표로 감싼다. 다만 조사한 Kleaf의 DB 생성 스크립트 자체에는 따옴표 없는 경로 처리가 있어, 빌드 트리·출력·증거 경로의 공백을 사전에 거부한다. 인자를 따옴표로 감쌌다는 이유만으로 상위 도구 전체의 공백 경로 지원을 보장하지 않는다.

## 1. 소스·도구를 받고 실제 커밋 확인

입력: 이 분석기 버전, 고정 manifest, 새 경로, 실행 가능한 Repo. 아래는 새 트리용 절차이며 실제 취득 과정의 중단·재개 차이는 다음 절에 기록한다. manifest 선택이 실패하면 동기화를 진행하지 않는다.

작업 디렉터리를 새 트리로 바꾸고 공식 manifest의 고정 커밋으로 초기화한다. 이어서 이 저장소의 완전 고정 manifest를 별도 이름으로 선택한다. **두 번째 초기화와 manifest 대조 전에 `repo sync`를 실행하지 않는다.**

```sh
mkdir -p -- "$KLEAF_ROOT" "$KLEAF_OUTPUT_ROOT" "$EVIDENCE_ROOT"
cd -- "$KLEAF_ROOT"
repo init -u https://android.googlesource.com/kernel/manifest \
  -b 044de8a1852fcf7cba788c633baf538e440f4f82 --no-use-superproject \
  --depth=1 --no-clone-bundle
cp -- "$ANALYZER_ROOT/docs/repro/manifest.xml" .repo/manifests/touch-candidate.xml
repo init -b 044de8a1852fcf7cba788c633baf538e440f4f82 \
  -m touch-candidate.xml --no-use-superproject --depth=1 --no-clone-bundle
repo manifest -o "$EVIDENCE_ROOT/requested-manifest.xml"
```

Repo가 내보낸 목록과 팀 manifest의 프로젝트 이름·경로·커밋, remote의 실제 공식 URL, linkfile 4개가 같은지 다음 예시로 확인한다. 원래 superproject가 활성화되지 않았는지도 확인한다. 이 검사가 실패하면 동기화하지 않는다.

```sh
python3 - "$ANALYZER_ROOT/docs/repro/manifest.xml" "$EVIDENCE_ROOT/requested-manifest.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET

def signature(path):
    root = ET.parse(path).getroot()
    if root.findall('superproject') or root.findall('include'):
        raise SystemExit('내보낸 manifest에 미해결 include 또는 superproject가 있습니다.')
    default = root.find('default')
    default_remote = default.get('remote') if default is not None else None
    remotes = {r.get('name'): r.get('fetch') for r in root.findall('remote')}
    rows = []
    for p in root.findall('project'):
        remote = remotes[p.get('remote', default_remote)]
        if remote != 'https://android.googlesource.com/':
            raise SystemExit('예상한 공식 remote가 아닙니다.')
        links = tuple(sorted((x.get('src'), x.get('dest')) for x in p.findall('linkfile')))
        rows.append((p.get('name'), p.get('path', p.get('name')), p.get('revision'), remote, links))
    if len(rows) != 18:
        raise SystemExit('예상 프로젝트 수는 18개입니다.')
    return sorted(rows)

if signature(sys.argv[1]) != signature(sys.argv[2]):
    raise SystemExit('팀 manifest와 실제 적용 목록이 다릅니다. 동기화하지 마세요.')
print('18개 프로젝트·공식 remote·linkfile 일치 확인 완료')
PY
```

대조 후에만 동기화한다. 전용 도구체인 저장소 전체를 받고 실행 파일 하나만 복사하지 않는다.

```sh
repo sync -j4 -c --no-tags --no-clone-bundle --optimized-fetch
repo manifest -r -o "$EVIDENCE_ROOT/resolved-manifest.xml"
```

다운로드 후 다음 예시로 18개 프로젝트의 실제 커밋과 추적·미추적 변경을 확인한다. 고정 커밋의 취득 실패, 예상 밖 변경, 경로 누락은 성공으로 처리하지 않는다.

```sh
python3 - "$ANALYZER_ROOT/docs/repro/manifest.xml" "$KLEAF_ROOT" <<'PY'
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

projects = ET.parse(sys.argv[1]).getroot().findall('project')
if len(projects) != 18:
    raise SystemExit('예상 프로젝트 수는 18개입니다.')
for project in projects:
    path = Path(sys.argv[2]) / project.attrib['path']
    prefix = ['git', '--no-optional-locks', '-C', str(path)]
    head = subprocess.check_output(prefix + ['rev-parse', 'HEAD'], text=True).strip()
    status = subprocess.check_output(prefix + ['status', '--porcelain=v1'], text=True)
    if head != project.attrib['revision'] or status:
        raise SystemExit(f"커밋 또는 작업 상태 불일치: {project.attrib['path']}")
print('18개 프로젝트의 커밋 일치·작업 상태 확인 완료')
PY
```

공식 manifest 저장소에 추가한 `touch-candidate.xml`은 bootstrap용 로컬 파일이다. 원래 manifest를 수정하거나 공식 저장소로 제출하지 않는다. 요청 manifest·resolved manifest·Repo 버전·다운로드 로그와 종료 상태를 증거 디렉터리에 보관한다. 향후 재준비도 움직이는 브랜치 대신 이 자료를 사용한다.

### 실제 취득 기록과 얕은 이력

2026-10-19의 실제 취득은 다음 순서였다. 이 기록은 이미 받은 저장소를 삭제하고 재시도하라는 안내가 아니다.

1. 처음에는 위 고정 manifest 커밋으로 `repo init`하고 공유 XML을 선택한 뒤 18개 프로젝트·remote·linkfile을 대조했다. 이 첫 초기화에는 `--depth=1 --no-clone-bundle`을 지정하지 않았다.
2. `repo sync -j4`가 큰 clone bundle(여러 Git 객체를 묶은 파일)을 받기 시작했다. Clang bundle의 원격 Content-Length는 69,744,825,286바이트였다. 다운로드를 중단했으며 종료 코드 **130**과 전체 로그를 `run-001/04-repo-sync.*`에 보존했다.
3. 같은 manifest로 `repo init ... --depth=1 --no-clone-bundle`을 실행하고 다시 대조한 뒤 `repo sync -j4 -c --no-tags --no-clone-bundle`을 실행했다. 이미 초기화된 비얕은 저장소에서는 Repo가 depth를 적용하지 않는 경로가 있어 이력 전송이 계속됐다. 이 시도도 종료 코드 **130**, `09-repo-sync-pinned.*`로 보존했다.
4. 각 프로젝트에서 `git --git-dir=".../.repo/projects/프로젝트경로.git" cat-file -e "고정SHA^{commit}"`로 객체 존재를 확인했다. 15개는 이미 취득됐고, 빠진 `common`, `prebuilts/build-tools`, `prebuilts/clang/host/linux-x86`만 같은 Git 디렉터리에서 `git fetch --depth=1 --no-tags aosp "고정SHA"`로 받았다. 모두 종료 코드 0이었다(`11-fetch-*.log`, `*.exit.json`).
5. `repo sync -j4 -c --no-tags --no-clone-bundle --optimized-fetch`로 체크아웃을 완료했다(종료 코드 0, `12-repo-sync-checkout.*`). `repo manifest -r` 결과와 공유 XML의 18개 커밋이 같고 작업 상태가 깨끗함을 확인했다. manifest 커밋은 바꾸지 않았다.

Repo 런처는 2.17, 실제 사용한 Repo는 2.69, Repo 코드 커밋은 `a0bc2b14a30bef631b91a2ca37c5254d9af44718`이었다. 원본 증거는 `run-001`의 정책 JSON·로그·종료 코드·요청/해석 manifest·`repositories.json`이다. 중단된 `clone.bundle.tmp` 4개, 합계 5,376,917,504바이트도 그대로 보존했다. 다운로드 직후 트리의 할당 디스크는 22,681,645,056바이트(약 21.12 GiB, 중단 파일 포함)였다. 네트워크 전송량을 측정한 수치는 아니다.

새 트리용 예시는 처음부터 얕은 취득·bundle 비사용을 지정한다. 기존 트리에 나중에 depth를 추가했다고 모든 저장소가 얕아지는 것은 아니다. 고정 객체 취득이 실패하면 로그·객체 존재·Repo 동작을 먼저 조사하며 전체 이력 다운로드로 자동 전환하지 않는다.

첫 빌드 직전 `run-002/repositories-before.json`에서 9개는 얕고 9개는 비얕은 상태였다. 비얕다는 것은 shallow 경계가 없다는 뜻이며 모든 원격 ref를 받았다는 뜻은 아니다.

| 이력 상태 | 프로젝트 경로 |
|---|---|
| 얕음 | `common`, `prebuilts/kernel-build-tools`, `prebuilts/build-tools`, `prebuilts/clang-tools`, `prebuilts/clang/host/linux-x86`, `prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8`, `prebuilts/jdk/jdk11`, `tools/mkbootimg`, `prebuilts/ndk-r23` |
| 비얕음 | `build/kernel`, `common-modules/virtual-device`, `common-modules/wonder`, `kernel/configs`, `build/bazel_common_rules`, `external/bazel-skylib`, `external/python/absl-py`, `prebuilts/bazel/linux-x86_64`, `external/stardoc` |

common의 `git rev-list --count HEAD`는 **1**이었다. `git describe`와 `git describe --exact-match`는 태그 이름을 찾지 못해 종료 코드 128이었다. 같은 소스 트리 파일은 취득됐지만 태그·조상 이력에 의존하는 버전 문자열은 전체 이력 환경과 달라질 수 있다.

고정 common의 `scripts/setlocalversion`을 Kleaf의 읽기용 가짜 출력 디렉터리(`build/kernel/kleaf/workspace_status_dir`)에서 실행한 결과는 **`-g6612ef9d0b09`**, 종료 코드 0이었다(`run-002/shallow-version-probes.json`). 태그 기반 거리 부분을 생략하는 코드 경로가 있으므로 `git describe` 실패만으로 빌드 실패라고 단정하지 않는다. `--save-scmversion`은 사용하지 않았다.

고정 Kleaf의 `impl/stamp.bzl`은 기본 비 stamp 구성에서 `-maybe-dirty`와 `SOURCE_DATE_EPOCH=0`을 사용하며, `workspace_status_common.sh`가 병렬도 등 상태를 제공한다. `--config=stamp`를 사용하면 Git 메타데이터를 버전 문자열에 반영하는 별도 경로가 적용된다. 이번에는 stamp·기능·최적화 설정을 추가하지 않았다. 실제 성공한 출력의 릴리스는 `6.1.177-android14-11-maybe-dirty`였다. 이 접미사는 소스 변경을 관찰한 결과가 아니라 기본 비 stamp 동작이다. 18개 저장소는 빌드 후에도 깨끗했다. 전체 이력을 추가 취득하지 않았으며 다른 이력·stamp 구성과의 바이트 단위 재현성은 검증하지 않았다.

도구 버전과 실제 파일의 SHA-256도 다운로드 후 측정한다. SHA-256은 파일 내용의 지문이다. 아래 출력은 로컬 증거로 보관하며 개인 경로를 그대로 공유하지 않는다.

```sh
"$GKI_TEST_CLANG" --version
"$CLANG_ROOT/bin/ld.lld" --version
"$KLEAF_ROOT/prebuilts/bazel/linux-x86_64/bazel" --version
"$KLEAF_ROOT/prebuilts/jdk/jdk11/linux-x86/bin/java" -version
sha256sum "$CLANG_ROOT/bin/clang" "$CLANG_ROOT/bin/ld.lld" \
  "$CLANG_ROOT/bin/llvm-ar" "$CLANG_ROOT/bin/llvm-nm" \
  "$KLEAF_ROOT/prebuilts/bazel/linux-x86_64/bazel" \
  "$KLEAF_ROOT/prebuilts/jdk/jdk11/linux-x86/bin/java"
```

커밋·깨끗한 상태와 함께 심볼릭 링크의 실제 대상, 도구체인 메타데이터, 라이브러리·내장 헤더의 존재를 확인한다. 버전 이름이 같아도 같은 바이너리로 단정하지 않는다. 이 자료에는 측정하지 않은 실행 파일 해시를 기입하지 않았다.

분석기 환경이 없는 팀원은 프로젝트 루트의 설치 안내에 따라 별도 `.venv`를 준비한다. 시스템 Python 대신 그 환경을 사용하고 Python·pip·의존성 버전과 분석기 커밋을 기록한다. 이 문서 작성 중에는 설치하지 않았다.

## 2~3. 대표 빌드와 컴파일 DB 생성

작업 디렉터리: `$KLEAF_ROOT`. 컴파일 DB 타깃은 내부 설정 전환을 적용해 커널 타깃을 빌드한다. 따라서 최초 기준은 아래 한 번의 실행에서 시작한다. 일반 배포 빌드와 이 결과를 자동으로 같은 구성이라고 취급하지 않는다.

실행마다 개인 설정의 `EVIDENCE_ROOT`를 새 디렉터리로 바꾼다. 예를 들어 다운로드에 `run-001`을 썼다면 첫 빌드는 다른 이름을 선택하며 기존 로그를 덮어쓰지 않는다. 아래 명령은 예시이고 실제 실행에서는 GNU `time -v`와 약 20초 간격의 자원 표본도 별도로 기록했다.

```sh
cd -- "$KLEAF_ROOT"
build_cmd=(tools/bazel "--output_root=$KLEAF_OUTPUT_ROOT" run
  --jobs=2 --make_jobs=2 --preserve_kbuild_output
  //common:kernel_aarch64_compile_commands -- "$EVIDENCE_ROOT/compile_commands.json")
printf '%q ' "${build_cmd[@]}" > "$EVIDENCE_ROOT/build.command.local.txt"
printf '\n' >> "$EVIDENCE_ROOT/build.command.local.txt"
if "${build_cmd[@]}" > "$EVIDENCE_ROOT/build.log" 2>&1; then
  build_status=0
else
  build_status=$?
fi
printf '%s\n' "$build_status" > "$EVIDENCE_ROOT/build.exit.txt"
test "$build_status" -eq 0
```

명령 배열은 경로를 한 인자로 유지한다. 로그를 저장하는 명령의 성공이 아니라 실제 Bazel 종료 코드를 기록한다. 실패하면 다음 단계로 진행하지 않는다.

성공 기준: 종료 코드 0, 비어 있지 않은 유효한 DB, 실제 타깃·도구·설정의 기록, 커널과 모듈 출력의 존재 확인. DB 생성 성공만으로 모든 배포 이미지·부가 산출물까지 완성됐다고 판단하지 않는다. 배포 묶음이 필요하면 `//common:kernel_aarch64_dist`를 별도로 검토하되 DB 빌드와 같은 구성·산출물이라는 증거 없이 섞지 않는다.

`--jobs=2`는 Bazel 작업 수이고 `--make_jobs=2`는 이 고정 wrapper가 `KLEAF_MAKE_JOBS=2`로 전달하는 내부 make 병렬도다. `workspace_status_common.sh`의 `MAKE_JOBS`를 `impl/kernel_env.bzl`이 읽어 `MAKEFLAGS`에 `-j2`를 추가한다. 생략 시 내부 make는 `nproc`를 사용한다(이번 PC는 논리 CPU 16개). 두 옵션 모두 메모리 상한은 아니다. 기본 최적화 설정을 기록하고 `--config=fast`나 LTO 변경을 몰래 적용하지 않는다. LTO는 여러 컴파일 결과를 연결할 때 수행하는 최적화다.

실패 시 전체 로그, 종료 코드, 실패 action과 하위 명령, 메모리·디스크 상태를 조사한다. 새 환경에서 `resolve_btfids` 실패가 재현되지 않을 수도 있다. 성공해도 과거 실패 원인을 입증한 것은 아니다.

### 첫 실행의 기록 보조 프로그램 중단

`run-002`에서는 타깃 분석 후 도구·빌드 환경 준비 중에 용량 측정용 `du`가 Bazel의 접근 차단 디렉터리 `sandbox/inaccessibleHelperDir`에서 실패했다. 이를 필수 작업처럼 취급한 보조 Python 프로그램의 예외로 실행 세션이 끝났다. 보조 프로그램 종료 코드는 1이며 **실제 Bazel 종료 코드는 확보하지 못했다**. 커널 컴파일 오류를 관찰한 것으로 해석하지 않는다. `build.log`, `build.command.json`, 부분 자원 표본, 비어 있는 `build.time.txt`, `build-monitor-failure.json`을 그대로 보존했다.

측정에서 해당 디렉터리를 제외하고 선택적 측정 오류를 기록하면서 빌드를 계속 기다리도록 보조 프로그램만 수정했다. 소스·도구·타깃·최적화·병렬도는 바꾸지 않고, `run-003`에 새 증거를 남기며 기존 출력 캐시를 재사용한다. `run-003/tests.*`는 `run-002`의 성공 기록 사본이며 재실행 결과가 아니다(`test-evidence-origin.json`). 실제 `volatile-status.txt`에서 `MAKE_JOBS 2`도 확인했다. GNU time의 최대 RSS는 백그라운드 Bazel 서버를 포함한 전체 합계와 다를 수 있다. 추가 RSS 표본은 Bazel 서버·자식 프로세스를 합산하지만 공유 메모리 중복과 표본 간 최고치 누락이 있어 한계를 함께 기록한다.

### 첫 기준 후보 빌드의 실제 결과

2026-10-19, WSL2 Linux x86_64에서 `run-003`의 실제 종료 코드는 **0**이었다. 시작은 한국 시각 **14:13:49**, 종료는 **14:29:01**(원본 JSON은 UTC)이며 약 **15분 11초**가 걸렸다. `build.log`에는 Bazel 명령의 표준출력·표준오류 전체를 보관했다. 성공한 하위 action의 모든 컴파일 출력을 verbose로 출력한 로그라는 뜻은 아니다. `build.command.json`, `build.exit.json`, `build.time.txt`, `resources.samples.jsonl`, `result-summary.json`도 보존했다.

| 검사 | 실제 관찰 |
|---|---|
| 전체 Python 시험 | 새 common·Clang으로 63 통과, 실패 0, 건너뜀 0. 실행 원본은 `run-002` |
| 컴파일 DB | 유효한 JSON 배열, 2,873개 명령·서로 다른 소스 2,873개, 항목 형식 오류 0 |
| DB 경로 | 존재하지 않는 작업 디렉터리 0, 소스 파일 0 |
| 최종 설정 | 보존된 커널 action의 `kbuild_output/.config`에서 `CONFIG_COMPAT=y`, `CONFIG_LTO_NONE=y` 확인. `--lto`를 추가하지 않은 기본 구성 |
| 커널 출력 | `vmlinux`, `System.map`, `Image`, `Image.gz`, `Image.lz4` 등 확인 |
| 모듈 | `kbuild_output`의 ELF `.ko` 60개와 `modules_staging_dir.tar.gz` 안의 `.ko` 60개 확인 |
| 보존 자료 | 전체 `kbuild_output`, 생성 헤더, `.cmd` 6,995개. `include/generated` 아래 `.h` 13개를 확인했으며 전체 아키텍처별 헤더 수를 뜻하지 않음 |
| response file 조사 | `*.rsp` 0개, DB에서 `@`로 시작하는 인자 0개. 다른 이름의 링커·빌드 response file까지 없다는 보장은 아님 |
| 소스·도구 상태 | 18개 HEAD가 manifest와 일치하고 빌드 후에도 모두 깨끗함 |
| 자원 표본 | 약 20초 간격. Bazel 서버·자식 RSS 합계의 최대 표본 약 1.50 GiB, 출력·캐시 할당 용량의 최대 표본 약 3.76 GiB, 시스템 가용 메모리 최저 표본 약 11.70 GiB |

GNU time의 최대 RSS는 15,488 KiB로 기록됐지만, 별도로 실행되는 Bazel 서버와 커널 컴파일 작업 전체의 메모리 최고치로 사용할 수 없다. 위 RSS 합산 표본도 공유 페이지를 중복 계산하거나 표본 사이 최고치를 놓칠 수 있다. 출력 용량에는 앞선 중단 실행에서 재사용한 캐시가 포함된다.

같은 실행의 파일 위치는 다음과 같이 연결된다. 아래 Bazel 설정 디렉터리는 이번 관찰값이며 다른 PC에서 경로를 하드코딩하지 않는다. 실제 절대경로는 로컬 `artifacts-and-evidence-hashes.json`에 기록했다.

- DB: 해당 실행의 `$EVIDENCE_ROOT/compile_commands.json`.
- 커널 출력: Bazel execroot 기준 `bazel-out/k8-fastbuild-ST-4f6e0eda36fc/bin/common/kernel_aarch64/`.
- 최종 설정: 위 출력의 `kbuild_output/.config`. 사본은 `$EVIDENCE_ROOT/final.config`.
- 커널·모듈 묶음: 위 출력의 `vmlinux`, `Image*`, `modules_staging_dir.tar.gz`.
- 모듈별 경로·해시와 아카이브 목록: `$EVIDENCE_ROOT/verification-details.json`.

다음 SHA-256은 **이번 PC에서 실제 측정한 결과**다. DB에는 절대경로가 있으므로 다른 PC의 DB 해시가 같을 것으로 기대하지 않는다. 아래 표는 다른 환경의 예상값이 아니며 독립 재현을 입증하지 않는다.

| 파일 | SHA-256 |
|---|---|
| `compile_commands.json` | `385ae63e4badeca5c1541982e2d14b0fa6154a834571f7805d45fc545b689c00` |
| 최종 `.config` | `78d2cbfe7f00fbd663f0096682b6c46a26f367b143da3c330ff85d25d4cc9528` |
| `vmlinux` | `e9b14175b7d5b5599c0461a0c17a6425fa88b9a91cdd0d2f1f16cfabb878cf42` |
| `Image` | `9fe63ba08a7a2389672cf289557b748203f654b09326516d4e30eb02e5000ba3` |
| `modules_staging_dir.tar.gz` | `f47d6a30de9ccdf21dcc477f6ef04a458faf1837cffe3a8133e5756969cae881` |

**이번 결과는 이 컴파일 DB 타깃과 한 PC의 빌드 성공**을 확인한 것이다. 모든 배포 타깃·이미지의 생성, 부팅, 실제 커널 대표·전체 AST, 다른 PC 재현을 확인한 것이 아니다. 과거 `resolve_btfids` 실패도 이번 실행에서는 관찰되지 않았지만 과거 원인을 밝혀낸 것은 아니다.

`manifest.xml`과 `local.env.example`은 다운로드 당시 파일 그대로 보존했다. 이 원본들의 ‘빌드 미검증’ 주석은 최초 작성 시점의 상태이며 최신 실행 상태는 본 절을 따른다. 프로젝트 커밋이나 개인 설정을 새 빌드 결과에 맞춰 임의로 변경하지 않았다.

## 4. 같은 빌드의 설정·헤더·산출물 보존

`--preserve_kbuild_output`은 빌드 출력 디렉터리 내용을 보존하는 옵션이다. 컴파일 DB 타깃은 설정 전환을 사용하므로 일반 `bazel-bin` 경로만 추측하지 말고 다음 조회와 실제 DB 경로를 대조한다.

```sh
tools/bazel --output_root="$KLEAF_OUTPUT_ROOT" cquery \
  --preserve_kbuild_output \
  'deps(//common:kernel_aarch64_compile_commands)' --output=files
```

보존 출력의 실제 `kbuild_output/.config`, 생성 헤더·C 파일, `.cmd`와 존재하는 response file, `vmlinux`, 모듈 또는 모듈 아카이브를 확인한다. response file은 긴 옵션을 `@파일명`으로 전달하는 파일이다. DB용 수집 규칙은 주로 C·헤더를 복사하므로 이것만으로 설정·모든 response file까지 보존됐다고 보지 않는다. 출력 경로·action 관계와 해시를 기록하고 캐시를 정리하기 전에 필요한 증거를 확보한다.

실제 확인한 경로를 개인 환경에 지정한 뒤 다음을 실행한다. `FINAL_CONFIG`와 `VMLINUX`은 빈 파일이나 다른 실행의 파일로 대신하지 않는다. 필요한 모듈 파일·아카이브는 `--artifact`로 추가할 수 있다.

```sh
"$ANALYZER_ROOT/.venv/bin/gki-surface" build-import \
  --source "$GKI_COMMON_ROOT" --config "$FINAL_CONFIG" \
  --compdb "$EVIDENCE_ROOT/compile_commands.json" \
  --artifact "$VMLINUX" --output "$EVIDENCE_ROOT/build.json"
```

성공 기준: DB와 최종 설정·산출물의 출처가 같은 구성의 빌드로 연결된다. 현재 `ARTIFACTS_PROVIDED`는 파일 제공 여부이지 동일 빌드 출처나 심볼별 최종 링크 검증 완료라는 뜻이 아니다. syscall의 weak alias(다른 정의로 대체 가능한 약한 별칭)와 최종 링크(컴파일 결과를 합치는 과정) 확인은 별도 미완료 범위다.

## 5. 새 Clang 시험과 대표 TU의 AST 확인

실행 위치와 관계없이 분석기·소스·Clang 경로를 전달한다. 기존 다른 커널의 Clang에 의존하지 않는다.

AST 실행은 공용 manifest와 별도로 버전 2의 `run-input.json`, `run-events.jsonl`,
작은 `run-record.json`을 자동 생성한다. 입력은 한 번 저장하고 진행은 추가 기록한다. 기록 시점,
중단 시 기록 파일과 manifest의 해시 대조, 기존 출력 재사용의 한계는 [실행 기록 안내](ast-run-record.md)를 따른다.
실행 기록 자체는 자동 재개 기능이 아니다. 완전히 종료된 부분 실행의 결합은 별도 `ast-merge`를 사용한다.

```sh
"$ANALYZER_ROOT/.venv/bin/python" -m unittest discover \
  -s "$ANALYZER_ROOT/tests" -v
"$ANALYZER_ROOT/.venv/bin/gki-surface" ast \
  --build "$EVIDENCE_ROOT/build.json" --compiler "$GKI_TEST_CLANG" \
  --file drivers/android/binder.c --file fs/eventfd.c --file net/socket.c \
  --output-dir "$EVIDENCE_ROOT/ast-representative"
```

테스트 환경변수는 개인 설정에서 export되어 있어야 한다. 성공 기준은 새 도구로 실행한 테스트의 실제 통과·실패·건너뜀 수 기록, 대표 TU의 명령 존재와 `OK`, 기대한 타입·필드 연결의 수동 확인이다. `OK`만으로 실제 등록·접근·실행 성공을 확정하지 않는다.

실패 시 실행 디렉터리·생성 헤더·명령 옵션·stderr를 확인한다. 현재 분석기는 `@response-file`을 거부한다. 이 경우 미지원으로 기록하고 자동으로 임의 전개하지 않는다. 원시 AST는 요약 성공 후 삭제되며 요약과 stderr를 보존한다.

### 2026-10-26 v2 대표 커널 검증 결과

분석기 `e4b59c79e7e689af869ea880b50cb95c0b4de701`에서 기존 `run-003/build-import-001/build.json`과
고정 Clang 17.0.2를 사용해 대표 TU 3개만 새 디렉터리에서 실행했다. 재빌드·다운로드·전체 AST·강제 중단 실험은 하지 않았다.
이는 기존 분석기 `e86f6e0`의 대표 실행을 새 형식으로 소급 변환한 결과가 아니라, 현재 v2 기록기로 실제 재실행한 증거다.

| 확인 항목 | 이번 실행 결과 |
|---|---|
| 대상과 결과 | `drivers/android/binder.c`, `fs/eventfd.c`, `net/socket.c`의 선택 명령 3개와 결과 3개가 ID·파일·원본 순서대로 대응 |
| AST·종료 코드 | 모두 `OK`, 각 Clang 종료 코드 0, CLI 종료 코드 0 |
| 읽기 전용 복원 | `recover_run()`의 상태 `FINISHED`, 완료 3개·`OK` 3개 |
| 기록 연결 | 저널 꼬리 0바이트, manifest `COMMITTED`, 입력·저널·manifest 및 읽은 build 바이트의 해시 연결 유효 |
| 기존 AST와 비교 | stderr 경로 대신 실제 내용을 비교하면 manifest 전체 동일. facts·함수 요약과 주요 타입·필드 연결 동일 |
| 보존 검사 | 기존 증거 106개 파일, 확인한 생성 헤더 59개, 입력·도구 바이너리·분석기 추적 파일의 실행 전후 해시 동일 |

주요 연결은 `binder_fops.unlocked_ioctl → binder_ioctl`, `eventfd_fops.read_iter → eventfd_read`,
`socket_file_ops.unlocked_ioctl → sock_ioctl`로 유지됐다. v2 기록의 실행 ID·시각과 새 stderr 경로는 실행별 정보다.
비교에서는 stderr 경로만 내용으로 치환했으며 다른 manifest 필드는 제외하지 않았다.

실행 전에 build·설정·DB·대상 소스의 해시, 작업 디렉터리, 생성 헤더와 도구 접근성을 확인했다.
Binder의 출력 쪽 헤더 검색 디렉터리 한 곳은 없었지만 소스 쪽 경로는 존재했고 이전 성공 명령에도 같은 옵션이 있었다.
`preflight.json`의 관찰과 `preflight-assessment.json`의 판정을 함께 보존했으며, 입력·인자·경로를 변경하지 않고 성공했다.

로컬 증거 디렉터리 식별자는 `ast-v2-representative-20261026T070213Z-gyde7sm6`이다.
이번 작업 공간에서는 분석기 아래 Git 제외 경로인 `output/`에 보관했다. 다른 PC의 개인 절대경로로 고정하지 않는다.

| 필요한 파일 | 확인할 내용 |
|---|---|
| `preflight.json`, `preflight-assessment.json` | 분석기 HEAD, 입력·생성 헤더·도구 증거와 실행 전 판정 |
| `command.json`, `cli.exit.json`, `cli.stdout.log`, `cli.stderr.log` | 실제 명령·시각·종료 코드·실행 로그 |
| `run-input.json`, `run-events.jsonl`, `run-record.json`, `manifest.json` | v2 입력·진행·요약과 AST 결과 |
| `recovery-result.json`, `verification.json` | 복원 결과와 명령 대응·해시 연결·보존 검사 |
| `comparison.json`, `output-hashes.json` | 기존 결과와의 비교 및 증거 파일 해시 목록 |

위 원본 실행 기록·대용량 결과는 로컬 증거이며 Git에 포함하지 않는다. 이 문서는 공유용 요약이다.
이번 결과는 대표 3개에 대한 정상 실행·기록·복원 검증이다. 전체 AST, 실제 커널 강제 중단 후 복원,
다른 PC 재현, 최종 링크·실제 기기의 등록·접근 성공까지 확인한 것은 아니다. 전체 시험을 이번에 재실행한 결과도 아니다.

## 6. 전체 명령 처리와 누락 집계

대표 TU 문제를 확인한 뒤 `--file` 없이 실행한다.

```sh
"$ANALYZER_ROOT/.venv/bin/gki-surface" ast \
  --build "$EVIDENCE_ROOT/build.json" --compiler "$GKI_TEST_CLANG" \
  --output-dir "$EVIDENCE_ROOT/ast-all"
```

원본 DB 항목 수, 가져온 명령 수, 가져오기 진단, AST 대상 수, `OK`·`COMPILER_ERROR`·`AST_ERROR`·미처리 수를 대조한다. 파일 하나에 명령이 여러 개일 수 있으므로 파일 수와 명령 수를 혼동하지 않는다. 원본 순번과 실제 명령을 함께 보관한다. 중단 시 저장된 manifest와 원본 목록을 비교해 미처리를 찾는다. 일부 오류를 숨기거나 원본 DB를 덮어써 성공률을 높이지 않는다.

### 부분 실행을 정식 결합할 때

완전히 종료된 부분 실행만 원본 build 전체에 맞춰 검사·결합한다. 묶음별 Analyzer 결과를 붙이지 않는다.
AST를 실행하기 전에 [출처 계약](ast-run-record.md#출처-증거의-형식과-내용-검사)에 맞는 build·run 증거를 준비하고,
run 증거를 각 `ast --evidence`에 연결해야 한다. 결합 시점에 새 증거를 만들어 과거 관찰을 대신할 수 없다.
강제 포함 헤더(`-include`·`-imacros`)는 실행 전 실제 경로·해시와 경로 해석 증거가 필요하다.
결합 시점의 현재 파일만 확인해 과거 입력으로 승인하지 않는다. 상대 경로는 임의로 검색 순서를
추측하지 않고, 실행 전에 보존한 Clang `-E -dI` 전처리 기록으로 실제 선택을 입증해야 한다.
전처리 기록의 첫 소스 표시와 준비 영역 후 주 소스 복귀 표시도 작업 디렉터리 기준 실제 TU와
정확히 일치해야 한다. 다른 소스의 기록이나 표시가 없는 기록은 거부한다.
실제 AST 명령에 남은 `-Wp,`·`-Xpreprocessor`·`-Xarch_`·`-Xclang`·`-Xopenmp-target` 전달 형식은
해석하지 않고 거부한다. 결합 중 Clang을 새로 실행해 과거 입력 증거를 대신하지 않는다.

```sh
"$ANALYZER_ROOT/.venv/bin/gki-surface" ast-merge \
  --build "$EVIDENCE_ROOT/build.json" \
  --run "$AST_PART_A" --run "$AST_PART_B" \
  --provenance "$MERGE_PROVENANCE" \
  --output-dir "$NEW_MERGED_OUTPUT"
```

원본 build 전체 명령이 정확히 한 번씩 있어야 한다. 누락·중복·ID 충돌·고아 근거·출처 불일치나 불완전 실행은 거부한다.
정상 결합은 원본 순서의 공용 `manifest.json`과 명령 대응·출처·상태 집계·검사 범위를 담은 `merge-report.json`을 만든다.
기록이 완전한 컴파일/AST 오류는 지우지 않는다. CLI 종료 코드 0은 모든 build 명령 `OK`, 1은 유효한 결합에 오류 명령 포함,
2는 검증 또는 출력 실패다. 결합 성공과 전체 AST 성공은 서로 다르다.

현재 build는 수집 2,867개와 원본 DB에서 제외된 생성 C 파일 6개를 계속 구분한다.
2,867개가 모두 성공해도 원본 DB 2,873개 전체 성공으로 표시하지 않는다. 기존 대표 3개만 전체 build에 제공하면 누락으로 거부한다.
대표 v2 실행의 과거 preflight는 새 출처 형식으로 소급 작성하지 않으며 기존 실행의 검증 범위를 유지한다.

큰 근거 배열·명령 대응·정렬 인덱스는 순차로 읽어 임시 SQLite에 저장한다. 단일 JSON 레코드·파서·설정·실행별 도구/루트 목록과 SQLite 캐시의 메모리 비용은 남는다.
후속 Analyzer의 메모리 문제까지 해결하지 않는다. stderr 참조를 유지하므로 원본 실행 디렉터리는 보존한다.
소스 루트·선언된 생성 루트·부재 입력 경로와 겹치는 출력은 부모 심볼릭 링크까지 확인하고,
입력 트리에 임시 디렉터리를 만들기 전에 거부한다.
결과·보고서를 완성한 뒤 Linux의 기존 대상 미교체 디렉터리 이름 변경으로 게시하며, 기존/동시 선점 출력을 덮어쓰지 않는다.
자세한 [결합 입력·출력 계약과 안전성](ast-run-record.md#정식-ast-merge의-v2-설계-변경안)을 따른다.

## 7. 다른 PC에서 재현 확인

같은 분석기 커밋과 manifest로 각 PC에서 다시 빌드해 그 PC용 DB와 생성 파일을 만든다. DB의 절대경로를 변수로 치환하는 것만으로 다른 PC에서 재실행 가능해지지 않는다. 캐시·헤더·response file·실행 경로를 포함한 의존성이 있기 때문이다.

프로젝트 커밋, 도구 해시, 최종 설정, 대표 AST 연결, 전체 처리 건수와 실패 유형을 비교한다. 개인 경로·시각 차이와 의미상 같은 결과를 구분한다. 커널 바이너리의 바이트 단위 완전 일치까지는 아직 검증하지 않았다. 차이가 있으면 도구·설정·호스트·경로 차이부터 조사한다.

## 자원과 시간 예산

아래는 측정값이 아닌 넓은 추정이다. 첫 실행에서 통신량·최대 메모리·시간·디스크를 기록해 보정한다.

| 단계 | 예상 규모 |
|---|---|
| 다운로드 | 통신 수 GB~수십 GB 이상, Git 이력·도구 전개로 디스크 수십 GB 이상, 수십 분~수 시간 이상 |
| 첫 빌드·DB | 추가 의존성 다운로드 가능, 출력·캐시 수십~100GB 초과 가능, 수 시간 이상 |
| 출력 보존 | 복제량에 따라 수 GB~수십 GB 이상 추가 |
| 대표 AST | TU마다 메모리와 원시 AST 크기가 다름, 수 분~수십 분 이상 |
| 전체 AST | 현재 순차 처리, 수 시간~하루 이상 가능, 실패 AST도 용량 확인 |
| 다른 PC 확인 | 원칙적으로 다운로드·빌드·분석 비용이 다시 필요 |

작업 여유 디스크 150~250GB를 예산으로 잡고 실측해 조정하는 안이다. 필수 용량을 증명한 수치가 아니다. 16GB급 메모리에서는 최적화·링크에 따라 부족할 수 있다. 메모리 부족을 이유로 설정을 바꾸면 새 구성으로 따로 기록한다.

## 재현 증거와 Git 관리

- Git에 넣을 것: 이 작은 문서·manifest·설정 예시, 검토한 수정 patch, 검증 후 측정한 공유용 버전·해시 기록.
- Git에서 제외할 것: 개인 설정, 소스·도구 바이너리, `.repo`, `.venv`, 캐시, 대용량 DB·색인·AST·로그·산출물. 외부 경로를 기본으로 하며 기존 `.gitignore`가 임의 이름의 파일을 모두 제외한다고 가정하지 않는다.
- 별도 보관할 것: 요청·resolved manifest, 분석기 커밋, 모든 저장소 HEAD·상태·diff와 입력 해시, Python 의존성 목록, 도구 버전·SHA-256·실제 링크 대상, 최종 설정·DB·생성 파일·산출물의 출처와 해시, 실행 명령·시각·종료 코드·전체 로그, AST 결과·진단·미처리 목록.

원본 증거는 접근을 제한한 별도 저장소에 보관하고 공유 문서에는 위치 식별자와 해시를 남긴다. 개인 절대경로·토큰·전체 환경변수 덤프를 공유하지 않는다. 로컬 실행 로그에는 실제 경로가 포함될 수 있으므로 공개 전 검토한다. 공유용 요약을 만들더라도 실행용 DB 원본을 임의로 덮어쓰지 않는다.

## 완료 기준과 남은 불확실성

공식 18개 프로젝트의 정적 대조, 실제 Repo 적용·고정 커밋 취득·깨끗한 상태, linkfile 확인, 도구 실행·해시 측정, 새 입력의 63개 시험 통과와 단일 PC의 컴파일 DB 타깃 빌드를 확인했다. 같은 실행의 설정·DB·커널·모듈 출력과 해시를 연결했다.

후속 증거 `run-003/ast-representative-001`에서는 기존 분석기 `e86f6e0`으로 Binder·eventfd·socket의 대표 TU 3개를 실행해 모두 `OK`, 종료 코드 0을 확인했다. 이는 기존 기록 방식의 검증이며 v2 기록기의 실제 커널 적용을 확인한 결과가 아니다. 위 날짜가 붙은 63개 시험과 빌드 당시 기록은 그대로 보존한다.

2026-10-26에는 위 별도 실행으로 `e4b59c7`의 v2 기록기를 대표 커널 TU 3개에 적용하고 정상 종료·복원·기존 결과와의 의미상 동일성을 확인했다. 상세 결과와 증거 파일은 [v2 대표 검증 결과](#2026-10-26-v2-대표-커널-검증-결과)를 따른다.

전체 AST, 전체 명령의 AST 성공·실패·미처리 집계, 실제 커널 강제 중단 후 복원, 모든 배포 산출물, 다른 PC 재현은 미검증이다. 기존 대표 3개 결과의 입력·출력 해시 증거는 원래 디렉터리에 보존하며 새 형식으로 소급 작성하지 않는다. 정식 `ast-merge`의 입력·출력과 출처·검증 범위는 [v2 결합 계약](ast-run-record.md#정식-ast-merge의-v2-설계-변경안)을 따른다. 기능 구현과 전체 커널 결과의 결합·검증 완료는 구분한다.

컨테이너·CI·복잡한 자동화·response file 지원 확대는 첫 빌드 결과를 본 뒤 판단한다. 과거 수정 13개의 diff가 없으므로 이번 깨끗한 소스의 성공·실패를 과거 입력의 결과로 대신하지 않는다.

2026-10-30 사용자 요청으로 후속 실행을 중단했다. 전체 AST·전체 정식 결합은 미완료이며,
[중단 인계 문서](HANDOFF-20261030.md)의 배치별 복원 상태와 새 출력 재실행 절차를 따른다.

## 2026-11-03 syscall 최종 링크 확인

touch 4번의 고정 run-003 정적 연결 확인이다. 위 날짜별 빌드·중단 기록을 수정하지 않는다.
새 빌드·AST 실행·색인·전체 최종 Analyzer·설치·다운로드는 수행하지 않았다.
아래 식별자·방법·집계는 기존 파일을 읽어 확인한 결과이며 새 실행 로그나 원시 AST가 아니다.

### 입력 식별자와 기존 증거

- 조사한 분석기 HEAD: `214126e7995c446d25515bf6be8e2a95925e2983` (`t0uch3`). 시작 작업 트리는 깨끗했다.
- 커널: `$HOME/environ/gki-kleaf-baseline/common`, HEAD `6612ef9d0b09420469e261578372ab3cc9aa9cf1`, 작업 트리 clean.
- 원본 build: `$HOME/environ/gki-evidence/run-003/build-import-001/build.json`. DB·설정·산출물 경로는 이 파일의 `compile_database.path`, `config.path`, `artifacts[].path`를 따른다.
- 결합 근거 루트 M: 저장소의 `output/full-ast-20261031-nvgj0djo/location-fix/resume`. `final-summary.json`, `merge-verification.json`, `merged/merge-report.json`, `producer-code.json`을 대조했다.
- 보존 기록의 수집 2,867개 OK·결합 VALID·DB 원본 2,873개·제외 6개와 일치했다. `build-evidence.json`이 참조하는 과거 빌드 명령·종료·로그·검증·해시 목록도 일치했다.

| 확인한 자료 | SHA-256 |
|---|---|
| 원본 build.json | `aac06a833f9650f71ca6dda86e852df7c87238681c1d7c1309e01fd20a4c3ae7` |
| 원본 compilation DB | `385ae63e4badeca5c1541982e2d14b0fa6154a834571f7805d45fc545b689c00` |
| 최종 .config | `78d2cbfe7f00fbd663f0096682b6c46a26f367b143da3c330ff85d25d4cc9528` |
| vmlinux | `e9b14175b7d5b5599c0461a0c17a6425fa88b9a91cdd0d2f1f16cfabb878cf42` |
| System.map | `d820034471a8986f28fc2824f471997f7c7e129eee512456d4ba19feec13b3e9` |
| M/merged/manifest.json | `57180fe94040265910b6eb1d2ef3c3f97ff200c756024b9e2b4ae3bc4cc7f3eb` |
| M/merged/merge-report.json | `5fc3153ef362357d92289ee213d21b58d4b50af9ac4173c33357cff4a5e99e73` |
| M/merge-verification.json | `8058de0f283476fdc1015d16542c89289c8fba850784a12fc4ac46363ee39ed3` |
| M/producer-code.json | `250a39e2b5d981a7fc522a2226a82cd0e35948333b4e86feac751ddb26381e98` |

AST producer는 당시 HEAD `3a89d41` 위의 미커밋 트리이며 이전 producer 기록까지 연결된다.
기록된 `build.py` SHA-256은 `ed82407ac7de044cd373cc47c13bfbdb95889e54dd9cd5b052fdae5fb800abf2`,
조사 당시 HEAD의 값은 `d73798db5f008fc0a4f40b87f429f851f9421273a0e81e567c32bb41b2f8d3a4`다.
이후 종료 처리 수정으로 달라졌으며 과거 AST를 현재 코드로 재실행하거나 소급 검증하지 않았다.
같은 producer 목록의 나머지 5개 모듈은 현재 해시와 일치했다.

### 조회 방법과 판정 경계

GNU nm 2.38, 보존된 Clang 도구 디렉터리의 LLVM readelf·objdump 17.0.2 및 Python 표준 라이브러리·기존 ijson을 사용했다.
ELF는 AArch64 ELF64 little-endian ET_DYN, Build ID `cf75463e8c95db4515dc5c488d0a64c27e2760a3`다.

1. build·DB·설정·결합 근거·vmlinux·System.map의 현재 해시를 보존 기록과 대조했다. 수집 소스 2,867개도 모두 일치했고, 컴파일 cwd의 `include/generated/autoconf.h` 활성 매크로는 최종 설정과 같았다. `CONFIG_COMPAT=y`, `CONFIG_LTO_NONE=y`, `CONFIG_CFI_CLANG=y`, `CONFIG_RELOCATABLE=y`, `CONFIG_RELR=y`다.
2. 보존된 `-E -dI` 결과에서 실제 테이블 크기·슬롯 초기화·래퍼 이름과 원본 소스 줄을 읽었다. native는 `output/full-ast-20261030/batch-000/scan-0016.stdout`, compat는 `output/full-ast-20261030-retry/batch-000/scan-0038.stdout`, 기본 weak 본문은 `output/full-ast-20261030-compressed/batch-006/scan-0166.stdout`이다. 각 `evidence.json`의 참조 해시와 일치했고, 세 `ast/` run은 현재 복원에서도 FINISHED·COMMITTED·꼬리 0이었다.
3. ELF section·PT_LOAD·심볼 크기로 파일 오프셋을 확인하고 little-endian 8바이트 슬롯을 읽었다. `sys_call_table`은 VA `0xffffffc009050cc8` / 파일 `0x1060cc8`, `compat_sys_call_table`은 VA `0xffffffc009056c20` / 파일 `0x1066c20`이며 둘 다 `.rodata`의 3,608바이트다. 이 주소·오프셋은 위 해시의 ELF에만 적용한다.
4. `.rela.dyn`뿐 아니라 `.relr.dyn`의 주소·비트맵을 해석했다. LLVM readelf의 88,584개 RELR 위치와 직접 해석 결과가 같았고 902슬롯 모두 포함됐다. GNU readelf 2.38은 이 ELF의 구형 RELR section type을 표시하지 않았다. 링크 주소를 기준으로 비교하며 부팅 후 KASLR 주소는 측정하지 않았다.
5. 902슬롯 모두 전처리에서 정한 대상 심볼의 주소와 일치했다. 대상은 `.text`의 함수 심볼이며 481개 고유 대상 주소가 System.map과 일치했다. 각 대상 앞 KCFI 값은 `0xb02b34d9`였다. 최종 dispatch 코드도 테이블 주소·451 경계 검사·8바이트 인덱싱·간접 호출을 확인했다(`arch/arm64/kernel/syscall.c:38`, `:202`).
6. 결합 AST의 기존 함수 레코드 14,286,600개를 순차 조회했다(고유 함수 수가 아님). 두 ABI의 그 외 구현 271·362슬롯과 weak 기본값 34·37슬롯 모두 해당 본문 근거가 있었고, 선택한 근거의 소스 해시 불일치는 없었다. 요약 AST는 syscall 테이블 배열·weak/alias 속성을 보존하는 계약이 아니므로 최종 연결 판정에는 전처리·ELF를 함께 사용했다.
7. arm64 `COND_SYSCALL`/`COND_SYSCALL_COMPAT`은 `arch/arm64/include/asm/syscall_wrapper.h:75`, `:40`의 weak 함수 본문이다. generic `include/linux/linkage.h:25`의 `.weak/.set` alias와 구분했다. 최종 선택된 weak 48개 고유 함수는 모두 소스의 `sys_ni_syscall()` 호출 및 기계어 `mov x0, #-38; ret`와 일치했다. 같은 주소·weak 바인딩·`trivial_stub` 값만으로 stub이나 alias를 판정하지 않았다.

집계 단위는 ABI별 실제 슬롯 0–450이다. 다음 다섯 범주는 상호 배타적이며, 연결 자체는 확인됐지만 대상 성격이 미확정이면 세 번째 범주로 둔다.

| 최종 판정 | native | compat |
|---|---:|---:|
| 연결·기본 NI 확인 | 180 | 89 |
| 연결·그 외 구현 정의 확인, 내부 전체 경로 미검증 | 271 | 362 |
| 연결 확인·대상 성격 미확정 | 0 | 0 |
| 최종 연결 미확정 | 0 | 0 |
| 조사 범위에서 제외된 실제 슬롯 | 0 | 0 |
| 합계 | 451 | 451 |

번호 배치와 weak 근거는 최종 판정과 별도로 집계한다.

| 구조상 구분 | native | compat |
|---|---:|---:|
| NI 이외 이름으로 명시된 항목 | 305 | 399 |
| 직접 NI 지정인 폐기·예약 항목 | 1 | 49 |
| 명시적 초기화 없이 기본 NI가 남는 슬롯 | 145 | 3 |
| 위 비-NI 이름 항목 중 최종 weak 기본값 선택 | 34 | 37 |

직접 NI와 weak 기본값을 합치면 native `146+34=180`, compat `52+37=89`다.
native의 미초기화 범위는 244–259·295–423, 직접 NI는 42다. compat 미초기화 번호는 402·415·447이다.
설정상 구현이 빠져도 슬롯이 존재하면 NI로 분류하며 조사 제외로 중복 집계하지 않는다. 예를 들어 `CONFIG_SYSVIPC=n`인 IPC 항목도 포함된다. weak 34·37은 설정상 비활성 개수와 동일한 지표가 아니다.

| 대표 연결 | 소스·AST 근거 | 최종 ELF 근거 |
|---|---|---|
| native 63 / compat 3, read | `fs/read_write.c:621`의 래퍼→인자 변환→`ksys_read` | GLOBAL `__arm64_sys_read`, `0xffffffc00839d5d4`; 최적화된 코드도 `ksys_read` 호출 |
| native 0, io_setup | `kernel/sys_ni.c:39`의 weak 기본값과 `fs/aio.c:1350`의 구현이 AST에 함께 존재 | GLOBAL 실제 구현 `0xffffffc00840eef0` 선택; AST 이름만으로 선택 대상을 정하지 않음 |
| native 104 / compat 347, kexec_load | `CONFIG_KEXEC=n`, `kernel/sys_ni.c:160–161`의 NI 호출 | WEAK `0xffffffc0080e1fc0` / `0xffffffc0080e1fcc`; 둘 다 `-ENOSYS` 반환 |
| native 42 / compat 7, 직접 NI | `arch/arm64/kernel/sys.c:41`→`kernel/sys_ni.c:20` | GLOBAL 래퍼 `0xffffffc008022c10`→`sys_ni_syscall` `0xffffffc0080e1d5c`; 강한 심볼도 기본 stub일 수 있음 |
| native 92, personality | `arch/arm64/kernel/sys.c:49`의 매크로 치환 | `__arm64_sys_arm64_personality` `0xffffffc008022b8c` 선택. 별도 GLOBAL `__arm64_sys_personality`와 구분; ELF alias 주장 아님 |

다음은 입력 동일성과 대표 기계어의 읽기 전용 재조회 명령이다. 출력 해시는 위 식별자 표와도 대조한다. 전체 슬롯 판정은 위 절차의 전슬롯 대조 결과이며 이 명령만으로 자동 검증되는 것은 아니다. 저장소 루트에서 실행한다.

```sh
.venv/bin/python -B - <<'PYCHECK'
import hashlib, json, subprocess
from pathlib import Path
m = Path('output/full-ast-20261031-nvgj0djo/location-fix/resume')
summary = json.loads((m / 'final-summary.json').read_text())
build = json.loads(Path(summary['original_inputs']['build']['path']).read_text())
refs = list(summary['original_inputs'].values())
refs += [summary['evidence'][k] for k in (
    'merged/manifest.json', 'merged/merge-report.json',
    'merge-verification.json', 'producer-code.json')]
refs += [r for r in build['artifacts'] if Path(r['path']).name in ('vmlinux', 'System.map')]
for ref in refs:
    h = hashlib.sha256()
    with Path(ref['path']).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    assert h.hexdigest() == ref['sha256'], ref['path']
    print(Path(ref['path']).name, h.hexdigest())
vmlinux = next(r['path'] for r in build['artifacts'] if Path(r['path']).name == 'vmlinux')
tools = Path(build['source_root']).parent / 'prebuilts/clang/host/linux-x86/clang-r487747c/bin'
subprocess.run([str(tools / 'llvm-objdump'), '--no-show-raw-insn', '-d',
    '--disassemble-symbols=sys_ni_syscall,__arm64_sys_ni_syscall,__arm64_sys_kexec_load',
    vmlinux], check=True)
PYCHECK
```

이 확인으로 touch 4번의 고정 빌드에 대한 정적 연결 경계 확인을 완료했다. 각 구현의 전체 인자·분기·권한·장치 동작, 실기기 접근, ARM private 호출, 다른 설정·아키텍처, 전체 최종 Analyzer·범용 자동 링크 판정은 범위 밖이다.
이번 코드·시험 변경은 없으며 단위·전체 시험은 실행하지 않았다. 앞선 코드 보완의 213개 시험 통과는 별도 검증이며 이번 실행 결과에 합산하지 않는다.
