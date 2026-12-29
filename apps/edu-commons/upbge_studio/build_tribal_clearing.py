"""Headless UPBGE 0.50 / Blender 5.0 builder for the 2.5D Spatial Clearing.

    $UPBGE_BIN --background --python apps/edu-commons/upbge_studio/build_tribal_clearing.py

Builds ``tribal_clearing.blend`` next to this script without any of the
operators that segfault in UPBGE 0.50.1 ``--background`` mode: no factory
reset, no logic operators. The component script is embedded as a text
datablock and its metadata is stored on ``PlayerEntity`` using the same
pattern as ``build_pelican_hd2d.py``.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

ASSETS = HERE
BLEND_PATH = HERE / "tribal_clearing.blend"
COMPONENT_SCRIPT = HERE / "tribal_clearing_component.py"

ARENA_RADIUS = 10.5
HEARTH_RADIUS = 2.6
HEARING_RADIUS = 6.5
PLAYER_POS = (0.0, -2.2, 0.55)
ORGANISM_POSITIONS = {
    "HarborKeeper": ("harbor_keeper", 2.2, 0.0, 0.65),
    "TideWeaver": ("tide_weaver", -1.6, 1.6, 0.65),
    "Seat6Trickster": ("seat6_trickster", -1.6, -1.6, 0.65),
}
NODE_POSITIONS = {
    "N": ("node_N", 0.0, 6.5),
    "S": ("node_S", 0.0, -6.5),
    "E": ("node_E", 6.5, 0.0),
    "W": ("node_W", -6.5, 0.0),
}
COLOURS = {
    "ground": (0.08, 0.13, 0.11),
    "hearth": (1.00, 0.68, 0.36),
    "player": (0.88, 0.94, 1.00),
    "harbor_keeper": (0.38, 0.85, 0.98),
    "tide_weaver": (1.00, 0.84, 0.36),
    "seat6_trickster": (0.92, 0.35, 0.98),
    "node": (0.42, 0.90, 0.55),
    "hearing_ring": (1.00, 0.82, 0.38),
    "sky": (0.02, 0.04, 0.055),
}


def _clear_scene() -> None:
    """Empty the file by removing datablocks directly (upbge-safe)."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for collection in list(bpy.data.collections):
        bpy.data.collections.remove(collection)
    for block in (
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.cameras,
        bpy.data.images,
        bpy.data.texts,
    ):
        for item in list(block):
            if item.users == 0:
                block.remove(item)


def _pick_engine() -> str:
    available = list(
        bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys()
    )
    for candidate in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        if candidate in available:
            return candidate
    return available[0] if available else "BLENDER_EEVEE"


def _configure_scene(scene) -> None:
    scene.render.engine = _pick_engine()
    scene.render.resolution_x = 800
    scene.render.resolution_y = 450
    scene.render.resolution_percentage = 100
    scene.render.fps = 60
    if hasattr(scene, "game_settings") and hasattr(scene.game_settings, "fps"):
        scene.game_settings.fps = 60
    if hasattr(scene, "jump_in_game_cam"):
        try:
            scene.jump_in_game_cam = True
        except Exception:
            pass


def _configure_world(scene) -> None:
    world = scene.world or bpy.data.worlds.new("ClearingWorld")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    background = next(
        (
            node
            for node in world.node_tree.nodes
            if node.bl_idname == "ShaderNodeBackground"
        ),
        None,
    )
    if background is not None:
        background.inputs["Color"].default_value = (*COLOURS["sky"], 1.0)
        background.inputs["Strength"].default_value = 0.55


def _material(
    name: str,
    colour: tuple[float, float, float],
    *,
    roughness: float = 0.82,
    metallic: float = 0.0,
    emission_strength: float = 0.0,
):
    material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if material.node_tree is None:
        material.use_nodes = True
    principled = next(
        (
            node
            for node in material.node_tree.nodes
            if node.bl_idname == "ShaderNodeBsdfPrincipled"
        ),
        None,
    )
    if principled is not None:
        principled.inputs["Base Color"].default_value = (*colour, 1.0)
        principled.inputs["Roughness"].default_value = roughness
        principled.inputs["Metallic"].default_value = metallic
        if emission_strength > 0.0:
            principled.inputs["Emission Color"].default_value = (*colour, 1.0)
            principled.inputs["Emission Strength"].default_value = emission_strength
    try:
        material.diffuse_color = (*colour, 1.0)
    except Exception:
        pass
    return material


def _disc(radius: float, segments: int = 64, z: float = 0.0):
    vertices = [(0.0, 0.0, z)]
    for index in range(segments):
        angle = (2.0 * math.pi * index) / segments
        vertices.append((radius * math.cos(angle), radius * math.sin(angle), z))
    faces = [
        (0, 1 + index, 1 + ((index + 1) % segments))
        for index in range(segments)
    ]
    return vertices, faces


def _ring(inner: float, outer: float, segments: int = 64, z: float = 0.0):
    vertices = []
    for index in range(segments):
        angle = (2.0 * math.pi * index) / segments
        vertices.append((inner * math.cos(angle), inner * math.sin(angle), z))
        vertices.append((outer * math.cos(angle), outer * math.sin(angle), z))
    faces = []
    for index in range(segments):
        nxt = (index + 1) % segments
        faces.append((2 * index, 2 * index + 1, 2 * nxt + 1, 2 * nxt))
    return vertices, faces


def _octahedron(radius: float = 0.45, height: float = 0.55):
    vertices = [
        (0.0, 0.0, height),
        (0.0, 0.0, -height),
        (radius, 0.0, 0.0),
        (0.0, radius, 0.0),
        (-radius, 0.0, 0.0),
        (0.0, -radius, 0.0),
    ]
    faces = [
        (0, 2, 3),
        (0, 3, 4),
        (0, 4, 5),
        (0, 5, 2),
        (1, 3, 2),
        (1, 4, 3),
        (1, 5, 4),
        (1, 2, 5),
    ]
    return vertices, faces


def _make_object(
    name: str,
    vertices,
    faces,
    material,
    location: tuple[float, float, float],
    *,
    scale: float = 1.0,
):
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    for polygon in mesh.polygons:
        polygon.use_smooth = False
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    if scale != 1.0:
        obj.scale = (scale, scale, scale)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _make_materials() -> dict[str, object]:
    materials = {
        "Mat_Ground": _material("Mat_Ground", COLOURS["ground"], roughness=1.0),
        "Mat_Hearth": _material(
            "Mat_Hearth", COLOURS["hearth"], roughness=0.45, emission_strength=2.5
        ),
        "Mat_Player": _material(
            "Mat_Player", COLOURS["player"], roughness=0.4, emission_strength=0.6
        ),
        "Mat_Org_HarborKeeper": _material(
            "Mat_Org_HarborKeeper",
            COLOURS["harbor_keeper"],
            roughness=0.45,
            emission_strength=0.8,
        ),
        "Mat_Org_TideWeaver": _material(
            "Mat_Org_TideWeaver",
            COLOURS["tide_weaver"],
            roughness=0.45,
            emission_strength=0.8,
        ),
        "Mat_Org_Seat6Trickster": _material(
            "Mat_Org_Seat6Trickster",
            COLOURS["seat6_trickster"],
            roughness=0.45,
            emission_strength=0.8,
        ),
        "Mat_Beacon_HarborKeeper": _material(
            "Mat_Beacon_HarborKeeper",
            COLOURS["harbor_keeper"],
            roughness=0.3,
            emission_strength=3.0,
        ),
        "Mat_Beacon_TideWeaver": _material(
            "Mat_Beacon_TideWeaver",
            COLOURS["tide_weaver"],
            roughness=0.3,
            emission_strength=3.0,
        ),
        "Mat_Beacon_Seat6Trickster": _material(
            "Mat_Beacon_Seat6Trickster",
            COLOURS["seat6_trickster"],
            roughness=0.3,
            emission_strength=3.0,
        ),
        "Mat_HearingRing": _material(
            "Mat_HearingRing",
            COLOURS["hearing_ring"],
            roughness=0.35,
            emission_strength=1.5,
        ),
    }
    for suffix, (_, _x, _y) in NODE_POSITIONS.items():
        materials["Mat_Node_%s" % suffix] = _material(
            "Mat_Node_%s" % suffix,
            COLOURS["node"],
            roughness=0.5,
            emission_strength=1.0,
        )
    return materials


def _build_clearing(scene, materials) -> dict[str, object]:
    ground_verts, ground_faces = _disc(ARENA_RADIUS, 64)
    _make_object(
        "ClearingGround",
        ground_verts,
        ground_faces,
        materials["Mat_Ground"],
        (0.0, 0.0, -0.05),
    )
    base_verts, base_faces = _disc(HEARTH_RADIUS, 48, z=0.0)
    _make_object(
        "HearthBase",
        base_verts,
        base_faces,
        materials["Mat_Hearth"],
        (0.0, 0.0, 0.0),
    )
    ring_verts, ring_faces = _ring(2.42, HEARTH_RADIUS, 64, z=0.04)
    _make_object(
        "HearthRing",
        ring_verts,
        ring_faces,
        materials["Mat_Hearth"],
        (0.0, 0.0, 0.0),
    )
    hearing_verts, hearing_faces = _ring(6.42, HEARING_RADIUS, 72, z=0.06)
    _make_object(
        "HearingRing",
        hearing_verts,
        hearing_faces,
        materials["Mat_HearingRing"],
        (0.0, 0.0, 0.0),
        scale=0.01,
    )

    node_mesh_verts, node_mesh_faces = _octahedron(0.32, 0.48)
    for suffix, (node_id, x, y) in NODE_POSITIONS.items():
        _make_object(
            "Node_%s" % suffix,
            node_mesh_verts,
            node_mesh_faces,
            materials["Mat_Node_%s" % suffix],
            (x, y, 0.55),
            scale=0.85,
        )

    player_verts, player_faces = _octahedron(0.34, 0.52)
    player = _make_object(
        "PlayerEntity",
        player_verts,
        player_faces,
        materials["Mat_Player"],
        PLAYER_POS,
        scale=0.9,
    )

    org_verts, org_faces = _octahedron(0.42, 0.62)
    for label, (organism_id, x, y, z) in ORGANISM_POSITIONS.items():
        object_name = "Org_%s" % label
        _make_object(
            object_name,
            org_verts,
            org_faces,
            materials["Mat_Org_%s" % label],
            (x, y, z),
            scale=0.85,
        )
        beacon_material = materials["Mat_Beacon_%s" % label]
        _make_object(
            "Beacon_%s" % label,
            node_mesh_verts,
            node_mesh_faces,
            beacon_material,
            (x, y, 2.1),
            scale=0.01,
        )

    sun_data = bpy.data.lights.new("ClearingSun", "SUN")
    sun_data.energy = 2.2
    sun_data.color = (1.0, 0.84, 0.62)
    sun = bpy.data.objects.new("ClearingSun", sun_data)
    sun.rotation_euler = (
        math.radians(55.0),
        0.0,
        math.radians(35.0),
    )
    scene.collection.objects.link(sun)

    hearth_data = bpy.data.lights.new("HearthLight", "POINT")
    hearth_data.energy = 24.0
    hearth_data.color = (1.00, 0.68, 0.36)
    if hasattr(hearth_data, "shadow_soft_size"):
        hearth_data.shadow_soft_size = 0.5
    hearth = bpy.data.objects.new("HearthLight", hearth_data)
    hearth.location = (0.0, 0.0, 2.5)
    scene.collection.objects.link(hearth)

    camera_data = bpy.data.cameras.new("ClearingCamera")
    camera_data.lens = 32.0
    camera = bpy.data.objects.new("ClearingCamera", camera_data)
    camera.location = (0.0, -14.8, 14.2)
    direction = Vector((0.0, 0.0, 0.0)) - Vector(camera.location)
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.jump_in_game_cam = True
    return {"camera": camera, "hearth": hearth, "player": player, "sun": sun}


def _embed_component_metadata(player) -> None:
    player["edu_component"] = (
        "tribal_clearing_component.ClearingTelemetryComponent"
    )
    player["edu_component_args"] = json.dumps(
        {
            "mock_mode": False,
            "poll_interval_s": 1.5,
            "server_url": "http://127.0.0.1:8000",
            "student_id": "clearing_demo",
            "timeout_s": 20.0,
        },
        sort_keys=True,
    )
    player["edu_controls"] = "WASD/Arrows move | G gift nearest"
    if COMPONENT_SCRIPT.is_file():
        existing = bpy.data.texts.get("tribal_clearing_component.py")
        if existing is not None:
            bpy.data.texts.remove(existing)
        text = bpy.data.texts.new("tribal_clearing_component.py")
        text.write(COMPONENT_SCRIPT.read_text(encoding="utf-8"))


def build() -> dict:
    """Build the whole clearing scene and save ``tribal_clearing.blend``."""
    _clear_scene()
    scene = bpy.context.scene
    _configure_scene(scene)
    _configure_world(scene)
    materials = _make_materials()
    built = _build_clearing(scene, materials)
    player = built["player"]
    _embed_component_metadata(player)
    saved = bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH))
    print(
        "[clearing] built engine=%s fps=%d resolution=%dx%d objects=%d player=%s camera=%s blend=%s saved=%s"
        % (
            scene.render.engine,
            scene.render.fps,
            scene.render.resolution_x,
            scene.render.resolution_y,
            len(bpy.data.objects),
            player.name,
            built["camera"].name,
            BLEND_PATH,
            "FINISHED" in saved,
        )
    )
    print(
        "[clearing] component metadata and embedded text written; the interactive"
        " launcher registers ClearingTelemetryComponent on PlayerEntity."
    )
    return {
        "blend": BLEND_PATH,
        "camera": built["camera"],
        "objects": len(bpy.data.objects),
        "player": player,
        "texts": [text.name for text in bpy.data.texts],
    }


def main() -> int:
    build()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
