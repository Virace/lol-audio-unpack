#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob
[[ "$(uname -m)" == arm64 && "$(git rev-parse HEAD)" == "$WORKFLOW_SHA" ]]
[[ "$RELEASE_SHA" =~ ^[0-9a-f]{40}$ ]]
[[ "$(git rev-parse HEAD)" == "$RELEASE_SHA" ]]
root="$PWD"
export PATH="$HOME/.cargo/bin:$PATH"
export UV_PYTHON_PREFERENCE=only-managed
export RUNNER_TEMP="${RUNNER_TEMP:-$(mktemp -d)}"
if ! command -v uv >/dev/null || [[ "$(uv --version)" != "uv 0.13.17"* ]]; then
  # GitHub 和备用 M2 使用同一份已核验的独立程序，无需预装 Python。
  uv_dir="$(mktemp -d "$RUNNER_TEMP/uv.XXXXXXXX")"
  curl -fsSL --retry 2 -o "$uv_dir/uv.tar.gz" \
    https://github.com/astral-sh/uv/releases/download/0.13.17/uv-aarch64-apple-darwin.tar.gz
  echo "12d7e5283a4107716389940d8b7b9eff3e5e8152edf3cf51b26d3a7b6736b4ab  $uv_dir/uv.tar.gz" | shasum -a 256 -c -
  tar -xzf "$uv_dir/uv.tar.gz" -C "$uv_dir" uv-aarch64-apple-darwin/uv
  export PATH="$uv_dir/uv-aarch64-apple-darwin:$PATH"
fi

export UV_LINK_MODE=copy
plan="$(uv run --no-project --python 3.15 python -B tools/release_arm.py)"
unset GH_TOKEN
read -r tag setup <<< "$plan"
if [[ "$setup" == rust ]]; then
  if ! command -v cargo >/dev/null; then
    curl -fsSL --retry 2 -o rustup-init \
      https://static.rust-lang.org/rustup/archive/1.29.4/aarch64-apple-darwin/rustup-init
    echo "217d1f3386b158fa54c14e234bf59b060abfb955d511e2603e94ace0467796f8  rustup-init" | shasum -a 256 -c -
    chmod +x rustup-init
    ./rustup-init -y --profile minimal --no-modify-path --default-toolchain 1.99.1
  fi
  rustc -vV
  cargo --version
fi
args=(--workbench "release-input/$RELEASE_VERSION" --release-tag "$tag")
if [[ -f release-input/baseline.json ]]; then
  base=(release-input/*-macos-arm64.tar.gz)
  [[ ${#base[@]} == 1 ]]
  uv run --no-project --python 3.15 python -B tools/package_app.py "${args[@]}" \
    --web-only "${base[0]}"
else
  uv sync --locked --group package --no-build-package league-tools --no-build-package pyvgmstream --no-build-package riotmanifest
  uv run --no-sync python -B -c 'from lol_audio_unpack.web.picker import _MAC_PICK; print(_MAC_PICK)' > "$RUNNER_TEMP/picker.applescript"
  osacompile -o "$RUNNER_TEMP/picker.scpt" "$RUNNER_TEMP/picker.applescript"
  uv run --no-sync python -B tools/package_app.py "${args[@]}"
fi
archives=(dist/*-macos-arm64.tar.gz)
[[ ${#archives[@]} == 1 ]] || { echo "::error::缺少 macOS 便携包"; exit 1; }
for archive in "${archives[@]}"; do
  tar -xzf "$archive" -C "$RUNNER_TEMP"
  bundle="$RUNNER_TEMP/$(basename "$archive" .tar.gz)"
  [[ -x "$bundle/lau" && -x "$bundle/lau-web" ]]
  lipo "$bundle/lau" -verify_arch arm64
  if [[ "$(head -c 2 "$bundle/lau-web")" == '#!' ]]; then
    /bin/sh -n "$bundle/lau-web"
  else
    # 旧版换页仍沿用原二进制入口，不可当作单程序包。
    [[ -f release-input/baseline.json ]]
    lipo "$bundle/lau-web" -verify_arch arm64
  fi
  native=("$bundle"/lib/pyvgmstream/_native*.so)
  [[ -f "${native[0]}" ]] || { echo "::error::$archive 缺少解码器"; exit 1; }
  # 解码器静态链接 Vorbis 和 Ogg，便携包应能脱离 Homebrew 运行。
  otool -l "${native[@]}" |
    awk '$1 == "cmd" { load = ($2 == "LC_LOAD_DYLIB") } load && $1 == "name" { print $2 }' |
    while read -r dep; do
      case "$dep" in
        */libvorbis*.dylib|*/libogg*.dylib) echo "::error::$archive 仍动态链接 $dep"; exit 1 ;;
        /usr/lib/*|/System/Library/*) continue ;;
        @executable_path/*) [[ -f "$bundle/${dep#@executable_path/}" ]] && continue ;;
      esac
      echo "::error::$archive 的解码依赖未随包提供 $dep"
      exit 1
    done
done

# 两种构建机交回完全相同的归档结构，统一由 GitHub 核对。
cd dist
files=(*.tar.gz)
[[ ${#files[@]} == 1 ]]
git rev-parse HEAD > source-commit.txt
shasum -a 256 "${files[@]}" > SHA256SUMS
zip -q -0 "$root/macos-arm-release.zip" "${files[@]}" source-commit.txt SHA256SUMS
