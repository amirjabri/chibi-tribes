"""UPBGE 0.50 Python Component: pelican-on-a-bicycle physics + telemetry.

Two layers, on purpose:

* :class:`PelicanSimState` — pure Python. Speed, wobble, pedalling cadence, hop
  physics, the throttled telemetry loop, and every bounded director action.
  **No** ``bpy``/``bge``: this is what the unit tests drive with a mock
  ``GameBridge``, so 100% of the game logic is testable without Blender.
* :class:`PelicanRuntime` / :class:`PelicanTelemetryComponent` — the thin
  ``bge``/``blf`` adapter. It reads the keyboard, forwards a
  :class:`PelicanInputs`, and paints the feedback: camera follow, sprite UV
  frame, ``KipuSun`` colour, and the ``blf`` HUD.

Importing this module outside UPBGE is supported: ``bge`` is optional, so the
module imports cleanly in CPython (tests), in the UPBGE editor (component
inspection, where ``bge`` has no ``__component__``) and in the game player.

Controls: ``D``/``Right`` pedal, ``A``/``Left`` brake, ``SPACE`` hop,
``E`` ask the Harbor Director now, ``F`` gentle glide / rest.
"""

from __future__ import annotations

import math
import os
import sys
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

try:  # only present inside the UPBGE player; absent in the editor, --background and CPython
    import bge
except ImportError:  # pragma: no cover - exercised by every non-game import
    bge = None


def _ensure_sdk_on_path() -> None:
    """Make ``import edu_sdk`` / ``import edu_commons`` work inside UPBGE's Python."""
    candidates: list[str] = []
    env_src = os.environ.get("EDU_COMMONS_SRC")
    if env_src:
        candidates.append(env_src)
    here = Path(__file__).resolve()
    if len(here.parents) >= 2:
        candidates.append(str(here.parents[1] / "src"))  # apps/edu-commons/src
    if len(here.parents) >= 4:
        candidates.append(str(here.parents[3]))  # repository root (for ``core``)
    for candidate in candidates:
        if candidate and candidate not in sys.path and Path(candidate).is_dir():
            sys.path.insert(0, candidate)


_ensure_sdk_on_path()

from edu_commons.game_gateway import DIRECTOR_ACTIONS  # noqa: E402
from edu_sdk import (  # noqa: E402  (pure stdlib, ships next to the package)
    DEFAULT_TIMEOUT_S,
    GameBridge,
)

MAX_SPEED = 9.0
PEDAL_ACCEL = 3.4
BRAKE_DECEL = 6.0
COAST_DRAG = 0.55
GLIDE_DECEL = 0.9
GLIDE_MIN_SPEED = 1.2
TAILWIND_BOOST = 2.5
TAILWIND_SECONDS = 3.0
GUST_DRAG = 3.0
GUST_SECONDS = 2.0
TRICKSTER_SECONDS = 1.5
BREEZE_SECONDS = 4.0
HOP_IMPULSE = 4.6
GRAVITY = 10.5
OVERPEDAL_SECONDS = 3.0
WALKWAY_RADIUS = 24.0


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


@dataclass
class PelicanInputs:
    """One frame of intent, already resolved from keys."""

    forward: bool = False
    brake: bool = False
    hop: bool = False
    ask: bool = False
    rest: bool = False


@dataclass
class PelicanSimState:
    """The whole game: physics, telemetry throttling and director actions."""

    bridge: Any = None
    student_id: str = "demo"
    telemetry_interval_s: float = 2.0
    mock_mode: bool = False

    speed: float = 0.0
    distance_m: float = 0.0
    wobble: float = 0.0
    cadence: float = 0.0
    pedal_phase: int = 0
    overpedal_streak_s: float = 0.0
    hop_height: float = 0.0
    hop_velocity: float = 0.0
    fish_collected: int = 0
    fish_streak: int = 0
    heat: float = 0.5
    reserves: float = 0.5
    fallow_locked: bool = False
    mode: str = "ACTIVE"
    hud_note: str = ""
    last_action: str = ""
    last_line: str = ""
    last_speaker: str = ""
    last_mood: str = ""
    ticks_since_action: int = 0
    active_belief: str = ""
    expected_delta: dict[str, str] = field(default_factory=dict)
    last_surprise_l2: float = 0.0
    last_regime: str = ""
    last_hypothesis_verdict: str = ""
    tailwind_s: float = 0.0
    gust_s: float = 0.0
    trickster_s: float = 0.0
    breeze_s: float = 0.0
    time_s: float = 0.0
    events_sent: int = 0
    directors_asked: int = 0
    since_telemetry_s: float = 0.0
    overpedal_latched: bool = False
    was_rest: bool = False
    was_ask: bool = False

    # -- telemetry -------------------------------------------------------
    def telemetry_context(self) -> dict[str, Any]:
        """The compact context sent with every telemetry event and NPC turn."""
        return {
            "cadence": round(self.cadence, 3),
            "distance_m": round(self.distance_m, 3),
            "fallow_locked": bool(self.fallow_locked),
            "fish_collected": int(self.fish_collected),
            "heat": round(self.heat, 4),
            "mode": self.mode,
            "overpedal_streak": round(self.overpedal_streak_s, 3),
            "reserves": round(self.reserves, 4),
            "speed": round(self.speed, 4),
            "wobble": round(self.wobble, 4),
        }

    def self_node_dict(self) -> dict[str, Any]:
        """The compact second-order self-node attached to outbound traffic."""
        return {
            "active_belief": self.active_belief[:120],
            "expected_delta": {
                str(key): str(value)
                for key, value in sorted(self.expected_delta.items())[:3]
            },
            "fallow_locked": bool(self.fallow_locked),
            "heat": round(float(self.heat), 4),
            "last_action": self.last_action,
            "last_mood": self.last_mood,
            "reserves": round(float(self.reserves), 4),
            "ticks_since_action": int(self.ticks_since_action),
        }

    def _absorb_reply(self, reply: Mapping[str, Any]) -> None:
        """Adopt the director reply's self-referential fields for the next tick."""
        mood = reply.get("mood")
        if isinstance(mood, str) and mood.strip():
            self.last_mood = " ".join(mood.split())[:48]
        belief = reply.get("belief_update")
        if isinstance(belief, str) and belief.strip():
            self.active_belief = " ".join(belief.split())[:120]
        delta = reply.get("expected_delta")
        if isinstance(delta, Mapping):
            clean: dict[str, str] = {}
            for key in sorted(delta, key=str):
                if len(clean) >= 3:
                    break
                clean[str(key)] = str(delta[key])[:16]
            if clean:
                self.expected_delta = clean
        if "surprise_l2" in reply:
            try:
                self.last_surprise_l2 = round(
                    float(reply.get("surprise_l2") or 0.0), 4
                )
            except (TypeError, ValueError):
                pass
        regime = reply.get("regime")
        if isinstance(regime, str) and regime.strip():
            self.last_regime = regime.strip()[:48]
        verdict = reply.get("prev_hypothesis_verdict")
        if isinstance(verdict, str) and verdict.strip():
            self.last_hypothesis_verdict = verdict.strip().upper()[:32]

    def _emit(self, kind: str, **fields: Any) -> None:
        self.events_sent += 1
        if self.bridge is not None:
            payload = dict(fields)
            payload["self_node"] = self.self_node_dict()
            try:
                self.bridge.emit_event(kind, **payload)
            except TypeError:
                # Older stand-in bridges may not accept the new self_node kwarg.
                self.bridge.emit_event(kind, **fields)

    def emit_telemetry(self) -> dict[str, Any]:
        """Send one ``game.telemetry`` record and ask the director for a turn."""
        context = self.telemetry_context()
        self._emit("game.telemetry", **{k: v for k, v in context.items() if k != "mode"})
        self.ask_director()
        return context

    def ask_director(self, player_action: str = "") -> None:
        """Queue a bounded director request (never blocks the frame)."""
        if self.bridge is None:
            return
        kwargs = {
            "speaker": "harbor_director",
            "context": self.telemetry_context(),
            "player_action": player_action or self.last_action,
            "allowed_actions": list(DIRECTOR_ACTIONS),
        }
        try:
            self.bridge.ask_npc(self_node=self.self_node_dict(), **kwargs)
        except TypeError:
            # Older stand-in bridges may not accept the new self_node kwarg.
            self.bridge.ask_npc(**kwargs)
        self.directors_asked += 1

    def _sync_kipu(self) -> None:
        """Adopt the harness's vitals — but only once it has answered at least once.

        ``GameBridge.kipu`` starts life at neutral defaults; taking those as
        truth would wipe a local lock (``FALLOW_BREEZE``, or a test's explicit
        ``fallow_locked=True``). ``stats()['events_sent']`` is the evidence that
        the harness has actually spoken.
        """
        if self.bridge is None:
            return
        try:
            stats = getattr(self.bridge, "stats", None)
            heard = bool(stats().get("events_sent", 0)) if callable(stats) else False
            if not heard:
                return
            self.heat = _clamp01(float(self.bridge.kipu("heat", self.heat)))
            self.reserves = _clamp01(float(self.bridge.kipu("reserves", self.reserves)))
            self.fallow_locked = bool(self.bridge.kipu("fallow_locked", self.fallow_locked))
        except Exception:  # a broken bridge must never stop the game loop
            pass

    # -- director actions -------------------------------------------------
    def _hop(self, impulse: float = HOP_IMPULSE) -> bool:
        """Start a hop if the wheels are on the boardwalk."""
        if self.hop_height > 0.0 or self.hop_velocity > 0.0:
            return False
        self.hop_velocity = float(impulse)
        return True

    def apply_action(self, action: str, line: str = "", speaker: str = "") -> None:
        """Apply one bounded director action to the bike and the HUD."""
        name = str(action or "").upper()
        if name not in DIRECTOR_ACTIONS:
            self.hud_note = "unknown action %r" % (action,)
            return
        self.last_action = name
        self.ticks_since_action = 0
        if line:
            self.last_line = str(line)[:140]
        if speaker:
            self.last_speaker = str(speaker)
        if name == "CHEER":
            self.hud_note = "cheer"
            self.wobble = _clamp01(self.wobble - 0.05)
        elif name == "TAILWIND":
            self.tailwind_s = TAILWIND_SECONDS
            self.speed = min(MAX_SPEED + TAILWIND_BOOST, self.speed + TAILWIND_BOOST)
            self.hud_note = "tailwind"
        elif name == "GUST":
            self.gust_s = GUST_SECONDS
            self.wobble = _clamp01(self.wobble + 0.15)
            self.hud_note = "gust"
        elif name == "TRICKSTER_BUMP":
            self.trickster_s = TRICKSTER_SECONDS
            self.wobble = _clamp01(self.wobble + 0.35)
            self.speed = max(0.0, self.speed - 0.5)
            self.hud_note = "trickster bump"
        elif name == "FISH_DROP":
            self.fish_streak += 1
            self.fish_collected += 1
            self._hop(0.75 * HOP_IMPULSE)
            self.hud_note = "fish drop"
        elif name == "FALLOW_BREEZE":
            self.breeze_s = BREEZE_SECONDS
            self.mode = "FALLOW_BREEZE"
            self.wobble = _clamp01(self.wobble - 0.2)
            self.hud_note = "sea-breeze glide"

    # -- the frame --------------------------------------------------------
    def tick(self, dt: float, inputs: PelicanInputs | None = None) -> dict[str, Any]:
        """Advance one frame: physics, telemetry throttle, director poll."""
        dt = max(0.0, min(0.25, float(dt)))
        inputs = inputs or PelicanInputs()
        self.time_s = round(self.time_s + dt, 6)
        self.ticks_since_action = min(9999, self.ticks_since_action + 1)
        self._sync_kipu()

        for timer in ("tailwind_s", "gust_s", "trickster_s", "breeze_s"):
            value = getattr(self, timer)
            if value > 0.0:
                setattr(self, timer, round(max(0.0, value - dt), 6))

        gliding = self.fallow_locked or self.breeze_s > 0.0
        if gliding:
            self.mode = "FALLOW_BREEZE"
            # Sea-breeze glide: no pedalling, coast down, shed every wobble.
            self.speed = max(
                min(GLIDE_MIN_SPEED, self.speed), self.speed - GLIDE_DECEL * dt
            )
            self.overpedal_streak_s = 0.0
            self.wobble = _clamp01(self.wobble - 0.9 * dt)
        else:
            self.mode = "ACTIVE"
            if inputs.forward:
                boost = 1.5 if self.tailwind_s > 0.0 else 0.0
                self.speed += (PEDAL_ACCEL + boost) * dt
                self.overpedal_streak_s += dt
            else:
                self.overpedal_streak_s = max(0.0, self.overpedal_streak_s - 2.0 * dt)
            if inputs.brake:
                self.speed -= BRAKE_DECEL * dt
                self.overpedal_streak_s = 0.0
            self.speed -= COAST_DRAG * dt * (0.4 if inputs.forward else 1.0)
            if self.gust_s > 0.0:
                self.speed -= GUST_DRAG * dt
            self.speed = min(MAX_SPEED + TAILWIND_BOOST, max(0.0, self.speed))
            wobble_gain = (0.08 if inputs.forward else 0.0) + self.speed * 0.01
            if self.gust_s > 0.0:
                wobble_gain += 0.30
            if self.trickster_s > 0.0:
                wobble_gain += 0.20
            self.wobble = _clamp01(self.wobble + (wobble_gain - 0.30) * dt)

        # F: gentle glide / rest — edge-triggered, cools the KIPU graph.
        if inputs.rest and not self.was_rest:
            self._emit(
                "game.rest",
                heat=round(self.heat, 4),
                reserves=round(self.reserves, 4),
                speed=round(self.speed, 4),
            )
            self.heat = max(0.0, self.heat - 0.15)
            self.reserves = min(1.0, self.reserves + 0.04)
            self.speed = max(0.0, self.speed - 1.5)
            self.hud_note = "gentle glide"
            self.breeze_s = max(self.breeze_s, 1.5)
        self.was_rest = bool(inputs.rest)

        # E: ask the Harbor Director a question right now.
        if inputs.ask and not self.was_ask:
            self.ask_director(player_action="manual ask")
        self.was_ask = bool(inputs.ask)

        # SPACE: hop (only from the ground), reported as ``game.jump``.
        if inputs.hop and self._hop():
            self._emit(
                "game.jump",
                hop_height=round(self.hop_height, 4),
                speed=round(self.speed, 4),
                wobble=round(self.wobble, 4),
            )
        if self.hop_velocity != 0.0 or self.hop_height > 0.0:
            self.hop_height += self.hop_velocity * dt
            self.hop_velocity -= GRAVITY * dt
            if self.hop_height <= 0.0:
                self.hop_height = 0.0
                self.hop_velocity = 0.0

        # overpedalling: three seconds of continuous pedalling raises heat once.
        if (
            not gliding
            and self.overpedal_streak_s >= OVERPEDAL_SECONDS
            and not self.overpedal_latched
        ):
            self.overpedal_latched = True
            self.heat = min(1.0, self.heat + 0.12)
            self.reserves = max(0.0, self.reserves - 0.04)
            self._emit("game.overpedal", **self.telemetry_context())
        if self.overpedal_streak_s < 0.5:
            self.overpedal_latched = False

        self.distance_m = round(self.distance_m + self.speed * dt, 4)
        self.pedal_phase = int(self.distance_m * 0.85) % 4
        self.cadence = round(min(3.0, self.speed / MAX_SPEED * 3.0), 4)

        # the automatic telemetry loop: one record + one director turn per interval
        self.since_telemetry_s += dt
        if self.since_telemetry_s >= self.telemetry_interval_s:
            self.since_telemetry_s = 0.0
            self.emit_telemetry()

        # drain whatever the harness said since the last frame
        if self.bridge is not None:
            try:
                replies = self.bridge.poll()
            except Exception:
                replies = []
            for reply in replies:
                if isinstance(reply, Mapping) and reply.get("action"):
                    self.apply_action(
                        str(reply["action"]),
                        str(reply.get("line", "")),
                        str(reply.get("speaker", "")),
                    )
                    self._absorb_reply(reply)
        return self.telemetry_context()


# ---------------------------------------------------------------------------
# The thin bge / blf adapter
# ---------------------------------------------------------------------------


def _delta_time() -> float:
    """Seconds since the last frame (falls back to 1/60 outside the player)."""
    if bge is None:
        return 1.0 / 60.0
    try:
        getter = getattr(bge.logic, "getDeltaTime", None)
        if getter is not None:
            dt = float(getter())
            if dt > 0.0:
                return min(0.25, dt)
    except Exception:
        pass
    return 1.0 / 60.0


def _draw_hud_line(blf: Any, x: float, y: float, text: str) -> None:
    """Draw one HUD line, tolerating the blf signature across Blender versions."""
    try:
        blf.size(0, 18)
    except Exception:
        try:
            blf.size(18, 72)
        except Exception:
            pass
    try:
        blf.color(0, 1.0, 0.96, 0.86, 1.0)
    except Exception:
        try:
            blf.color(1.0, 0.96, 0.86, 1.0)
        except Exception:
            pass
    try:
        blf.position(0, x, y, 0.0)
        blf.draw(0, text)
    except Exception:
        pass


class PelicanRuntime:
    """Owns one :class:`PelicanSimState` and paints its feedback into the scene."""

    CAMERA_OFFSET_X = 1.5

    def __init__(self, owner: Any, args: Mapping[str, Any] | None = None) -> None:
        self.owner = owner
        self.scene = getattr(owner, "scene", None)
        settings = dict(args or {})
        self.settings = settings
        self.hud_registered = False
        student_id = str(settings.get("student_id", "demo"))
        interval = float(settings.get("telemetry_interval_s", 2.0) or 2.0)
        mock_mode = bool(settings.get("mock_mode", False))
        # The default 2.5s is fine for a local 4B model; a cloud dev bridge needs
        # more headroom. The env var wins because UPBGE always passes the UI arg
        # default (2.5) in ``args``.
        timeout_s = float(
            os.environ.get("EDU_GAME_TIMEOUT_S")
            or settings.get("timeout_s")
            or DEFAULT_TIMEOUT_S
        )
        # Software GL (Mesa llvmpipe on an Intel HD 4000) is fast enough for the
        # game loop only if the heaviest EEVEE passes are off; run_pelican_demo.sh
        # sets EDU_LITE_GRAPHICS=1 whenever it exports LIBGL_ALWAYS_SOFTWARE=1.
        self.lite_graphics = any(
            str(value).strip().lower() in ("1", "true", "yes", "on")
            for value in (
                settings.get("lite_graphics"),
                os.environ.get("EDU_LITE_GRAPHICS", ""),
            )
        )
        server_url = str(
            settings.get("server_url")
            or os.environ.get("EDU_SERVER_URL")
            or "http://127.0.0.1:8000"
        )
        try:
            self.bridge = GameBridge(
                student_id=student_id,
                server_url=server_url,
                mock_mode=mock_mode,
                timeout_s=timeout_s,
            )
        except Exception as exc:  # bad URL / id: keep playing, just locally
            print("[pelican] bridge disabled (%s) — running in mock mode" % exc)
            self.bridge = GameBridge(student_id="demo", mock_mode=True)
            mock_mode = True
        self.sim = PelicanSimState(
            bridge=self.bridge,
            student_id=student_id,
            telemetry_interval_s=interval,
            mock_mode=mock_mode,
        )

    # -- lifecycle --------------------------------------------------------
    def start(self) -> None:
        scene = self.scene
        if scene is not None:
            try:
                scene.post_draw = [self.draw]
                self.hud_registered = True
            except Exception:
                self.hud_registered = False
            try:
                camera = self._find("HD2DCamera")
                if (
                    camera is not None
                    and getattr(scene, "active_camera", None) is not camera
                ):
                    scene.active_camera = camera
            except Exception:
                pass
        self._apply_lite_graphics()

    def _apply_lite_graphics(self) -> None:
        """Disable camera DoF + EEVEE shadows for a software-GL playtest.

        The saved ``.blend`` keeps the full f/1.8 bokeh look; this runs at play
        start only when lite graphics is on (llvmpipe / EDU_LITE_GRAPHICS=1).
        In the player ``self.scene`` is a KX_Scene (no camera/eevee attributes);
        the bpy scene holds the render settings and camera data.
        """
        if not self.lite_graphics:
            return
        scenes: list[Any] = []
        if self.scene is not None:
            scenes.append(self.scene)
        try:
            import bpy

            bpy_scene = bpy.context.scene
            if bpy_scene is not None and bpy_scene is not self.scene:
                scenes.append(bpy_scene)
        except Exception:
            pass
        notes: list[str] = []
        for scene in scenes:
            camera = getattr(scene, "camera", None) or getattr(
                scene, "active_camera", None
            )
            if camera is None and scene is self.scene:
                camera = self._find("HD2DCamera")
            for holder in (camera, getattr(camera, "data", None)):
                dof = getattr(holder, "dof", None)
                if dof is not None and hasattr(dof, "use_dof"):
                    try:
                        dof.use_dof = False
                        if "DoF off" not in notes:
                            notes.append("DoF off")
                    except Exception:
                        pass
                    break
            eevee = getattr(scene, "eevee", None)
            if eevee is not None and hasattr(eevee, "use_shadows"):
                try:
                    eevee.use_shadows = False
                    if "shadows off" not in notes:
                        notes.append("shadows off")
                except Exception:
                    pass
        if notes:
            print("[pelican] lite graphics: %s" % ", ".join(notes))

    def update(self) -> None:
        inputs = self.read_inputs()
        self.sim.tick(_delta_time(), inputs)
        self.apply_visuals()

    def dispose(self) -> None:
        scene = self.scene
        if scene is not None and self.hud_registered:
            try:
                scene.post_draw = []
            except Exception:
                pass
        self.hud_registered = False
        if self.bridge is not None:
            try:
                self.bridge.close()
            except Exception:
                pass

    # -- input ------------------------------------------------------------
    def read_inputs(self) -> PelicanInputs:
        if bge is None:
            return PelicanInputs()
        try:
            events = bge.logic.keyboard.events
            active = (bge.logic.KX_INPUT_ACTIVE, bge.logic.KX_INPUT_JUST_ACTIVATED)

            def down(*names: str) -> bool:
                for name in names:
                    key = getattr(bge.events, name, None)
                    if key is not None and events[key] in active:
                        return True
                return False

            return PelicanInputs(
                forward=down("DKEY", "RIGHTARROWKEY"),
                brake=down("AKEY", "LEFTARROWKEY"),
                hop=down("SPACEKEY"),
                ask=down("EKEY"),
                rest=down("FKEY"),
            )
        except Exception:
            return PelicanInputs()

    # -- visuals ----------------------------------------------------------
    def _find(self, name: str) -> Any:
        scene = self.scene
        if scene is None:
            return None
        objects = getattr(scene, "objects", None)
        if objects is None:
            return None
        try:
            found = objects.get(name)
            if found is not None:
                return found
        except Exception:
            pass
        try:
            return objects[name]
        except Exception:
            pass
        try:
            for obj in objects:
                if getattr(obj, "name", None) == name:
                    return obj
        except Exception:
            pass
        return None

    def apply_visuals(self) -> None:
        rider = self._find("PelicanRider")
        camera = self._find("HD2DCamera")
        if rider is not None:
            try:
                rider.worldPosition.x = float(self.sim.distance_m)
                rider.worldPosition.z = float(self.sim.hop_height)
            except Exception:
                pass
        if camera is not None and rider is not None:
            try:
                camera.worldPosition.x = rider.worldPosition.x + self.CAMERA_OFFSET_X
            except Exception:
                pass
        self.apply_uv_frame(rider)
        self.apply_lighting()

    def apply_uv_frame(self, rider: Any = None) -> None:
        """Shift the sprite's UV window to ``pedal_phase / 4`` of the sheet.

        In the player the rider is a KX_GameObject: it has no ``material_slots``
        and its ``meshes[0].materials`` are KX_BlenderMaterial proxies without a
        node tree. The real bpy material (``PelicanSprite``) carries
        ``PelicanUV``, so ``bpy`` is the primary path there.
        """
        rider = rider if rider is not None else self._find("PelicanRider")
        trees: list[Any] = []
        try:
            for slot in getattr(rider, "material_slots", []) or []:
                tree = getattr(getattr(slot, "material", None), "node_tree", None)
                if tree is not None:
                    trees.append(tree)
        except Exception:
            pass
        if not trees:
            try:
                import bpy

                names = ["PelicanSprite"]
                try:
                    for mesh in rider.meshes:
                        for material in mesh.materials:
                            name = str(getattr(material, "name", ""))
                            if name.startswith("MA"):
                                name = name[2:]
                            if name and name not in names:
                                names.append(name)
                except Exception:
                    pass
                for name in names:
                    tree = getattr(bpy.data.materials.get(name), "node_tree", None)
                    if tree is not None:
                        trees.append(tree)
                        break
            except Exception:
                pass
        for tree in trees:
            try:
                for node in tree.nodes:
                    if node.name == "PelicanUV":
                        node.inputs["Location"].default_value[0] = 0.25 * float(
                            self.sim.pedal_phase
                        )
                        return
            except Exception:
                continue

    def apply_lighting(self) -> None:
        """Golden coast -> warm amber under heat -> twilight blue in fallow."""
        sim = self.sim
        gliding = sim.fallow_locked or sim.breeze_s > 0.0
        if gliding:
            colour = (0.55, 0.70, 1.00)
            energy = 2.2
        else:
            warmth = _clamp01(sim.heat)
            colour = (
                1.0,
                round(0.86 - 0.22 * warmth, 4),
                round(0.62 - 0.40 * warmth, 4),
            )
            energy = round(4.0 + 1.2 * warmth, 4)
        sun = self._find("KipuSun")
        lantern = self._find("PelicanLantern")
        sun_data = getattr(sun, "data", None) if sun is not None else None
        lantern_data = getattr(lantern, "data", None) if lantern is not None else None
        if sun_data is None or lantern_data is None:
            try:
                import bpy

                if sun_data is None:
                    sun_data = getattr(bpy.data.objects.get("KipuSun"), "data", None)
                if lantern_data is None:
                    lantern_data = getattr(
                        bpy.data.objects.get("PelicanLantern"), "data", None
                    )
            except Exception:
                pass
        if sun_data is not None:
            try:
                sun_data.color = colour
                sun_data.energy = energy
            except Exception:
                pass
        if lantern_data is not None:
            try:
                lantern_data.color = (0.70, 0.82, 1.0) if gliding else (1.0, 0.80, 0.55)
            except Exception:
                pass

    # -- HUD --------------------------------------------------------------
    @staticmethod
    def _hud_clip(text: str, limit: int = 68) -> str:
        """Keep every blf line inside the 800x450 lite window."""
        if len(text) <= limit:
            return text
        return text[: limit - 1].rstrip() + "…"

    def hud_lines(self) -> list[str]:
        """The three HUD lines: speed/distance/mode, KIPU vitals, director/self."""
        sim = self.sim
        gliding = sim.fallow_locked or sim.breeze_s > 0.0
        mode = "FALLOW BREEZE" if gliding else (sim.mode or "ACTIVE")
        lines = [
            "SPEED %.1f m/s   DIST %.1f m   MODE %s"
            % (sim.speed, sim.distance_m, mode),
            "KIPU  reserves %.2f   heat %.2f%s"
            % (sim.reserves, sim.heat, "   [FALLOW LOCK]" if sim.fallow_locked else ""),
        ]
        if (
            sim.last_regime
            or sim.last_hypothesis_verdict
            or sim.last_surprise_l2 > 0.0
        ):
            detail = "%s | err=%.2f | %s" % (
                sim.last_regime or "UNKNOWN",
                sim.last_surprise_l2,
                sim.last_hypothesis_verdict or "NONE",
            )
        elif sim.last_action:
            detail = "%s%s" % (
                sim.last_action,
                " | " + sim.last_line if sim.last_line else "",
            )
        else:
            detail = "(waiting for a turn)"
        lines.append("DIRECTOR %s" % detail)
        return [self._hud_clip(line) for line in lines]

    def draw(self) -> None:
        try:
            import blf
        except Exception:
            return
        try:
            height = int(bge.render.getWindowHeight())
        except Exception:
            height = 720
        y = height - 30
        for index, line in enumerate(self.hud_lines()):
            _draw_hud_line(blf, 20, y - index * 26, line)


# ---------------------------------------------------------------------------
# The UPBGE Python Component
# ---------------------------------------------------------------------------

_RUNTIME: PelicanRuntime | None = None

# Inside the UPBGE player ``import bge`` succeeds and a Python Component must
# subclass ``bge.types.KX_PythonComponent`` or the engine rejects it with
# "is not a KX_PythonComponent subclass". The editor, --background and CPython
# cannot import ``bge`` at all, so ``object`` is the fallback there.
if bge is not None and hasattr(getattr(bge, "types", None), "KX_PythonComponent"):
    _COMPONENT_BASE: Any = bge.types.KX_PythonComponent
else:
    _COMPONENT_BASE = object


def ensure_runtime(owner: Any, args: Mapping[str, Any] | None = None) -> PelicanRuntime:
    """One runtime per game session, whichever entry point starts first."""
    global _RUNTIME
    if _RUNTIME is None:
        _RUNTIME = PelicanRuntime(owner, args)
        _RUNTIME.start()
    return _RUNTIME


def shutdown_runtime() -> None:
    """Dispose the session runtime (used by ``dispose()`` and by the bootstrap)."""
    global _RUNTIME
    if _RUNTIME is not None:
        _RUNTIME.dispose()
        _RUNTIME = None


class PelicanTelemetryComponent(_COMPONENT_BASE):
    """UPBGE Python Component: attach to ``PelicanRider`` (or just press P)."""

    args = OrderedDict(
        [
            ("student_id", "demo"),
            ("server_url", "http://127.0.0.1:8000"),
            ("telemetry_interval_s", 2.0),
            ("timeout_s", DEFAULT_TIMEOUT_S),
            ("lite_graphics", False),
            ("mock_mode", False),
        ]
    )

    def start(self, args: Any = None) -> None:
        try:
            settings = dict(args or {})
        except Exception:
            settings = {}
        self._runtime = ensure_runtime(self.object, settings)

    def update(self) -> None:
        runtime = getattr(self, "_runtime", None) or _RUNTIME
        if runtime is not None:
            runtime.update()

    def dispose(self) -> None:
        runtime = getattr(self, "_runtime", None) or _RUNTIME
        if runtime is not None:
            runtime.dispose()
        self._runtime = None
        globals()["_RUNTIME"] = None


__all__ = [
    "PelicanInputs",
    "PelicanRuntime",
    "PelicanSimState",
    "PelicanTelemetryComponent",
    "ensure_runtime",
    "shutdown_runtime",
]

