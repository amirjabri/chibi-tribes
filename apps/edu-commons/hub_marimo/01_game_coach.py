import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _header(mo):
    mo.md(r"""
    # 01 · Game Coach — a PRIMM lab

    One student, one turn at a time:
    **INTERVIEW → PLAN → STEP_OFFER → PREDICT → VERIFY** →
    (`HINT_ESCALATE` | `TRICKSTER_FLIP` | `STEP_OFFER` | `FALLOW_LOCK` | `DREAM_CONSOLIDATE`).

    * **KIPU HUD** shows `reserves`, `heat` and the PRIMM posture. A hot or drained
      graph opens the **grace valve**: the line budget shrinks and the coach offers a
      creative 4-bar MML / sprite cooldown instead of the next hard milestone.
    * **VERIFY stays locked** until a non-empty prediction is recorded.
    * Student code is checked by `python_ast_gate` only. This notebook **never** calls
      `pyxel.run()` or `Ursina().run()` — games launch in a subprocess in Sprint 3.
    * The coach is the bounded local worker: loopback only, at most 15 code lines,
      one retry, then a deterministic clip, and a clean offline fallback when
      `llama-server` is not running.
    """)


@app.cell
def _setup():
    import copy
    import os
    import sys
    from pathlib import Path

    import marimo as mo

    _notebook_file = globals().get("__file__")
    notebook_dir = Path(_notebook_file).resolve().parent if _notebook_file else Path.cwd()
    app_root = notebook_dir.parent          # apps/edu-commons
    repo_root = app_root.parent.parent      # repository root
    for _candidate in (str(repo_root), str(app_root / "src")):
        if _candidate not in sys.path:
            sys.path.insert(0, _candidate)

    # A dev checkout has no /mnt/student_saves: point the writable zone at $HOME.
    os.environ.setdefault("EDU_SAVES_DIR", str(Path.home() / "edu-commons-saves"))

    from core.harness.edu_grammar_ext import (
        PrimSession,
        PrimState,
        TransitionBlocked,
    )
    from edu_commons.cognitive_planner import (
        LearningOutcome,
        apply_session_demurrage,
        grace_valve_advisory,
        plan_next_turn,
        record_learning_outcome,
    )
    from edu_commons.edu_kipu_reducer import reducer_from_manifest
    from edu_commons.llm_worker import LlmWorker
    from edu_commons.manifest_schema import CharterViolation, load_manifest
    from edu_commons.profile_store import (
        ProfileStore,
        apply_profile_priors_to_manifest,
        default_profile,
    )
    from edu_commons.verifiers.python_ast_gate import check_python_source

    FORBIDDEN_LAUNCH_CALLS = frozenset({"pyxel.run", "Ursina.run"})
    base_manifest = load_manifest()
    return (
        CharterViolation,
        FORBIDDEN_LAUNCH_CALLS,
        LlmWorker,
        PrimSession,
        PrimState,
        ProfileStore,
        TransitionBlocked,
        apply_profile_priors_to_manifest,
        apply_session_demurrage,
        base_manifest,
        check_python_source,
        copy,
        grace_valve_advisory,
        mo,
        plan_next_turn,
        reducer_from_manifest,
    )


@app.cell
def _profile_picker(mo):
    student_id = mo.ui.text(
        value="student-001",
        label="Student ID — the save slot lives in EDU_SAVES_DIR",
    )
    return (student_id,)


@app.cell
def _load_profile(ProfileStore, base_manifest, student_id):
    store = ProfileStore.from_manifest(base_manifest)
    load_error = ""
    try:
        profile = store.load(student_id.value)
    except Exception as exc:  # bad id, tampered save, unreadable slot
        profile = None
        load_error = str(exc)
    return load_error, profile


@app.cell
def _apply_priors(
    CharterViolation,
    apply_profile_priors_to_manifest,
    base_manifest,
    load_error,
    mo,
    profile,
):
    mo.stop(
        profile is None,
        mo.callout("No profile loaded: %s" % (load_error or "unknown error"), kind="danger"),
    )
    try:
        manifest = apply_profile_priors_to_manifest(profile, base_manifest)
        prior_note = "priors merged — fallow enter `%.2f`, release `%.2f`" % (
            manifest.tunable_charter.fallow_enter_reserves,
            manifest.tunable_charter.fallow_release_reserves,
        )
    except CharterViolation as exc:
        manifest = base_manifest
        prior_note = "prior rejected (%s) — base manifest kept" % exc
    mo.md("**Charter** — %s" % prior_note)
    return (manifest,)


@app.cell
def _kipu_state(manifest, mo, reducer_from_manifest):
    get_kipu, set_kipu = mo.state(reducer_from_manifest(manifest))
    return get_kipu, set_kipu


@app.cell
def _kipu_hud(get_kipu, grace_valve_advisory, manifest, mo):
    _kipu = get_kipu()
    kipu_snapshot = _kipu.to_cybernetic_graph_snapshot()
    reserves = kipu_snapshot.scalar("reserves")
    heat = kipu_snapshot.scalar("heat")
    posture = kipu_snapshot.posture
    advisory = grace_valve_advisory(manifest, kipu_snapshot)
    notice = (
        "  \n⚠️ **Grace valve open** — a lighter step, or a creative 4-bar MML / "
        "sprite cooldown, is on offer."
        if advisory
        else ""
    )
    mo.md(
        "**KIPU HUD** — reserves `%.2f` · heat `%.2f` · posture `%s`%s"
        % (reserves, heat, posture, notice)
    )
    return (advisory,)


@app.cell
def _session_state(
    PrimSession,
    apply_session_demurrage,
    copy,
    manifest,
    mo,
    profile,
):
    # Anti-labelling demurrage at session start, then a fresh PRIMM session.
    started_profile = apply_session_demurrage(copy.deepcopy(profile), manifest)
    get_session, set_session = mo.state(
        PrimSession(thresholds=manifest.fallow_thresholds())
    )
    return get_session, set_session, started_profile


@app.cell
def _session_status(get_session, mo):
    _session = get_session()
    open_milestone = (
        " · ⚠️ open milestone `%s`" % _session.open_milestone
        if _session.open_milestone
        else ""
    )
    mo.md(
        "**PRIMM** — state `%s` · milestone `%d` · choices `%d` · hint rung `%d`%s"
        % (
            _session.state.value,
            _session.milestone_index,
            len(_session.choices),
            _session.hint_rung,
            open_milestone,
        )
    )


@app.cell
def _interview(TransitionBlocked, copy, get_session, mo, set_session):
    choice_one = mo.ui.text(
        label="Design choice 1 (e.g. 'move first, clamp after')", full_width=True
    )
    choice_two = mo.ui.text(
        label="Design choice 2 (e.g. 'one small step per turn')", full_width=True
    )

    def _record_choices(_click):
        session = copy.deepcopy(get_session())
        for entry in (choice_one.value, choice_two.value):
            entry = entry.strip()
            if not entry:
                continue
            try:
                session.record_choice(entry)
            except TransitionBlocked:
                pass
        set_session(session)

    record_button = mo.ui.button(
        label="Record both choices (INTERVIEW)", on_click=_record_choices
    )
    mo.vstack([choice_one, choice_two, record_button])


@app.cell
def _plan(TransitionBlocked, copy, get_session, mo, set_session):
    def _request_plan(_click):
        session = copy.deepcopy(get_session())
        try:
            session.request_plan()
        except TransitionBlocked:
            pass
        set_session(session)

    plan_button = mo.ui.button(
        label="PLAN (unlocks after 2 recorded choices)", on_click=_request_plan
    )
    plan_button


@app.cell
def _prescription(
    advisory,
    get_kipu,
    get_session,
    manifest,
    mo,
    plan_next_turn,
    started_profile,
):
    _session = get_session()
    prescription = plan_next_turn(
        started_profile,
        manifest,
        get_kipu(),
        advisory_warning=advisory,
        seed=_session.turns,
    )
    mo.md(
        "**Coach directive (4 lines, exactly)**\n\n```\n%s\n```"
        % prescription.to_four_line_directive()
    )
    return (prescription,)


@app.cell
def _offer(
    TransitionBlocked,
    copy,
    get_session,
    mo,
    prescription,
    set_session,
):
    def _offer_step(_click):
        session = copy.deepcopy(get_session())
        try:
            session.offer_step("milestone-%d" % (session.milestone_index + 1))
        except TransitionBlocked:
            # A step is already open: PREDICT -> VERIFY must finish first.
            pass
        set_session(session)

    offer_button = mo.ui.button(
        label="Offer this milestone (STEP_OFFER · %s)" % prescription.primitive,
        on_click=_offer_step,
    )
    offer_button


@app.cell
def _predict(TransitionBlocked, copy, get_session, mo, set_session):
    prediction_box = mo.ui.text_area(
        label="Your prediction — required before VERIFY unlocks",
        rows=2,
        full_width=True,
    )

    def _record_prediction(_click):
        session = copy.deepcopy(get_session())
        try:
            session.record_prediction(prediction_box.value)
        except TransitionBlocked:
            pass
        set_session(session)

    predict_button = mo.ui.button(
        label="Record prediction (PREDICT)", on_click=_record_prediction
    )
    mo.vstack([prediction_box, predict_button])


@app.cell
def _verify(PrimState, TransitionBlocked, copy, get_session, mo, set_session):
    _session = get_session()
    verify_unlocked = _session.state is PrimState.PREDICT and bool(
        _session.prediction.strip()
    )

    def _enter_verify(_click):
        session = copy.deepcopy(get_session())
        try:
            session.enter_verify()
        except TransitionBlocked:
            pass
        set_session(session)

    verify_button = mo.ui.button(
        label="VERIFY (locked until a non-empty prediction is recorded)",
        disabled=not verify_unlocked,
        on_click=_enter_verify,
    )
    mo.vstack(
        [
            mo.md("Prediction on record: `%s`" % (_session.prediction or "— none yet —")),
            verify_button,
        ]
    )


@app.cell
def _verifier_inputs(mo):
    lab = mo.ui.dropdown(
        options=["python", "sympy", "z3"],
        value="python",
        label="Deterministic verifier for this turn",
    )
    submission = mo.ui.text_area(
        label="Student code / symbolic expression / logic formula",
        rows=4,
        full_width=True,
    )
    return lab, submission


@app.cell
def _grade(
    FORBIDDEN_LAUNCH_CALLS,
    check_python_source,
    lab,
    mo,
    prescription,
    submission,
):
    verdict = None
    grade_note = ""
    source = (submission.value or "").strip()
    if source:
        if lab.value == "python":
            verdict = check_python_source(
                submission.value,
                concept_tag=prescription.primitive,
                max_lines=prescription.max_code_lines,
                forbidden_calls=FORBIDDEN_LAUNCH_CALLS,
            )
        elif lab.value == "sympy":
            try:
                from edu_commons.verifiers.sympy_grader import grade_symbolic
            except ImportError as exc:  # sympy not installed here
                grade_note = "sympy is unavailable in this environment: %s" % exc
            else:
                verdict = grade_symbolic(
                    source,
                    "2*x + 3",
                    concept_tag=prescription.primitive,
                    mode="linear_params",
                    variable="x",
                )
        else:
            try:
                from edu_commons.verifiers.z3_logic_grader import grade_logic
            except ImportError as exc:  # z3-solver not installed here
                grade_note = "z3-solver is unavailable in this environment: %s" % exc
            else:
                verdict = grade_logic(
                    source,
                    "light or motion",
                    {"light": "bool", "motion": "bool"},
                    concept_tag=prescription.primitive,
                )
    if verdict is None:
        summary = grade_note or "Submit code above to get a deterministic verdict."
    else:
        summary = (
            "**VERIFIER** `%s` · passed=`%s` · violation=`%s` · code-diff `%s`\n\n%s"
            % (
                verdict.verifier,
                verdict.passed,
                verdict.violation_code,
                verdict.code_diff_ratio,
                verdict.counterexample_or_error or "no complaint",
            )
        )
    mo.md(summary)
    return (verdict,)


@app.cell
def _coach(LlmWorker, manifest, mo, prescription, verdict):
    if prescription.primitive in ("spatial_pattern", "causal_prediction"):
        lab_tag = "pyxel"
    elif prescription.primitive in ("symbolic_abstraction", "constraint_logic"):
        lab_tag = "sympy_z3"
    else:
        lab_tag = "python"
    worker = LlmWorker(manifest)  # loopback only; falls back offline if unreachable
    reply = worker.coach(prescription, lab_tag=lab_tag, verdict=verdict)
    mo.md(
        "**COACH** `%s` · gate=`%s` · lines=`%d` · retries=`%d`\n\n%s"
        % (
            reply.model_id,
            reply.gate_action,
            reply.code_line_count,
            reply.retries_used,
            reply.content,
        )
    )


@app.cell
def _trickster(TransitionBlocked, copy, get_session, mo, set_session):
    _session = get_session()
    trickster_ready = _session.state.value in (
        "HINT_ESCALATE",
        "STEP_OFFER",
        "PREDICT",
        "TRICKSTER_FLIP",
    )

    def _flip(_click):
        session = copy.deepcopy(get_session())
        try:
            session.request_trickster()
        except TransitionBlocked:
            pass
        set_session(session)

    flip_button = mo.ui.button(
        label="TRICKSTER_FLIP — flip the step and re-predict",
        disabled=not trickster_ready,
        on_click=_flip,
    )
    banner = (
        mo.callout(
            "TRICKSTER_FLIP — the step was flipped. Predict again before you run anything.",
            kind="warn",
        )
        if _session.state.value == "TRICKSTER_FLIP"
        else mo.md(
            "A trickster flip re-asks the same milestone with a twist; it never opens a new one."
        )
    )
    mo.vstack([flip_button, banner])


@app.cell
def _kipu_feedback(copy, get_kipu, mo, set_kipu, verdict):
    def _send_to_kipu(_click):
        reducer = copy.deepcopy(get_kipu())
        kind = (
            "concept_verified"
            if (verdict is not None and verdict.passed)
            else "tinker_step"
        )
        reducer.apply({"kind": kind, "magnitude": 1.0, "concept_tag": "coach"})
        set_kipu(reducer)

    feedback_button = mo.ui.button(
        label="Send this check to KIPU (verified → reserves up · tinker → heat up)",
        disabled=verdict is None,
        on_click=_send_to_kipu,
    )
    feedback_button


@app.cell
def _footer(mo):
    mo.md(r"""
    ---
    **Why the notebook never launches a game.** `python_ast_gate` refuses
    `pyxel.run()` and `Ursina().run()` by dotted callee (`forbidden_calls`), so student
    code is only ever *read*. Sprint 3 adds a headless subprocess launcher for Pyxel
    3.0.8, an ASGI mount (`server_mount.py`) and the Hearth SSE stream.

    **Saves.** The profile is written atomically to
    `<EDU_SAVES_DIR>/<student_id>/student_cognitive_profile.json`; path traversal,
    symlinks out of the save zone and tampered digests are all refused.
    """)


if __name__ == "__main__":
    app.run()
