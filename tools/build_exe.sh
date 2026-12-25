#!/usr/bin/env bash
# Builds PDF-Tools.exe on Linux into dist/, after tools/setup_build.sh.
#
# Needs xvfb-run. PDF_TOOLS_MSVCP=/path/to/msvcp140.dll puts that file into the
# .exe, see PDF-Tools.spec for who may do so.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
build="$(cd "${PDF_TOOLS_BUILD:-$here/.build}" && pwd)"
if ! cat "$here/tools/setup_build.sh" "$here/tools/windows.lock" | sha256sum |
    cmp -s - "$build/made-from"; then
  echo "$build подготовлена не этой версией tools/setup_build.sh. Запустите его ещё раз."
  exit 1
fi
unset "${!PYTHON@}" "${!PYINSTALLER@}"
export WINEPREFIX="$build/prefix" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree,mshtml="
export PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=1
wine="$(readlink -f "$build/wine")"
[ -z "${PDF_TOOLS_MSVCP:-}" ] ||
  PDF_TOOLS_MSVCP="Z:$(readlink -f "$PDF_TOOLS_MSVCP" | tr / '\\')"
export PDF_TOOLS_MSVCP="${PDF_TOOLS_MSVCP:-}"

work="$(mktemp -d)"
# Wine's desktop outlives the screen of xvfb-run; the prefix is ours alone.
trap 'rm -rf "$work"; "$(dirname "$wine")/wineserver" -k 2>/dev/null || true' EXIT
rm -f "$here/dist/PDF-Tools.exe"  # an old one must not pass for the new one
cd "$here"
if ! xvfb-run -a "$wine" "$build/python/python.exe" -m PyInstaller --noconfirm \
    --distpath "Z:$here/dist" --workpath "Z:$work" "Z:$here/PDF-Tools.spec" \
    > "$build/build.log" 2>&1 || [ ! -f dist/PDF-Tools.exe ]; then
  tail -20 "$build/build.log"
  exit 1
fi
grep "^msvcp140.dll:" "$build/build.log"
sha256sum dist/PDF-Tools.exe
