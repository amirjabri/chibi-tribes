"""Interactive attach helper for the Spatial Tribal Clearing.

    $UPBGE_BIN apps/edu-commons/upbge_studio/tribal_clearing.blend \
        --python apps/edu-commons/upbge_studio/attach_tribal_clearing_component.py

UPBGE 0.50.1 logic operators cannot run in ``--background`` mode, so the
headless builder stores metadata + embedded text and this helper registers the
component in the interactive UI (the same proven pattern as the pelican demo).
"""

from __future__ import annotations

import sys
from pathlib import Path

import bpy

COMPONENT_MODULE = "tribal_clearing_component"
COMPONENT_CLASS = "ClearingTelemetryComponent"


def _ensure_module_path() -> None:
    here = Path(__file__).resolve().parent
    for candidate in (str(here), str(here.parent / "src"), str(here.parents[2])):
        if candidate not in sys.path and Path(candidate).is_dir():
            sys.path.insert(0, candidate)


def _refresh_text() -> None:
    source = Path(__file__).resolve().parent / "tribal_clearing_component.py"
    if not source.is_file():
        return
    existing = bpy.data.texts.get("tribal_clearing_component.py")
    if existing is not None:
        bpy.data.texts.remove(existing)
    text = bpy.data.texts.new("tribal_clearing_component.py")
    text.write(source.read_text(encoding="utf-8"))


def _manual_hint() -> None:
    print("[attach] manual fallback: select PlayerEntity -> Object Properties -> Game ->")
    print(
        "[attach]   Python Component -> %s.%s, then press P."
        % (COMPONENT_MODULE, COMPONENT_CLASS)
    )


def main() -> int:
    player = bpy.data.objects.get("PlayerEntity")
    if player is None:
        print("[attach] PlayerEntity not found — open tribal_clearing.blend first")
        return 1
    _ensure_module_path()
    _refresh_text()
    scene = getattr(bpy.context, "scene", None)
    if scene is not None and hasattr(scene, "jump_in_game_cam"):
        try:
            scene.jump_in_game_cam = True
        except Exception:
            pass

    existing = {component.name for component in getattr(player.game, "components", [])}
    if COMPONENT_CLASS in existing:
        print(
            "[attach] %s already attached to %s — press P to play"
            % (COMPONENT_CLASS, player.name)
        )
        return 0

    try:
        for obj in bpy.data.objects:
            obj.select_set(False)
        bpy.context.view_layer.objects.active = player
        player.select_set(True)
        result = bpy.ops.logic.python_component_register(
            component_name="%s.%s" % (COMPONENT_MODULE, COMPONENT_CLASS)
        )
    except Exception as exc:
        print("[attach] could not register automatically: %s" % exc)
        _manual_hint()
        return 1

    print(
        "[attach] registered %s.%s on %s (%s)"
        % (COMPONENT_MODULE, COMPONENT_CLASS, player.name, result)
    )
    print("[attach] press P in the 3D viewport: WASD/Arrows move, G gift nearest.")
    return 0


if __name__ == "__main__":
    main()