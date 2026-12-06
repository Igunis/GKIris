#!/usr/bin/env bash
# Download source trees for analyzer tests. No build or analyzer command runs here.
set -euo pipefail

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
workspace_dir=$(cd -- "$project_dir/.." && pwd)
download_dir=${KERNEL_DOWNLOAD_DIR:-"$workspace_dir/kernel_sources"}

usage() {
  cat <<'EOF'
Usage: scripts/download-test-kernels.sh PROFILE [PROFILE ...]

Android GKI (kernel/common):
  gki12-5.10   Android 12, Linux 5.10
  gki13-5.15   Android 13, Linux 5.15
  gki14-5.15   Android 14, Linux 5.15 (alternative to the existing 6.1 tree)
  gki15-6.6    Android 15, Linux 6.6 (official comparison for Samsung's copy)
  gki16-6.12   Android 16, Linux 6.12
  gki17-6.18   Android 17, Linux 6.18

Official manufacturer source examples:
  oneplus11    OnePlus 11, Android 15 branch, Linux 5.15
  oneplus11-modules  Matching OnePlus 11 module and device-tree sources
  xiaomi14     Xiaomi 14 / 14 Pro, Android 14 branch, Linux 6.1
  motorola13   Motorola MSM Android 13 release branch, Linux 5.10

Groups: gki, oem, all
Destination: ../kernel_sources/ (override with KERNEL_DOWNLOAD_DIR)

Example:
  scripts/download-test-kernels.sh gki12-5.10 gki13-5.15 gki16-6.12
  scripts/download-test-kernels.sh oem

Each source is cloned once, shallowly and in sequence. Existing clones are
left untouched. The exact downloaded commit is written beside each clone.
EOF
}

if (($# == 0)); then
  usage
  exit 0
fi
if [[ ${1} == --help || ${1} == --list ]]; then
  usage
  exit 0
fi

command -v git >/dev/null || { echo 'git is required' >&2; exit 1; }

gki_profiles=(gki12-5.10 gki13-5.15 gki14-5.15 gki15-6.6 gki16-6.12 gki17-6.18)
oem_profiles=(oneplus11 oneplus11-modules xiaomi14 motorola13)
profiles=()
for arg in "$@"; do
  case "$arg" in
    gki) profiles+=("${gki_profiles[@]}") ;;
    oem) profiles+=("${oem_profiles[@]}") ;;
    all) profiles+=("${gki_profiles[@]}" "${oem_profiles[@]}") ;;
    gki12-5.10|gki13-5.15|gki14-5.15|gki15-6.6|gki16-6.12|gki17-6.18|oneplus11|oneplus11-modules|xiaomi14|motorola13)
      profiles+=("$arg") ;;
    *) echo "Unknown profile: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

declare -A seen=()
mkdir -p -- "$download_dir"
for profile in "${profiles[@]}"; do
  [[ -v seen[$profile] ]] && continue
  seen[$profile]=1
  case "$profile" in
    gki12-5.10) url=https://android.googlesource.com/kernel/common; ref=android12-5.10 ;;
    gki13-5.15) url=https://android.googlesource.com/kernel/common; ref=android13-5.15 ;;
    gki14-5.15) url=https://android.googlesource.com/kernel/common; ref=android14-5.15 ;;
    gki15-6.6)  url=https://android.googlesource.com/kernel/common; ref=android15-6.6 ;;
    gki16-6.12) url=https://android.googlesource.com/kernel/common; ref=android16-6.12 ;;
    gki17-6.18) url=https://android.googlesource.com/kernel/common; ref=android17-6.18 ;;
    oneplus11)
      url=https://github.com/OnePlusOSS/android_kernel_oneplus_sm8550.git
      ref=oneplus/sm8550_v_15.0.0_oneplus11 ;;
    oneplus11-modules)
      url=https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550.git
      ref=oneplus/sm8550_v_15.0.0_oneplus11 ;;
    xiaomi14)
      url=https://github.com/MiCode/Xiaomi_Kernel_OpenSource.git
      ref=shennong-u-oss ;;
    motorola13)
      url=https://github.com/MotorolaMobilityLLC/kernel-msm.git
      ref=android-13-release-ttz ;;
  esac

  target=$download_dir/$profile
  if [[ -e $target ]]; then
    if [[ ! -d $target/.git ]]; then
      echo "Refusing to overwrite an existing non-clone: $target" >&2
      exit 1
    fi
    actual_url=$(git -C "$target" remote get-url origin)
    actual_ref=$(git -C "$target" branch --show-current)
    if [[ $actual_url != "$url" || $actual_ref != "$ref" ]]; then
      echo "Existing clone has a different origin or branch: $target" >&2
      exit 1
    fi
    echo "Already present; leaving unchanged: $target"
  else
    echo "Cloning $profile ($ref) into $target"
    GIT_TERMINAL_PROMPT=0 git -c gc.auto=0 clone --depth 1 --single-branch \
      --no-tags --branch "$ref" -- "$url" "$target"
  fi

  commit=$(git -C "$target" rev-parse HEAD)
  printf 'profile=%s\nurl=%s\nref=%s\ncommit=%s\n' \
    "$profile" "$url" "$ref" "$commit" > "$target.source-info"
  echo "Saved $profile at $commit"
done
