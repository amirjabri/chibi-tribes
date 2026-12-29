"""The harness HTTP surface: ``/api/health``, ``/api/kipu/*``, ``/api/game/*``.

Tier 3B. This is the only module in the Option-A stack that is allowed a
third-party import (FastAPI for the ASGI surface); everything it calls —
KIPU reducer, game gateway, advisory, archive, LLM worker — is stdlib on top
of ``core.harness``.

Design rules that come straight from the charter:

* **Loopback only.** ``main()`` refuses to bind anything but ``127.0.0.1`` /
  ``localhost`` / ``::1``; ``docs_url``/``redoc_url`` are disabled so an
  airgapped image never fetches Swagger UI from a CDN.
* **Bounded.** Every director turn returns one action from a fixed enum and one
  line of at most 140 characters; every telemetry numeric is clamped.
* **Evidence first.** Telemetry events and director turns are appended to
  ``sim_archive.jsonl`` before the reply is sent.

Run it with::

    PYTHONPATH=apps/edu-commons/src:. python -m edu_commons.server_mount
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from fastapi import Body, FastAPI, HTTPException, Query

from core.harness.charter import CharterViolation

from .dream_cycle import load_learned_priors, run_dream_cycle
from .edu_kipu_reducer import (
    POSTURE_FALLOW,
    EduKipuReducer,
    EventSchemaError,
    reducer_from_manifest,
)
from .game_gateway import (
    DIRECTOR_ACTIONS,
    grade_expected_delta,
    handle_npc_turn,
    kipu_event_for,
    normalize_telemetry,
)
from .jepa_advisory import SelfReferentialWorldModel, advisory_for
from .jepa_sidecar import JepaSidecarClient, sidecar_client_from_env
from .manifest_schema import EduCartridgeManifest, load_manifest
from .sim_archive import (
    SimArchive,
    record_director_turn,
    record_game_event,
    record_self_turn,
)
from .tribal_circle import TribalCircle, consolidate_tribe

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MAX_STUDENTS = 64
HISTORY_LIMIT = 64


class TooManyStudents(CharterViolation):
    """The demo harness caps how many saves it keeps in memory."""


def kipu_view(reducer: EduKipuReducer) -> dict[str, Any]:
    """The compact KIPU payload every endpoint returns."""
    return {
        "fallow_locked": reducer.posture == POSTURE_FALLOW,
        "heat": round(reducer.heat, 6),
        "kula_pulses": reducer.kula_pulses,
        "posture": reducer.posture,
        "reserves": round(reducer.reserves, 6),
        "tick": reducer.tick,
    }


@dataclass
class ServerState:
    """In-memory state for the demo harness (one KIPU graph per student)."""

    manifest: EduCartridgeManifest
    archive: SimArchive
    transport: Any = None
    jepa_client: Any = None
    reducers: dict[str, EduKipuReducer] = field(default_factory=dict)
    histories: dict[str, list[dict[str, float]]] = field(default_factory=dict)
    world_model: SelfReferentialWorldModel = field(
        default_factory=SelfReferentialWorldModel
    )
    self_turns: dict[str, dict[str, Any]] = field(default_factory=dict)
    tribes: dict[str, TribalCircle] = field(default_factory=dict)
    saves_dir: Path = field(default_factory=lambda: Path.home() / "edu-commons-saves")
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reducer(self, student_id: str) -> EduKipuReducer:
        with self.lock:
            existing = self.reducers.get(student_id)
            if existing is not None:
                return existing
            if len(self.reducers) >= MAX_STUDENTS:
                raise TooManyStudents(
                    "the harness keeps at most %d student graphs in memory" % MAX_STUDENTS
                )
            fresh = reducer_from_manifest(self.manifest)
            self.reducers[student_id] = fresh
            return fresh

    def remember(self, student_id: str, view: Mapping[str, Any]) -> None:
        with self.lock:
            history = self.histories.setdefault(student_id, [])
            history.append(
                {"heat": float(view["heat"]), "reserves": float(view["reserves"])}
            )
            if len(history) > HISTORY_LIMIT:
                del history[:-HISTORY_LIMIT]

    def history_for(self, student_id: str) -> list[dict[str, float]]:
        with self.lock:
            return list(self.histories.get(student_id, []))

    def reset(self, student_id: str) -> EduKipuReducer:
        with self.lock:
            fresh = reducer_from_manifest(self.manifest)
            self.reducers[student_id] = fresh
            self.histories[student_id] = []
            self.world_model.reset(student_id)
            self.self_turns.pop(student_id, None)
            return fresh

    def tribe(self, student_id: str) -> TribalCircle:
        with self.lock:
            existing = self.tribes.get(student_id)
            if existing is not None:
                return existing
            if len(self.tribes) >= MAX_STUDENTS:
                raise TooManyStudents(
                    "the harness keeps at most %d tribal circles in memory"
                    % MAX_STUDENTS
                )
            circle = TribalCircle(
                student_id=student_id,
                saves_dir=self.saves_dir,
                manifest=self.manifest,
                sidecar_client=self.jepa_client,
            )
            self.tribes[student_id] = circle
            return circle

    def reset_tribe(self, student_id: str) -> TribalCircle:
        with self.lock:
            existing = self.tribes.get(student_id)
            if existing is not None:
                existing.sidecar_client = self.jepa_client
                existing.reset()
                return existing
            if len(self.tribes) >= MAX_STUDENTS:
                raise TooManyStudents(
                    "the harness keeps at most %d tribal circles in memory"
                    % MAX_STUDENTS
                )
            circle = TribalCircle(
                student_id=student_id,
                saves_dir=self.saves_dir,
                manifest=self.manifest,
                sidecar_client=self.jepa_client,
            )
            self.tribes[student_id] = circle
            return circle


def create_app(
    manifest: EduCartridgeManifest | None = None,
    archive: SimArchive | None = None,
    transport: Any = None,
    env: Mapping[str, str] | None = None,
    *,
    jepa_client: Any = None,
    sidecar_client: Any = None,
    jepa_sidecar_url: str | None = None,
    sidecar_url: str | None = None,
) -> FastAPI:
    """Build the FastAPI app. ``transport`` is injectable for tests."""
    manifest = manifest or load_manifest()
    archive = archive or SimArchive(env=env)
    env_map = dict(env or {})
    saves_override = env_map.get("EDU_SAVES_DIR")
    saves_dir = (
        Path(saves_override)
        if saves_override
        else Path(archive.path).parent
    )
    env_combined = {**os.environ, **env_map}
    resolved_jepa = (
        jepa_client if jepa_client is not None else sidecar_client
    )
    if resolved_jepa is None:
        explicit_url = jepa_sidecar_url or sidecar_url
        if explicit_url:
            try:
                timeout = float(
                    env_combined.get("EDU_JEPA_TIMEOUT_S", "0.75") or 0.75
                )
                resolved_jepa = JepaSidecarClient(
                    str(explicit_url), timeout_s=timeout
                )
            except (TypeError, ValueError):
                resolved_jepa = None
        else:
            resolved_jepa = sidecar_client_from_env(env_combined)
    state = ServerState(
        manifest=manifest,
        archive=archive,
        transport=transport,
        jepa_client=resolved_jepa,
        saves_dir=saves_dir,
    )
    app = FastAPI(
        title="edu-commons harness",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.harness = state

    def _student(student_id: str) -> str:
        if not isinstance(student_id, str) or not student_id or len(student_id) > 48:
            raise HTTPException(status_code=400, detail="invalid student_id")
        return student_id

    def _apply(student_id: str, event: Mapping[str, Any]):
        reducer = state.reducer(student_id)
        try:
            outcome = reducer.apply(dict(event))
        except EventSchemaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        view = kipu_view(reducer)
        state.remember(student_id, view)
        return outcome.to_canonical_dict(), view

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "archive": str(archive.path),
            "director_actions": list(DIRECTOR_ACTIONS),
            "manifest_digest": manifest.digest(),
            "status": "ok",
            "students": sorted(state.reducers),
        }

    @app.get("/api/kipu/state")
    def kipu_state(student_id: str = Query("demo")) -> dict[str, Any]:
        student_id = _student(student_id)
        view = kipu_view(state.reducer(student_id))
        return {"kipu": view, "student_id": student_id}

    @app.post("/api/kipu/event")
    def kipu_event(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        student_id = _student(str(payload.get("student_id", "demo")))
        event = {
            key: payload[key]
            for key in ("kind", "magnitude", "peer_count", "concept_tag")
            if key in payload
        }
        outcome, view = _apply(student_id, event)
        archive.append(
            {"event": event, "kind": "kipu_event", "kipu": view, "student_id": student_id}
        )
        return {"kipu": view, "ok": True, "outcome": outcome, "student_id": student_id}

    @app.post("/api/kipu/reset")
    def kipu_reset(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        body = payload or {}
        student_id = _student(str(body.get("student_id", "demo")))
        view = kipu_view(state.reset(student_id))
        archive.append({"kind": "kipu_reset", "kipu": view, "student_id": student_id})
        return {"kipu": view, "ok": True, "student_id": student_id}

    @app.get("/api/kipu/advisory")
    def kipu_advisory(student_id: str = Query("demo")) -> dict[str, Any]:
        student_id = _student(student_id)
        reducer = state.reducer(student_id)
        history = state.history_for(student_id)
        advisory = advisory_for(
            manifest,
            reducer,
            reserve_history=[entry["reserves"] for entry in history[:-1]],
            heat_history=[entry["heat"] for entry in history[:-1]],
        )
        return {"advisory": advisory.to_canonical_dict(), "student_id": student_id}

    @app.post("/api/game/event")
    def game_event(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        student_id = _student(str(payload.get("student_id", "demo")))
        raw_event = payload.get("event")
        if not isinstance(raw_event, Mapping):
            raise HTTPException(status_code=400, detail="payload.event must be an object")
        telemetry = normalize_telemetry(raw_event)
        telemetry["kind"] = str(raw_event.get("kind", ""))
        try:
            kipu_evt = kipu_event_for(telemetry)
        except CharterViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        outcome = None
        if kipu_evt is None:
            view = kipu_view(state.reducer(student_id))
        else:
            outcome, view = _apply(student_id, kipu_evt)
        record_game_event(archive, student_id=student_id, event=dict(raw_event), kipu=view)
        return {
            "kipu": view,
            "kipu_applied": kipu_evt is not None,
            "ok": True,
            "outcome": outcome,
            "student_id": student_id,
        }

    @app.post("/api/game/npc")
    def game_npc(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        student_id = _student(str(payload.get("student_id", "demo")))
        reducer = state.reducer(student_id)
        context = normalize_telemetry(payload.get("context"))

        observation_result = state.world_model.observe(student_id, context, reducer)
        observation = observation_result["observation"]
        surprise_l2 = observation_result["surprise_l2"]
        drifted_dims = observation_result["drifted_dims"]
        actual_deltas = observation_result["actual_deltas"]
        regime = observation_result["regime"]

        previous = state.self_turns.get(student_id, {})
        hypothesis_verdict, hypothesis_reason = grade_expected_delta(
            previous.get("expected_delta", {}), actual_deltas
        )
        prev_hypothesis = {
            "verdict": hypothesis_verdict,
            "reason": hypothesis_reason,
            "prev_belief": previous.get("active_belief", ""),
        }

        raw_allowed = payload.get("allowed_actions")
        if isinstance(raw_allowed, (list, tuple)):
            scoring_actions = [
                str(name).upper()
                for name in raw_allowed
                if str(name).upper() in DIRECTOR_ACTIONS
            ]
        else:
            scoring_actions = list(DIRECTOR_ACTIONS)
        if not scoring_actions:
            scoring_actions = list(DIRECTOR_ACTIONS)
        counterfactuals = state.world_model.score_counterfactuals(
            observation, scoring_actions, reducer
        )

        learned_priors = load_learned_priors(student_id, state.saves_dir)
        self_node = (
            payload.get("self_node")
            if isinstance(payload.get("self_node"), Mapping)
            else {}
        )
        jepa_observation = {
            "observation": list(observation),
            "surprise_l2": surprise_l2,
            "drifted_dims": drifted_dims,
            "regime": regime,
            "regime_similarity": observation_result.get("regime_similarity", 0.0),
            "counterfactuals": counterfactuals,
        }
        enriched = dict(payload)
        enriched["jepa_observation"] = jepa_observation
        enriched["prev_hypothesis"] = prev_hypothesis
        enriched["learned_priors"] = learned_priors
        try:
            decision = handle_npc_turn(
                enriched,
                manifest=manifest,
                transport=state.transport,
                kipu_state=reducer,
            )
        except CharterViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        chosen_cf = next(
            (
                item
                for item in counterfactuals
                if item.get("action") == decision.action
            ),
            None,
        )
        cbf_ok = bool(chosen_cf.get("cbf_ok")) if chosen_cf is not None else False
        state.world_model.commit_prediction(
            student_id, decision.action, counterfactuals
        )
        decision_dict = decision.to_canonical_dict()
        turn_state = {
            "active_belief": decision.belief_update,
            "belief_update": decision.belief_update,
            "cbf_ok": cbf_ok,
            "drifted_dims": list(drifted_dims),
            "expected_delta": dict(decision.expected_delta),
            "hypothesis_reason": hypothesis_reason,
            "mood": decision.mood,
            "prev_hypothesis_verdict": hypothesis_verdict,
            "regime": regime,
            "surprise_l2": surprise_l2,
        }
        with state.lock:
            state.self_turns[student_id] = turn_state

        record_director_turn(
            archive,
            student_id=student_id,
            request=dict(payload),
            decision=decision_dict,
        )
        record_self_turn(
            archive,
            student_id=student_id,
            action=decision.action,
            actual_deltas=actual_deltas,
            belief_update=decision.belief_update,
            cbf_ok=cbf_ok,
            drifted_dims=list(drifted_dims),
            expected_delta=dict(decision.expected_delta),
            gate=decision.gate_action,
            hypothesis_reason=hypothesis_reason,
            line=decision.line,
            model_id=decision.model_id,
            mood=decision.mood,
            prev_hypothesis_verdict=hypothesis_verdict,
            regime=regime,
            self_node=dict(self_node),
            source=decision.source,
            surprise_l2=surprise_l2,
        )
        return {
            "ok": True,
            "student_id": student_id,
            **decision_dict,
            "belief_update": decision.belief_update,
            "cbf_ok": cbf_ok,
            "drifted_dims": list(drifted_dims),
            "expected_delta": dict(decision.expected_delta),
            "hypothesis_reason": hypothesis_reason,
            "mood": decision.mood,
            "prev_hypothesis_verdict": hypothesis_verdict,
            "regime": regime,
            "self_node": dict(self_node),
            "surprise_l2": surprise_l2,
        }

    @app.get("/api/game/self_state")
    def game_self_state(student_id: str = Query("demo")) -> dict[str, Any]:
        student_id = _student(student_id)
        turn = state.self_turns.get(student_id, {})
        return {
            "student_id": student_id,
            "regime": turn.get("regime", ""),
            "last_surprise_l2": turn.get("surprise_l2", 0.0),
            "drifted_dims": list(turn.get("drifted_dims", [])),
            "active_belief": turn.get("active_belief", ""),
            "expected_delta": dict(turn.get("expected_delta", {})),
            "last_hypothesis_verdict": turn.get(
                "prev_hypothesis_verdict", "NONE"
            ),
            "learned_priors": load_learned_priors(student_id, state.saves_dir),
        }

    @app.post("/api/dream/consolidate")
    def dream_consolidate(
        payload: dict[str, Any] | None = Body(default=None),
    ) -> dict[str, Any]:
        body = payload or {}
        student_id = _student(str(body.get("student_id", "demo")))
        try:
            report = run_dream_cycle(student_id, state.saves_dir)
        except CharterViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "student_id": student_id, **report}

    @app.post("/api/tribe/step")
    def tribe_step(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        student_id = _student(str(payload.get("student_id", "demo")))
        try:
            circle = state.tribe(student_id)
        except CharterViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        context = payload.get("context")
        if context is not None and not isinstance(context, Mapping):
            raise HTTPException(
                status_code=400, detail="payload.context must be an object"
            )
        gift_to = payload.get("kula_gift_to")
        if gift_to is not None:
            gift_to = str(gift_to)
            if gift_to not in circle.kula_ledger.balances:
                raise HTTPException(
                    status_code=400, detail="unknown kula_gift_to"
                )
        gift_amount = payload.get("kula_gift_amount", 0.0)
        spatial_mode = payload.get("spatial_mode")
        if spatial_mode is not None and not isinstance(spatial_mode, bool):
            raise HTTPException(
                status_code=400,
                detail="payload.spatial_mode must be a boolean",
            )
        try:
            snapshot = circle.step(
                context=dict(context or {}),
                player_action=str(payload.get("player_action") or ""),
                llm_worker=None,
                saves_dir=state.saves_dir,
                student_id=student_id,
                kula_gift_to=gift_to,
                kula_gift_amount=(
                    float(gift_amount) if gift_amount is not None else 0.0
                ),
                transport=state.transport,
                spatial_mode=spatial_mode,
                player_pos=payload.get("player_pos"),
                player_move=payload.get("player_move"),
            )
        except (CharterViolation, TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "student_id": student_id, **snapshot}

    @app.get("/api/tribe/state")
    def tribe_state(student_id: str = Query("demo")) -> dict[str, Any]:
        student_id = _student(student_id)
        try:
            circle = state.tribe(student_id)
        except CharterViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "student_id": student_id,
            **circle.state_snapshot(),
        }

    @app.post("/api/tribe/state")
    def tribe_state_post(
        payload: dict[str, Any] | None = Body(default=None),
    ) -> dict[str, Any]:
        body = payload or {}
        return tribe_state(str(body.get("student_id", "demo")))

    @app.post("/api/tribe/dream")
    def tribe_dream(
        payload: dict[str, Any] | None = Body(default=None),
    ) -> dict[str, Any]:
        body = payload or {}
        student_id = _student(str(body.get("student_id", "demo")))
        circle = state.tribes.get(student_id)
        peer_reputation = None
        if circle is not None:
            peer_reputation = {
                organism_id: circle.organisms[
                    organism_id
                ].peer_reputation_snapshot()
                for organism_id in circle.organisms
            }
        try:
            report = consolidate_tribe(
                student_id,
                state.saves_dir,
                sidecar_client=state.jepa_client,
                peer_reputation=peer_reputation,
            )
        except CharterViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "student_id": student_id, **report}

    @app.post("/api/tribe/reset")
    def tribe_reset(
        student_id: str | None = Query(default=None),
        payload: dict[str, Any] | None = Body(default=None),
    ) -> dict[str, Any]:
        body = payload or {}
        raw_id = student_id if student_id is not None else body.get("student_id", "demo")
        student_id = _student(str(raw_id))
        try:
            circle = state.reset_tribe(student_id)
        except CharterViolation as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "reset": True,
            "student_id": student_id,
            **circle.state_snapshot(),
        }

    return app


app = create_app()


def main(argv: list[str] | None = None) -> int:
    """``python -m edu_commons.server_mount`` — loopback uvicorn only."""
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(
        description="Run the edu-commons harness API (loopback only)."
    )
    parser.add_argument("--host", default=os.environ.get("EDU_SERVER_HOST", DEFAULT_HOST))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("EDU_SERVER_PORT", DEFAULT_PORT))
    )
    args = parser.parse_args(argv)
    if args.host not in LOOPBACK_HOSTS:
        raise CharterViolation(
            "airgap_enforced: refusing to bind %r (loopback only)" % (args.host,)
        )
    uvicorn.run(app, host=args.host, port=int(args.port), log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["ServerState", "TooManyStudents", "app", "create_app", "kipu_view", "main"]