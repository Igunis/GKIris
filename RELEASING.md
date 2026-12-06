# Releasing GKIris

English | [한국어](#한국어)

This document describes the GitHub release process. The version must match both `pyproject.toml`
and `src/gki_surface/__init__.py`. Release tags use the `vMAJOR.MINOR.PATCH` form.

The repository does not currently contain a `LICENSE` file. Add the intended license before
tagging if the public release should grant reuse, modification, or redistribution rights.

## 1. Prepare the environment

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e . build
```

## 2. Commit the release state

Review the staged changes and create the release commit. Do not create the tag while the worktree
contains uncommitted changes.

```sh
git status
git diff --cached --check
git commit -m "release: GKIris v0.3.0"
```

## 3. Run the release check

The check verifies the version, clean Git state, unit and evaluation tests, performance gate, and
source and wheel builds. It writes the release archives to the ignored `dist/` directory.

```sh
scripts/check-release.sh 0.3.0
```

## 4. Push and wait for CI

```sh
git push origin main
```

Confirm that the `ci` workflow passed for the release commit before tagging it.

## 5. Create and push the tag

```sh
git tag -a v0.3.0 -m "GKIris v0.3.0"
git push origin v0.3.0
```

## 6. Create the GitHub release

With GitHub CLI installed and authenticated:

```sh
gh release create v0.3.0 dist/* \
  --repo Igunis/GKIris \
  --verify-tag \
  --title "GKIris v0.3.0" \
  --notes-file CHANGELOG.md
```

Without GitHub CLI, open the repository's **Releases** page, choose **Draft a new release**, select
`v0.3.0`, use `GKIris v0.3.0` as the title, copy the 0.3.0 section from `CHANGELOG.md`, and attach
the two files from `dist/`.

Verify that the release tag points to the intended commit and that both the source archive and
wheel are downloadable.

---

<a id="한국어"></a>

# GKIris 릴리스 절차

[English](#releasing-gkiris) | 한국어

이 문서는 GitHub 릴리스 절차를 설명합니다. 버전은 `pyproject.toml`과
`src/gki_surface/__init__.py`에서 일치해야 합니다. 릴리스 태그는
`vMAJOR.MINOR.PATCH` 형식을 사용합니다.

현재 저장소에는 `LICENSE` 파일이 없습니다. 공개 릴리스에 사용·수정·재배포 권한을
부여하려면 태그를 만들기 전에 적용할 라이선스를 추가해 주세요.

## 1. 환경을 준비합니다

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e . build
```

## 2. 릴리스 상태를 커밋합니다

스테이징된 변경 사항을 확인하고 릴리스 커밋을 만드세요. 커밋하지 않은 변경이 남아 있는
상태에서는 태그를 만들지 마세요.

```sh
git status
git diff --cached --check
git commit -m "release: GKIris v0.3.0"
```

## 3. 릴리스 검사를 실행합니다

검사 스크립트는 버전, 깨끗한 Git 상태, 단위·평가 테스트, 성능 검사, 소스 배포본과 wheel
빌드를 확인합니다. 릴리스 파일은 Git에서 제외되는 `dist/`에 생성합니다.

```sh
scripts/check-release.sh 0.3.0
```

## 4. 커밋을 올리고 CI 결과를 확인합니다

```sh
git push origin main
```

릴리스 커밋의 `ci` workflow가 통과한 것을 확인한 뒤 태그를 만들어 주세요.

## 5. 태그를 만들고 올립니다

```sh
git tag -a v0.3.0 -m "GKIris v0.3.0"
git push origin v0.3.0
```

## 6. GitHub Release를 만듭니다

GitHub CLI가 설치되어 있고 로그인이 완료된 경우 다음 명령을 실행해 주세요.

```sh
gh release create v0.3.0 dist/* \
  --repo Igunis/GKIris \
  --verify-tag \
  --title "GKIris v0.3.0" \
  --notes-file CHANGELOG.md
```

GitHub CLI를 사용하지 않는 경우 저장소의 **Releases** 화면에서 **Draft a new release**를
선택해 주세요. 태그는 `v0.3.0`, 제목은 `GKIris v0.3.0`으로 지정하고 `CHANGELOG.md`의
0.3.0 내용을 붙여 넣은 뒤 `dist/`의 파일 두 개를 첨부하시면 됩니다.

릴리스가 만들어지면 태그가 의도한 커밋을 가리키는지, 소스 배포본과 wheel을 모두 내려받을
수 있는지 확인해 주세요.
