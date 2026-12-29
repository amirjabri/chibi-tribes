#!/usr/bin/env bash
# Build (if needed) and launch the 2.5D Spatial Tribal Clearing in UPBGE.
#
#   UPBGE_BIN="$HOME/opt/upbge/blender" apps/edu-commons/upbge_studio/run_tribal_clearing.sh
#   ... --build-only     # just rebuild tribal_clearing.blend and exit
#
# The default client timeout is 20s so OpenRouter round-trips are not clipped.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EDU_ROOT="$(cd "$HERE/.." && pwd)"          # apps/edu-commons
REPO_ROOT="$(cd "$EDU_ROOT/../.." && pwd)"  # repository root
BLEND="$HERE/tribal_clearing.blend"
BUILD_SCRIPT="$HERE/build_tribal_clearing.py"
ATTACH_SCRIPT="$HERE/attach_tribal_clearing_component.py"

UPBGE_BIN="${UPBGE_BIN:-$HOME/opt/upbge/blender}"
if [[ ! -x "$UPBGE_BIN" ]]; then
  echo "run_tribal_clearing: UPBGE binary not found at $UPBGE_BIN" >&2
  echo "install UPBGE 0.50+ and export UPBGE_BIN=/path/to/upbge/blender" >&2
  exit 2
fi

EDU_GAME_TIMEOUT_S="${EDU_GAME_TIMEOUT_S:-20}"
export EDU_GAME_TIMEOUT_S
export EDU_SERVER_URL="${EDU_SERVER_URL:-http://127.0.0.1:8000}"
export EDU_COMMONS_SRC="$EDU_ROOT/src"
export PYTHONPATH="$EDU_ROOT/src:$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}"

if [[ "${1:-}" == "--build-only" ]]; then
  "$UPBGE_BIN" --background --python "$BUILD_SCRIPT"
  exit 0
fi

if [[ ! -f "$BLEND" ]]; then
  echo "run_tribal_clearing: $BLEND missing — building it first"
  "$UPBGE_BIN" --background --python "$BUILD_SCRIPT"
fi

# Software-GL fallback for older Intel GPUs (same policy as the pelican demo).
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
  echo "run_tribal_clearing: hardware OpenGL ${gl_version:-<4.3/unavailable} — using Mesa llvmpipe (LIBGL_ALWAYS_SOFTWARE=1); UPBGE needs 4.3+"
fi

window_args=()
if [[ -n "${UPBGE_WINDOW_GEOMETRY:-}" ]]; then
  read -r -a geometry <<< "${UPBGE_WINDOW_GEOMETRY}"
  window_args=(--window-geometry "${geometry[@]}")
elif [[ "${EDU_LITE_GRAPHICS:-0}" == "1" ]]; then
  window_args=(--window-geometry 0 0 800 450)
fi

echo "run_tribal_clearing: harness at $EDU_SERVER_URL (timeout ${EDU_GAME_TIMEOUT_S}s)"
echo "run_tribal_clearing: opening $BLEND in UPBGE — press P to play"
echo "                  WASD/Arrows move · G gift nearest organism"
exec "$UPBGE_BIN" "${window_args[@]}" "$BLEND" --python "$ATTACH_SCRIPT"
