# GKI Kernel Surface Analyzer

안드로이드 GKI 커널 소스에서 사용자 공간과 맞닿는 인터페이스를 찾는 정적 분석기입니다. 파일 연산, 소켓, procfs·sysfs, sysctl, Netlink, 시스템 콜 등의 선언을 모으고, 어떤 설정에서 빌드되는지와 어떤 함수가 요청을 처리하는지 근거와 함께 기록합니다.

소스 검색만으로 끝내지 않습니다. 빌드에 사용한 `.config`, 컴파일 명령, Clang AST, `vmlinux`, `System.map`, 모듈 ELF가 있으면 결과를 해당 빌드와 대조할 수 있습니다. 결과는 JSON으로 저장하고 CLI에서 요약하거나 특정 핸들러를 조회할 수 있습니다.

이 프로젝트의 판정은 **정적 근거**입니다. 인터페이스가 실제 기기에서 생성됐는지, 특정 프로세스가 접근할 수 있는지, 취약한지는 별도로 검증해야 합니다. 분석하지 못한 경로는 `UNKNOWN`으로 남깁니다.

## 설치

Python 3.10 이상과 Linux 환경이 필요합니다. 저장소 디렉터리에서 실행합니다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/gki-surface --help
```

생성한 가상 환경과 분석 결과는 Git에 올라가지 않도록 설정돼 있습니다.

## 지금 다운로드한 GKI로 사용하기

이 작업 공간에는 `../android_gki_kernel/common` 소스와 같은 빌드의 분석 입력이 있습니다. 아래 예시는 **이 로컬 작업 공간에서만** 바로 실행됩니다. 다른 컴퓨터에서 저장소만 복제했다면 다음 절의 새 입력 절차를 사용하세요.

```sh
GKI=../android_gki_kernel/common
BASE=output/verification
CLI=.venv/bin/gki-surface
mkdir -p output/my-run

# 이미 검증된 분석 결과 살펴보기
"$CLI" summary --analysis "$BASE/gki-analysis-full-ast-v2.json"
"$CLI" explain --analysis "$BASE/gki-analysis-full-ast-v2.json" --handler binder_ioctl
"$CLI" report --analysis "$BASE/gki-analysis-full-ast-v2.json" \
  --output output/my-run/report.md
```

현재 소스를 직접 다시 훑으려면 색인을 새로 만들고, 검증된 빌드와 전체 AST 입력으로 분석합니다. 이 단계는 커널을 다시 빌드하지 않습니다.

```sh
"$CLI" index --source "$GKI" --cache output/my-run/index-cache.sqlite3 \
  --output output/my-run/index.json
"$CLI" analyze --index output/my-run/index.json \
  --build "$BASE/build-current.json" \
  --ast "$BASE/ast-full-merged/manifest.json" \
  --output output/my-run/analysis.json
"$CLI" summary --analysis output/my-run/analysis.json
```

## 다른 소스나 빌드로 분석하기

먼저 분석할 GKI `common` 소스, **최종** `.config`, 그 빌드의 `compile_commands.json`을 준비합니다. `vmlinux`와 `System.map`이 있으면 함께 입력합니다. 아래 경로를 자신의 환경에 맞게 바꾸세요.

```sh
SOURCE=/absolute/path/to/common
CONFIG=/absolute/path/to/final/.config
COMPDB=/absolute/path/to/compile_commands.json
VMLINUX=/absolute/path/to/vmlinux
SYSMAP=/absolute/path/to/System.map
CLI=.venv/bin/gki-surface
mkdir -p output/my-build

"$CLI" index --source "$SOURCE" \
  --cache output/my-build/index-cache.sqlite3 \
  --output output/my-build/index.json
"$CLI" build-import --source "$SOURCE" --config "$CONFIG" \
  --compdb "$COMPDB" --artifact "$VMLINUX" --artifact "$SYSMAP" \
  --output output/my-build/build.json
"$CLI" analyze --index output/my-build/index.json \
  --build output/my-build/build.json \
  --output output/my-build/analysis.json
"$CLI" report --analysis output/my-build/analysis.json \
  --output output/my-build/report.md
```

이 경로는 소스와 빌드 설정을 연결합니다. 실제 컴파일 결과까지 확인하려면 해당 빌드의 Clang으로 AST를 생성해 `analyze --ast`에 전달합니다. 다음은 컴파일 DB에 있는 파일 하나를 확인하는 예시입니다.

```sh
CLANG=/absolute/path/to/clang
"$CLI" ast --build output/my-build/build.json \
  --file drivers/net/ppp/pptp.c --compiler "$CLANG" \
  --output-dir output/my-build/pptp-ast
"$CLI" analyze --index output/my-build/index.json \
  --build output/my-build/build.json \
  --ast output/my-build/pptp-ast/manifest.json \
  --output output/my-build/analysis-with-pptp-ast.json
```

파일 하나의 AST는 전체 커널의 컴파일 확인을 뜻하지 않습니다. 전체 AST 실행·병합, 모듈 및 syscall ELF 연결 방법은 [상세 사용법](docs/phase1-analyzer.md)에 있습니다. 소스나 빌드가 바뀌면 이전 `build.json`과 AST를 재사용하지 말고 새 입력으로 생성하세요.

## 결과를 읽을 때

- `index.json`: 비활성 분기를 포함한 소스 후보와 파일별 상태.
- `build.json`: 설정, 컴파일 DB, 빌드 산출물의 경로와 해시.
- `analysis.json`: 인터페이스 후보, 핸들러, 등록 경로 및 각 근거.
- `report.md`: 사람이 읽기 쉬운 분석 요약.

`PARSED_WITH_ERRORS`와 `UNKNOWN`은 분석 범위의 한계를 보여줍니다. 결과의 부재를 인터페이스의 부재로 해석하지 마세요. 모듈과 syscall을 ELF까지 대조한 결과도 기기 실행을 증명하지는 않습니다.

코드를 수정했다면 `.venv/bin/python -m unittest discover -s tests`로 기본 시험을 실행할 수 있습니다. `src/gki_surface/`에 분석기, `tests/`에 회귀 시험, `evaluation/`에 실제 GKI 사례 평가, `docs/`에 상세 기록이 있습니다.
