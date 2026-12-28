"""Interactive attach helper for the HD-2D pelican demo.

    $UPBGE_BIN apps/edu-commons/upbge_studio/assets/pelican_hd2d.blend \
        --python apps/edu-commons/upbge_studio/attach_pelican_component.py

Why this is a separate, *interactive* step: in UPBGE 0.50.1 every ``bpy.ops.logic.*``
operator (``python_component_register``, ``sensor_add``, ``controller_add``)
segfaults in ``--background`` mode — verified by probing the installed binary —
so ``build_pelican_hd2d.py`` can only store the binding on ``PelicanRider`` and
embed the script. This helper runs in the UI (launched by
``run_pelican_demo.sh``), registers the component, and prints the manual
two-click fallback if the operator refuses.
"""

from __future__ import annotations

import sys
from pathlib import Path

import bpy

COMPONENT_MODULE = "pelican_component"
COMPONENT_CLASS = "PelicanTelemetryComponent"


def _ensure_module_path() -> None:
    here = Path(__file__).resolve().parent
    for candidate in (str(here), str(here.parent / "src"), str(here.parents[2])):
        if candidate not in sys.path and Path(candidate).is_dir():
            sys.path.insert(0, candidate)


def _refresh_text() -> None:
    """Re-embed the component script so the .blend carries the current version."""
    source = Path(__file__).resolve().parent / "pelican_component.py"
    if not source.is_file():
        return
    existing = bpy.data.texts.get("pelican_component.py")
    if existing is not None:
        bpy.data.texts.remove(existing)
    text = bpy.data.texts.new("pelican_component.py")
    text.write(source.read_text(encoding="utf-8"))


def _manual_hint() -> None:
    print("[attach] manual fallback: select PelicanRider -> Object Properties -> Game ->")
    print(
        "[attach]   Python Component -> %s.%s, then press P."
        % (COMPONENT_MODULE, COMPONENT_CLASS)
    )


def main() -> int:
    rider = bpy.data.objects.get("PelicanRider")
    if rider is None:
        print("[attach] PelicanRider not found — open assets/pelican_hd2d.blend first")
        return 1
    _ensure_module_path()
    _refresh_text()
    # Make P start from HD2DCamera instead of a synthetic viewport camera.
    scene = getattr(bpy.context, "scene", None)
    if scene is not None and hasattr(scene, "jump_in_game_cam"):
        try:
            scene.jump_in_game_cam = True
        except Exception:
            pass

    existing = {component.name for component in getattr(rider.game, "components", [])}
    if COMPONENT_CLASS in existing:
        print("[attach] %s already attached to %s — press P to play" % (COMPONENT_CLASS, rider.name))
        return 0

    try:
        for obj in bpy.data.objects:
            obj.select_set(False)
        bpy.context.view_layer.objects.active = rider
        rider.select_set(True)
        result = bpy.ops.logic.python_component_register(
            component_name="%s.%s" % (COMPONENT_MODULE, COMPONENT_CLASS)
        )
    except Exception as exc:  # operator refused (context, missing bge, ...)
        print("[attach] could not register automatically: %s" % exc)
        _manual_hint()
        return 1

    print(
        "[attach] registered %s.%s on %s (%s)"
        % (COMPONENT_MODULE, COMPONENT_CLASS, rider.name, result)
    )
    print("[attach] press P in the 3D viewport: D pedal, A brake, SPACE hop, F glide, E ask.")
    return 0


if __name__ == "__main__":
    main()
