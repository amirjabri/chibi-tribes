"""Render a short HD-2D pelican clip from assets/pelican_hd2d.blend (headless).

    LIBGL_ALWAYS_SOFTWARE=1 $UPBGE_BIN --background \\
        apps/edu-commons/upbge_studio/assets/pelican_hd2d.blend \\
        --python apps/edu-commons/upbge_studio/render_pelican_clip.py

Blender 5.0 splits image/video output via ``image_settings.media_type``:
``VIDEO`` exposes ``FFMPEG`` (MPEG4/H264), so no external ffmpeg is needed.
llvmpipe budget: shadows off (3x cost), raytracing off, 2 TAA samples, DoF on.

Env knobs:
  CLIP_MODE=stills|video   stills renders CLIP_STILL_FRAMES to CLIP_STILLS_DIR
  CLIP_FPS=16  CLIP_SECONDS=4.0
  CLIP_W=640   CLIP_H=360   CLIP_SAMPLES=2
  CLIP_OUT=/path/clip.mp4   CLIP_STILLS_DIR=/tmp/pelican_stills
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # repository root
STUDIO = str(HERE)
for path in (STUDIO, str(ROOT / "apps" / "edu-commons" / "src"), str(ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from pelican_component import PelicanInputs, PelicanSimState  # noqa: E402

MODE = os.environ.get("CLIP_MODE", "video")
FPS = int(os.environ.get("CLIP_FPS", "16"))
SECONDS = float(os.environ.get("CLIP_SECONDS", "4.0"))
WIDTH = int(os.environ.get("CLIP_W", "640"))
HEIGHT = int(os.environ.get("CLIP_H", "360"))
SAMPLES = int(os.environ.get("CLIP_SAMPLES", "2"))
OUT = os.environ.get(
    "CLIP_OUT", str(HERE / "assets" / "pelican_hd2d_preview.mp4")
)
STILLS_DIR = os.environ.get("CLIP_STILLS_DIR", "/tmp/pelican_stills")
STILL_FRAMES = [
    int(x) for x in os.environ.get("CLIP_STILL_FRAMES", "1,14,24,36,58").split(",")
]


def build_states(frames: int) -> list[dict]:
    """Drive the real sim: pedal -> TAILWIND -> FISH_DROP hop -> cool glide."""
    dt = 1.0 / FPS
    sim = PelicanSimState(bridge=None)
    states: list[dict] = []
    for index in range(frames):
        t = index * dt
        if index == 10:
            sim.apply_action("TAILWIND")
        elif index == 20:
            sim.apply_action("FISH_DROP")
        elif index == int(FPS * 2.0):
            sim.apply_action("FALLOW_BREEZE")
        inputs = PelicanInputs(forward=t < 2.0)
        sim.tick(dt, inputs)
        gliding = sim.fallow_locked or sim.breeze_s > 0.0
        if gliding:
            colour, energy = (0.55, 0.70, 1.00), 2.2
        else:
            warmth = min(1.0, max(0.0, sim.heat))
            colour = (1.0, round(0.86 - 0.22 * warmth, 4), round(0.62 - 0.40 * warmth, 4))
            energy = round(4.0 + 1.2 * warmth, 4)
        states.append(
            {
                "distance": sim.distance_m,
                "hop": sim.hop_height,
                "phase": sim.pedal_phase,
                "colour": colour,
                "energy": energy,
                "gliding": gliding,
            }
        )
    return states


def uv_node(rider):
    for slot in rider.material_slots:
        material = slot.material
        if material is None or material.node_tree is None:
            continue
        for node in material.node_tree.nodes:
            if node.name == "PelicanUV":
                return node
    return None


def main() -> int:
    scene = bpy.context.scene
    rider = bpy.data.objects["PelicanRider"]
    camera = bpy.data.objects["HD2DCamera"]
    sun = bpy.data.objects["KipuSun"]
    uv = uv_node(rider)
    camera_offset_x = camera.location.x - rider.location.x

    frames = max(1, int(round(FPS * SECONDS)))
    states = build_states(frames)

    scene.render.resolution_x = WIDTH
    scene.render.resolution_y = HEIGHT
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.fps_base = 1.0
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    eevee = scene.eevee
    eevee.taa_render_samples = SAMPLES
    eevee.use_shadows = False  # 3x slower on llvmpipe
    if hasattr(eevee, "use_raytracing"):
        eevee.use_raytracing = False
    if hasattr(eevee, "use_volumetric_shadows"):
        eevee.use_volumetric_shadows = False
    camera.data.dof.use_dof = True  # cheap once raytracing is off
    camera.data.dof.focus_object = rider

    def apply_state(index: int) -> None:
        state = states[max(0, min(index, len(states) - 1))]
        rider.location.x = state["distance"]
        rider.location.z = state["hop"]
        camera.location.x = state["distance"] + camera_offset_x
        if uv is not None:
            uv.inputs["Location"].default_value[0] = 0.25 * float(state["phase"])
        sun.data.color = state["colour"]
        sun.data.energy = state["energy"]

    started = time.perf_counter()
    if MODE == "stills":
        os.makedirs(STILLS_DIR, exist_ok=True)
        if hasattr(scene.render.image_settings, "media_type"):
            scene.render.image_settings.media_type = "IMAGE"
        scene.render.image_settings.file_format = "PNG"
        for frame in STILL_FRAMES:
            apply_state(frame - 1)
            scene.frame_set(frame)
            scene.render.filepath = os.path.join(STILLS_DIR, "still_%04d.png" % frame)
            frame_start = time.perf_counter()
            bpy.ops.render.render(write_still=True)
            print(
                "STILL frame=%d %.2fs -> %s"
                % (frame, time.perf_counter() - frame_start, scene.render.filepath),
                flush=True,
            )
        print("STILLS done in %.1fs" % (time.perf_counter() - started), flush=True)
        return 0

    scene.frame_start = 1
    scene.frame_end = frames
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "VIDEO"
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = "HIGH"
    scene.render.ffmpeg.ffmpeg_preset = "GOOD"
    scene.render.ffmpeg.gopsize = 12
    scene.render.filepath = OUT

    def on_frame(scene_, depsgraph=None) -> None:
        index = scene_.frame_current - 1
        apply_state(index)
        if index == 0 or index == len(states) - 1 or index % 8 == 0:
            print(
                "FRAME %d/%d distance=%.2f hop=%.2f phase=%d"
                % (
                    scene_.frame_current,
                    frames,
                    states[index]["distance"],
                    states[index]["hop"],
                    states[index]["phase"],
                ),
                flush=True,
            )

    handler = bpy.app.handlers.frame_change_pre
    handler.append(on_frame)
    try:
        scene.frame_set(1)
        on_frame(scene)
        bpy.ops.render.render(animation=True)
    finally:
        if on_frame in handler:
            handler.remove(on_frame)
    print(
        "VIDEO done in %.1fs -> %s"
        % (time.perf_counter() - started, scene.render.filepath),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
