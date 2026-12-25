#!/usr/bin/env bash
# Prepares .build/ for tools/build_exe.sh: Python for Windows with the libraries,
# and Wine to run it. Nothing outside .build/ is touched. About 1.5 GB.
#
# Needs: Linux x86-64, curl, tar, uv (https://docs.astral.sh/uv).
# WINE=/path/to/wine takes your own Wine instead of downloading one.
set -euo pipefail

PYTHON="https://github.com/astral-sh/python-build-standalone/releases/download/20260901/cpython-3.12.14%2B20260901-x86_64-pc-windows-msvc-install_only.tar.gz"
PYTHON_SHA256=e90c1b6419da3bd812dd73bb3de40287a21abf153438147639ec5e20375ea93f
WINE_BUILD="https://github.com/Kron4ek/Wine-Builds/releases/download/11.0/wine-11.0-amd64-wow64.tar.xz"
WINE_SHA256=39574efa1132c3ca0d5c77dd2eddbe4a49cca0d6cc2c290ff4924493a1c40314

here="$(cd "$(dirname "$0")/.." && pwd)"
build="${PDF_TOOLS_BUILD:-$here/.build}"
mkdir -p "$build"
cd "$build"
rm -f made-from

fetch() {  # <address> <sha256> <file>
  [ -f "$3" ] || { curl -fL --retry 2 -o "$3.part" "$1"; mv "$3.part" "$3"; }
  echo "$2  $3" | sha256sum --check --quiet
}

fetch "$PYTHON" "$PYTHON_SHA256" python.tar.gz
rm -rf python
tar xzf python.tar.gz
# The exact files listed in the lock, by their hashes.
uv pip install --quiet --target python/Lib/site-packages \
  --python-platform x86_64-pc-windows-msvc --python-version 3.12 \
  --only-binary :all: --no-deps --require-hashes -r "$here/tools/windows.lock"

if [ -n "${WINE:-}" ]; then
  ln -sfn "$(readlink -f "$WINE")" wine
else
  fetch "$WINE_BUILD" "$WINE_SHA256" wine.tar.xz
  tar xJf wine.tar.xz
  ln -sfn wine-11.0-amd64-wow64/bin/wine wine
fi
cat "$here/tools/setup_build.sh" "$here/tools/windows.lock" | sha256sum > made-from
echo "Готово: $build"
