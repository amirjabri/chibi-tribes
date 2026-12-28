#!/usr/bin/env bash
# Build (if needed) and launch the HD-2D "pelican riding a bicycle" demo in UPBGE.
#
#   UPBGE_BIN="$HOME/opt/upbge/blender" apps/edu-commons/upbge_studio/run_pelican_demo.sh
#   ... --build-only     # just rebuild assets/pelican_hd2d.blend and exit
#
# Integrated Intel GPUs (HD 4000 = OpenGL 4.2) cannot run UPBGE's OpenGL 4.3+
# backend directly; the script detects that via glxinfo and exports
# LIBGL_ALWAYS_SOFTWARE=1 (Mesa llvmpipe). UPBGE_SOFTWARE_GL=1 forces it,
# UPBGE_SOFTWARE_GL=0 disables the check. Software GL also enables lite graphics:
# --window-geometry 0 0 800 450 plus DoF/EEVEE shadows off at play start
# (EDU_LITE_GRAPHICS=0 disables lite mode; UPBGE_WINDOW_GEOMETRY="sx sy w h"
# overrides the window geometry).
#
# Needs Terminal 2 running:  PYTHONPATH=apps/edu-commons/src:. python -m edu_commons.server_mount
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EDU_ROOT="$(cd "$HERE/.." && pwd)"          # apps/edu-commons
REPO_ROOT="$(cd "$EDU_ROOT/../.." && pwd)"  # repository root
BLEND="$HERE/assets/pelican_hd2d.blend"
BUILD_SCRIPT="$HERE/build_pelican_hd2d.py"
ATTACH_SCRIPT="$HERE/attach_pelican_component.py"

UPBGE_BIN="${UPBGE_BIN:-$HOME/opt/upbge/blender}"
if [[ ! -x "$UPBGE_BIN" ]]; then
  echo "run_pelican_demo: UPBGE binary not found at $UPBGE_BIN" >&2
  echo "install UPBGE 0.50+ and export UPBGE_BIN=/path/to/upbge/blender" >&2
  exit 2
fi

export EDU_SERVER_URL="${EDU_SERVER_URL:-http://127.0.0.1:8000}"
export EDU_COMMONS_SRC="$EDU_ROOT/src"
export PYTHONPATH="$EDU_ROOT/src:$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}"

if [[ "${1:-}" == "--build-only" ]]; then
  "$UPBGE_BIN" --background --python "$BUILD_SCRIPT"
  exit 0
fi

if [[ ! -f "$BLEND" ]]; then
  echo "run_pelican_demo: $BLEND missing — building it first"
  "$UPBGE_BIN" --background --python "$BUILD_SCRIPT"
fi

# UPBGE 0.50 (Blender 5.0) requires OpenGL 4.3 or newer. Integrated Intel chips
# such as the HD 4000 top out at OpenGL 4.2 on Mesa, so read the GL version the
# X server reports and fall back to Mesa llvmpipe (software GL 4.6) when the
# hardware driver is too old. UPBGE_SOFTWARE_GL=1 forces the fallback, =0 skips
# the check.
software_gl="${UPBGE_SOFTWARE_GL:-auto}"
gl_version=""
if [[ "$software_gl" != "0" ]]; then
  if [[ "$software_gl" == "1" ]]; then
    export LIBGL_ALWAYS_SOFTWARE=1
  elif command -v glxinfo >/dev/null 2>&1; then
    gl_version="$(glxinfo -B 2>/dev/null | sed -n 's/^[[:space:]]*Max core profile version:[[:space:]]*//p' | head -n 1 || true)"
    if [[ "$gl_version" =~ ^([0-9]+)\.([0-9]+) ]] &&
      (( BASH_REMATCH[1] < 4 || (BASH_REMATCH[1] == 4 && BASH_REMATCH[2] < 3) )); then
      export LIBGL_ALWAYS_SOFTWARE=1
    fi
  fi
fi
if [[ "${LIBGL_ALWAYS_SOFTWARE:-}" == "1" ]]; then
  export EDU_LITE_GRAPHICS="${EDU_LITE_GRAPHICS:-1}"
  echo "run_pelican_demo: hardware OpenGL ${gl_version:-<4.3/unavailable} — using Mesa llvmpipe (LIBGL_ALWAYS_SOFTWARE=1); UPBGE needs 4.3+"
fi

# Lite graphics turns DoF + EEVEE shadows off at play start (pelican_component.py
# reads EDU_LITE_GRAPHICS) and shrinks the window, cutting llvmpipe pixel work.
window_args=()
if [[ -n "${UPBGE_WINDOW_GEOMETRY:-}" ]]; then
  read -r -a geometry <<< "${UPBGE_WINDOW_GEOMETRY}"
  window_args=(--window-geometry "${geometry[@]}")
elif [[ "${EDU_LITE_GRAPHICS:-0}" == "1" ]]; then
  window_args=(--window-geometry 0 0 800 450)
fi

echo "run_pelican_demo: harness at $EDU_SERVER_URL"
echo "run_pelican_demo: opening $BLEND in UPBGE — press P in the 3D viewport to play"
echo "                  D pedal · A brake · SPACE hop · F glide · E ask the director"
if [[ "${EDU_LITE_GRAPHICS:-0}" == "1" ]]; then
  echo "run_pelican_demo: lite graphics on (${window_args[*]:-default window}) — DoF/shadows off; EDU_LITE_GRAPHICS=0 restores full bokeh"
fi
exec "$UPBGE_BIN" "${window_args[@]}" "$BLEND" --python "$ATTACH_SCRIPT"
