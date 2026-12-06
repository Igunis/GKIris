#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/run-device-open-check.sh SERIAL ANDROID_CC CATALOG ANALYSIS BUILD VMLINUX LINKAGE OUTPUT_DIR PROBE_ID [PROBE_ID ...]

CATALOG must contain reviewed /dev openat probes with target_id values from ANALYSIS.
Only the listed PROBE_ID preconditions are confirmed. The script requires a matching
running kernel and an attested LINKAGE; it records outputs under OUTPUT_DIR.
EOF
}

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
  usage
  exit 0
fi
if (( $# < 9 )); then
  usage >&2
  exit 2
fi

serial=$1
compiler=$2
catalog=$3
analysis=$4
build=$5
vmlinux=$6
linkage=$7
output_dir=$8
shift 8

project_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cli="$project_dir/.venv/bin/gki-surface"
if [[ ! -x "$cli" ]]; then
  printf 'Analyzer CLI not found: %s\n' "$cli" >&2
  exit 2
fi

confirm=()
for probe_id in "$@"; do
  confirm+=(--confirm-precondition "$probe_id")
done

mkdir -p "$output_dir"
"$cli" collect --serial "$serial" --output-dir "$output_dir/snapshot"
"$cli" probe-build --cc "$compiler" --output "$output_dir/runner"
"$cli" probe-predict --catalog "$catalog" \
  --snapshot "$output_dir/snapshot/snapshot.json" \
  --output "$output_dir/prediction.json"
"$cli" probe-run --snapshot "$output_dir/snapshot/snapshot.json" \
  --catalog "$catalog" --prediction "$output_dir/prediction.json" \
  --runner "$output_dir/runner" --build "$build" --vmlinux "$vmlinux" \
  --serial "$serial" "${confirm[@]}" --output-dir "$output_dir/run"
"$cli" probe-report --catalog "$catalog" \
  --snapshot "$output_dir/snapshot/snapshot.json" --run "$output_dir/run/run.json" \
  --prediction "$output_dir/prediction.json" --analysis "$analysis" \
  --build "$build" --vmlinux "$vmlinux" --linkage "$linkage" \
  --output-dir "$output_dir/report"
"$cli" analysis-enrich --analysis "$analysis" --linkage "$linkage" \
  --probe-report "$output_dir/report/report.json" --probe-run "$output_dir/run/run.json" \
  --output "$output_dir/analysis-with-device.json"
