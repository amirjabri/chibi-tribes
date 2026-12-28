"""Headless UPBGE 0.50 / Blender 5.0 scene builder for the HD-2D pelican demo.

    $UPBGE_BIN --background --python apps/edu-commons/upbge_studio/build_pelican_hd2d.py

Builds the whole diorama from nothing and saves ``assets/pelican_hd2d.blend``:

* EEVEE (whatever the build calls it — 5.0 says ``BLENDER_EEVEE``), 60 FPS,
  1280x720, soft shadows.
* A 120 m boardwalk with plank seams every 2 m, guard posts and warm lantern
  globes, a teal ocean, low-poly islands and blocky clouds for parallax.
* ``KipuSun`` (golden hour) + ``PelicanLantern`` parented to the rider, so the
  KIPU heat / fallow changes are visible in the lighting.
* ``PelicanRider``: a 2.2 m vertical quad whose material samples the 4-frame
  sheet with ``Closest`` interpolation, cuts alpha with a ``GREATER_THAN 0.5``
  math node and uses ``surface_render_method = 'DITHERED'`` so the 2D sprite
  casts sharp 3D shadows. A ``Mapping`` node named ``PelicanUV`` lets the
  component slide the window across the four frames.
* ``HD2DCamera``: 65 mm, 3/4 elevated side view, depth of field focused on the
  rider at ``f/1.8`` — the tilt-shift miniature look.

Two UPBGE 0.50.1 quirks this script deliberately avoids, both discovered by
probing the installed binary:

* ``bpy.ops.wm.read_factory_settings`` re-registers ``bge_netlogic`` and
  **segfaults** in ``--background`` → the scene is cleared by removing
  datablocks directly.
* ``bpy.ops.logic.*`` (``sensor_add``, ``python_component_register``) crash
  without a UI context → the component is embedded as a text datablock and its
  metadata is stored on ``PelicanRider``; ``attach_pelican_component.py`` does
  the one-click register in interactive UPBGE.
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

from pelican_sprite_gen import generate_pelican_sheet  # noqa: E402

ASSETS = HERE / "assets"
SPRITE_PNG = ASSETS / "pelican_bike_sheet.png"
BLEND_PATH = ASSETS / "pelican_hd2d.blend"
COMPONENT_SCRIPT = HERE / "pelican_component.py"

DECK_START_X = -8.0
DECK_END_X = 112.0
PLANK_STEP = 2.0
POST_STEP = 6.0
RIDER_HEIGHT = 2.2
CAMERA_OFFSET = (1.5, -10.0, 4.2)

#: Warm wood / ocean / sky palette (RGB floats).
COLOURS = {
    "wood": (0.28, 0.17, 0.09),
    "wood_dark": (0.16, 0.09, 0.05),
    "wood_edge": (0.22, 0.13, 0.07),
    "ocean": (0.05, 0.30, 0.36),
    "island": (0.16, 0.24, 0.14),
    "cloud": (0.92, 0.90, 0.88),
    "lantern": (1.0, 0.72, 0.35),
    "sky": (0.95, 0.66, 0.42),
}


def _clear_scene() -> None:
    """Empty the file without ``read_factory_settings`` (which crashes UPBGE)."""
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
    """EEVEE under whatever identifier this Blender build uses."""
    available = list(bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys())
    for candidate in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        if candidate in available:
            return candidate
    return available[0] if available else "BLENDER_EEVEE"


def _configure_scene(scene) -> None:
    scene.render.engine = _pick_engine()
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.fps = 60
    scene.game_settings.fps = 60
    eevee = getattr(scene, "eevee", None)
    if eevee is not None:
        for attribute, value in (
            ("use_shadows", True),
            ("taa_render_samples", 32),
            ("shadow_ray_count", 2),
        ):
            if hasattr(eevee, attribute):
                try:
                    setattr(eevee, attribute, value)
                except Exception:
                    pass
    # Pressing P launches the game from the viewport perspective and UPBGE then
    # renders a synthetic __default__cam__ unless the viewport is in camera view.
    # This UPBGE flag makes game_pre switch to the game camera, so HD2DCamera is
    # the active camera from frame 1 (bge_netlogic registers it on load).
    if hasattr(scene, "jump_in_game_cam"):
        try:
            scene.jump_in_game_cam = True
        except Exception:
            pass


def _configure_world(scene) -> None:
    world = scene.world or bpy.data.worlds.new("HD2DWorld")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    background = next(
        (node for node in world.node_tree.nodes if node.bl_idname == "ShaderNodeBackground"),
        None,
    )
    if background is not None:
        background.inputs["Color"].default_value = (*COLOURS["sky"], 1.0)
        background.inputs["Strength"].default_value = 0.85


def _material(
    name: str,
    colour: tuple[float, float, float],
    *,
    roughness: float = 0.85,
    metallic: float = 0.0,
    emission_strength: float = 0.0,
):
    material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if material.node_tree is None:
        material.use_nodes = True
    principled = next(
        (n for n in material.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"),
        None,
    )
    if principled is not None:
        principled.inputs["Base Color"].default_value = (*colour, 1.0)
        principled.inputs["Roughness"].default_value = roughness
        principled.inputs["Metallic"].default_value = metallic
        if emission_strength > 0.0:
            principled.inputs["Emission Color"].default_value = (*colour, 1.0)
            principled.inputs["Emission Strength"].default_value = emission_strength
    return material


def _box(x0, y0, z0, x1, y1, z1):
    verts = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    return verts, faces


def _boxes_mesh(name: str, boxes, material, location=(0.0, 0.0, 0.0)):
    """One object built from many boxes (keeps the outliner readable)."""
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, ...]] = []
    for box in boxes:
        base = len(verts)
        box_verts, box_faces = _box(*box)
        verts.extend(box_verts)
        faces.extend(tuple(base + index for index in face) for face in box_faces)
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    return obj


# ---------------------------------------------------------------------------
# The diorama
# ---------------------------------------------------------------------------


def _build_boardwalk(scene) -> None:
    wood = _material("BoardwalkWood", COLOURS["wood"], roughness=0.8)
    dark = _material("BoardwalkSeam", COLOURS["wood_dark"], roughness=0.9)
    edge = _material("BoardwalkPost", COLOURS["wood_edge"], roughness=0.85)
    globe = _material(
        "LanternGlobe", COLOURS["lantern"], roughness=0.4, emission_strength=6.0
    )
    _boxes_mesh(
        "Boardwalk",
        [(DECK_START_X, -3.0, 0.0, DECK_END_X, 3.0, 0.18)],
        wood,
    )
    seams = []
    x = DECK_START_X
    while x <= DECK_END_X:
        seams.append((x - 0.04, -3.0, 0.18, x + 0.04, 3.0, 0.22))
        x += PLANK_STEP
    _boxes_mesh("PlankSeams", seams, dark)
    posts = []
    globes = []
    x = DECK_START_X + 2.0
    while x <= DECK_END_X - 2.0:
        posts.append((x - 0.12, 3.0, 0.18, x + 0.12, 3.24, 1.25))
        globes.append((x - 0.16, 2.90, 1.25, x + 0.16, 3.22, 1.57))
        x += POST_STEP
    _boxes_mesh("GuardPosts", posts, edge)
    _boxes_mesh("LanternGlobes", globes, globe)


def _build_sea_and_sky(scene) -> None:
    ocean = _material("Ocean", COLOURS["ocean"], roughness=0.12, metallic=0.0)
    island = _material("Island", COLOURS["island"], roughness=0.9)
    cloud = _material("Cloud", COLOURS["cloud"], roughness=1.0, emission_strength=0.3)
    _boxes_mesh("Ocean", [(-60.0, -90.0, -0.55, 160.0, 90.0, -0.40)], ocean)
    _boxes_mesh(
        "Islands",
        [
            (-22.0, -46.0, -0.40, -10.0, -34.0, 2.4),
            (26.0, -52.0, -0.40, 40.0, -38.0, 3.2),
            (74.0, -44.0, -0.40, 86.0, -32.0, 2.0),
        ],
        island,
    )
    _boxes_mesh(
        "Clouds",
        [
            (-30.0, -40.0, 13.0, -18.0, -36.0, 15.4),
            (4.0, -44.0, 15.0, 20.0, -38.0, 18.0),
            (42.0, -42.0, 12.0, 54.0, -37.0, 14.6),
            (80.0, -46.0, 16.0, 96.0, -40.0, 19.0),
        ],
        cloud,
    )


def _sprite_material(image):
    """Closest-neighbour sheet + alpha cutout + a UV window the game can slide."""
    material = bpy.data.materials.new("PelicanSprite")
    if material.node_tree is None:
        material.use_nodes = True
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    for node in list(nodes):
        nodes.remove(node)

    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (620, 0)
    principled = nodes.new("ShaderNodeBsdfPrincipled")
    principled.location = (320, 0)
    principled.inputs["Roughness"].default_value = 0.9
    cutout = nodes.new("ShaderNodeMath")
    cutout.name = "PelicanAlphaCutout"
    cutout.operation = "GREATER_THAN"
    cutout.inputs[1].default_value = 0.5
    cutout.location = (60, -180)
    texture = nodes.new("ShaderNodeTexImage")
    texture.name = "PelicanSheet"
    texture.image = image
    texture.interpolation = "Closest"
    texture.extension = "CLIP"
    texture.location = (-220, 0)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.name = "PelicanUV"
    mapping.vector_type = "POINT"
    mapping.inputs["Location"].default_value[0] = 0.0
    mapping.location = (-460, 0)
    coordinates = nodes.new("ShaderNodeTexCoord")
    coordinates.location = (-700, 0)

    links.new(coordinates.outputs["UV"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], texture.inputs["Vector"])
    links.new(texture.outputs["Color"], principled.inputs["Base Color"])
    links.new(texture.outputs["Alpha"], cutout.inputs[0])
    links.new(cutout.outputs["Value"], principled.inputs["Alpha"])
    links.new(principled.outputs["BSDF"], output.inputs["Surface"])

    # Blender 4.2+/5.0: DITHERED is the replacement for legacy Alpha Clip.
    if hasattr(material, "surface_render_method"):
        material.surface_render_method = "DITHERED"
    elif hasattr(material, "blend_method"):
        material.blend_method = "CLIP"
    return material


def _build_rider(scene, image):
    half_width = 1.1
    verts = [
        (-half_width, 0.0, 0.0),
        (half_width, 0.0, 0.0),
        (half_width, 0.0, RIDER_HEIGHT),
        (-half_width, 0.0, RIDER_HEIGHT),
    ]
    faces = [(0, 1, 2, 3)]
    uvs = [(0.0, 0.0), (0.25, 0.0), (0.25, 1.0), (0.0, 1.0)]
    mesh = bpy.data.meshes.new("PelicanRiderMesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    layer = mesh.uv_layers.new(name="UVMap")
    for loop_index, uv in enumerate(uvs):
        layer.data[loop_index].uv = uv
    mesh.materials.append(_sprite_material(image))
    rider = bpy.data.objects.new("PelicanRider", mesh)
    scene.collection.objects.link(rider)
    return rider


def _build_lights(scene, rider):
    sun_data = bpy.data.lights.new("KipuSun", "SUN")
    sun_data.energy = 4.0
    sun_data.color = (1.0, 0.86, 0.62)
    if hasattr(sun_data, "angle"):
        sun_data.angle = math.radians(6.0)
    sun = bpy.data.objects.new("KipuSun", sun_data)
    sun.rotation_euler = (math.radians(55.0), 0.0, math.radians(35.0))
    scene.collection.objects.link(sun)

    lantern_data = bpy.data.lights.new("PelicanLantern", "POINT")
    lantern_data.energy = 30.0
    lantern_data.color = (1.0, 0.80, 0.55)
    if hasattr(lantern_data, "shadow_soft_size"):
        lantern_data.shadow_soft_size = 0.4
    lantern = bpy.data.objects.new("PelicanLantern", lantern_data)
    lantern.location = (0.6, -1.4, 1.7)
    scene.collection.objects.link(lantern)
    lantern.parent = rider
    return sun, lantern


def _build_camera(scene, rider):
    camera_data = bpy.data.cameras.new("HD2DCamera")
    camera_data.lens = 65.0
    camera_data.dof.use_dof = True
    camera_data.dof.focus_object = rider
    camera_data.dof.aperture_fstop = 1.8
    camera = bpy.data.objects.new("HD2DCamera", camera_data)
    camera.location = CAMERA_OFFSET
    direction = Vector((0.0, 0.0, 0.55 * RIDER_HEIGHT)) - Vector(CAMERA_OFFSET)
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(camera)
    scene.camera = camera
    return camera


def _embed_component_metadata(rider) -> None:
    """Store the binding on the object and embed the script as a text datablock.

    UPBGE's ``logic.python_component_register`` operator segfaults without a UI
    context, so the headless build records everything needed and
    ``attach_pelican_component.py`` performs the register in interactive UPBGE.
    """
    rider["edu_component"] = "pelican_component.PelicanTelemetryComponent"
    rider["edu_component_args"] = json.dumps(
        {
            "lite_graphics": False,
            "mock_mode": False,
            "server_url": "http://127.0.0.1:8000",
            "student_id": "demo",
            "telemetry_interval_s": 2.0,
            "timeout_s": 2.5,
        },
        sort_keys=True,
    )
    rider["edu_controls"] = "D/Right pedal | A/Left brake | SPACE hop | E ask | F glide"
    if COMPONENT_SCRIPT.is_file():
        existing = bpy.data.texts.get("pelican_component.py")
        if existing is not None:
            bpy.data.texts.remove(existing)
        text = bpy.data.texts.new("pelican_component.py")
        text.write(COMPONENT_SCRIPT.read_text(encoding="utf-8"))


def build() -> dict:
    """Build the whole scene and save the ``.blend``."""
    ASSETS.mkdir(parents=True, exist_ok=True)
    sprite_path = generate_pelican_sheet(SPRITE_PNG)
    _clear_scene()
    scene = bpy.context.scene
    _configure_scene(scene)
    _configure_world(scene)

    image = bpy.data.images.load(str(sprite_path))
    image.name = "pelican_bike_sheet.png"
    try:
        image.pack()
    except Exception as exc:  # pragma: no cover - very old builds
        print("[pelican] could not pack the sprite sheet: %s" % exc)

    _build_boardwalk(scene)
    _build_sea_and_sky(scene)
    rider = _build_rider(scene, image)
    sun, lantern = _build_lights(scene, rider)
    camera = _build_camera(scene, rider)
    _embed_component_metadata(rider)

    saved = bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH))
    print(
        "[pelican] built engine=%s fps=%d objects=%d rider=%s camera=%s blend=%s saved=%s"
        % (
            scene.render.engine,
            scene.render.fps,
            len(bpy.data.objects),
            rider.name,
            camera.name,
            BLEND_PATH,
            "FINISHED" in saved,
        )
    )
    print(
        "[pelican] headless builds cannot register KX components in this UPBGE build;"
        " run upbge_studio/run_pelican_demo.sh (it attaches the component in the UI)."
    )
    return {
        "blend": BLEND_PATH,
        "camera": camera,
        "lantern": lantern,
        "objects": len(bpy.data.objects),
        "rider": rider,
        "sprite": sprite_path,
        "sun": sun,
    }


def main() -> int:
    build()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
