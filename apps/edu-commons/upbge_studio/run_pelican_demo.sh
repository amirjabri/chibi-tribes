#!/usr/bin/env bash
# Build (if needed) and launch the HD-2D "pelican riding a bicycle" demo in UPBGE.
#
#   UPBGE_BIN="$HOME/opt/upbge/blender" apps/edu-commons/upbge_studio/run_pelican_demo.sh
#   ... --build-only     # just rebuild assets/pelican_hd2d.blend and exit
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

echo "run_pelican_demo: harness at $EDU_SERVER_URL"
echo "run_pelican_demo: opening $BLEND in UPBGE — press P in the 3D viewport to play"
echo "                  D pedal · A brake · SPACE hop · F glide · E ask the director"
exec "$UPBGE_BIN" "$BLEND" --python "$ATTACH_SCRIPT"
