#!/usr/bin/env bash
set -euo pipefail

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd -- "$project_dir"

usage() {
  cat <<'EOF'
Usage: scripts/check-release.sh VERSION

Example:
  scripts/check-release.sh 0.3.0

Run this command from a clean, committed release state. It runs the test suites
and performance gate, then builds an sdist and wheel in dist/ from Git HEAD.
EOF
}

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
  usage
  exit 0
fi
if (( $# != 1 )); then
  usage >&2
  exit 2
fi

release_version=$1
if [[ ! $release_version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "VERSION must use MAJOR.MINOR.PATCH: $release_version" >&2
  exit 2
fi

metadata_version=$(sed -n '/^\[project\]/,/^\[/{s/^version = "\([^"]*\)"/\1/p;}' pyproject.toml)
package_version=$(sed -n 's/^__version__ = "\([^"]*\)"/\1/p' src/gki_surface/__init__.py)
if [[ $metadata_version != "$release_version" || $package_version != "$release_version" ]]; then
  printf 'Version mismatch: requested=%s pyproject=%s package=%s\n' \
    "$release_version" "$metadata_version" "$package_version" >&2
  exit 1
fi

if [[ -n $(git status --porcelain=v1) ]]; then
  echo 'Commit all release changes before running this check.' >&2
  exit 1
fi
if [[ $(git branch --show-current) != main ]]; then
  echo 'Release checks must run from the main branch.' >&2
  exit 1
fi
if git rev-parse --verify --quiet "refs/tags/v$release_version" >/dev/null; then
  echo "Tag already exists: v$release_version" >&2
  exit 1
fi

python_bin=${PYTHON_BIN:-"$project_dir/.venv/bin/python"}
if [[ ! -x $python_bin ]]; then
  echo "Python environment not found: $python_bin" >&2
  echo 'Create .venv and install the project plus build before retrying.' >&2
  exit 1
fi
python_bin=$(cd -- "$(dirname -- "$python_bin")" && pwd)/$(basename -- "$python_bin")

"$python_bin" -c 'import build, gki_surface, ijson, tree_sitter, tree_sitter_c'

export PYTHONDONTWRITEBYTECODE=1
"$python_bin" -m unittest discover -s tests -q
"$python_bin" -m unittest discover -s evaluation/tests -p 'test_*.py' -q
"$python_bin" -m unittest discover -s baselines -p 'test_*.py' -q
"$python_bin" -m evaluation.performance_gate
bash -n scripts/*.sh

artifact_dir=$project_dir/dist
if [[ -d $artifact_dir ]] && find "$artifact_dir" -mindepth 1 -print -quit | grep -q .; then
  echo 'dist/ is not empty. Move or remove the previous release artifacts first.' >&2
  exit 1
fi
mkdir -p -- "$artifact_dir"

release_work=$(mktemp -d)
cleanup() {
  rm -rf -- "$release_work"
}
trap cleanup EXIT

git archive --format=tar HEAD | tar -xf - -C "$release_work"
(
  cd -- "$release_work"
  "$python_bin" -m build --outdir "$artifact_dir"
)

artifact_count=$(find "$artifact_dir" -maxdepth 1 -type f \( -name '*.whl' -o -name '*.tar.gz' \) | wc -l)
if [[ $artifact_count -ne 2 ]]; then
  echo "Expected one wheel and one source archive, found $artifact_count artifacts." >&2
  exit 1
fi

sha256sum "$artifact_dir"/*
printf 'Release check passed for GKIris %s.\n' "$release_version"
