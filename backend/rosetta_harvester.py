"""Rosetta harvester: blind, deterministic reconstruction of glyph traces.

What this proves
----------------
Given **only** a wordless pictographic formula (the string produced by
:func:`backend.glyphlang.serialize.serialize_state`), a decoder with nothing but
the public alphabet can recover:

* which party is binding,
* the operator sequence,
* a structural description whose TF-IDF cosine against the labelled description
  is measured by ``analyze.LexicalSpace`` — no model grades itself.

The decoder never receives a :class:`Triad`, a title, or a score.  This works
because ``score_holon`` is a pure function of ``stock`` and the four glyph keys
(``physics_verifier.slot_vector``), so the physics is *reconstructable*, not
merely re-readable.

Spend policy
------------
Offline by default: no HTTP client is constructed, no key is read.  Live mode
requires an explicit ``--max-calls N`` and refuses to exceed it, because a
harvester that can quietly spend is a harvester nobody audits.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .mediation.analyze import LexicalSpace
from .glyphlang.cot import plan_steps, run_trace
from .glyphlang.physics_verifier import evaluate_triad_physics
from .glyphlang.presets import PRESETS, get_preset
from .glyphlang.radical_grammar import (
    GLYPHS,
    RADICALS,
    STOCK_MAX,
    STOCK_MIN,
    WAZN,
    Holon,
    Triad,
    clamp_stock,
)
from .glyphlang.serialize import (
    SEP,
    VESSEL_ORDER,
    describe_state,
    describe_vessel,
    quantise_stock,
    serialize_state,
    state_digest,
    state_tuple,
)

ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = ROOT / ".urp_cache" / "rosetta.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS rosetta_entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    preset      TEXT NOT NULL,
    step        INTEGER NOT NULL DEFAULT -1,
    formula     TEXT NOT NULL,
    digest      TEXT NOT NULL,
    state       TEXT NOT NULL,
    binding     TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT 'preset',
    cosine      REAL,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rosetta_preset ON rosetta_entries(preset, step);
"""


class SpendCapExceeded(RuntimeError):
    """Raised *before* a live call that would exceed ``--max-calls``."""


@dataclass
class RosettaEntry:
    """One verified (formula, reconstruction) pair."""

    preset: str
    step: int
    formula: str
    digest: str
    state: str
    binding: str = ""
    source: str = "preset"
    cosine: Optional[float] = None

    def to_dict(self) -> dict:
        return {
            "preset": self.preset,
            "step": self.step,
            "formula": self.formula,
            "digest": self.digest,
            "state": self.state,
            "binding": self.binding,
            "source": self.source,
            "cosine": self.cosine,
        }


class RosettaStore:
    """sqlite persistence, mirroring ``mediation/store.py`` idioms.

    ``":memory:"`` keeps one long-lived connection so the database survives
    across calls inside a test; any other path is a plain file.
    """

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path or DB_PATH)
        self._shared: Optional[sqlite3.Connection] = None
        if str(self.path) == ":memory:":
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            self._shared.row_factory = sqlite3.Row
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            try:
                yield self._shared
                self._shared.commit()
            except Exception:
                self._shared.rollback()
                raise
            return
        conn = sqlite3.connect(str(self.path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def add(self, entry: RosettaEntry) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO rosetta_entries "
                "(preset, step, formula, digest, state, binding, source, cosine, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    entry.preset,
                    entry.step,
                    entry.formula,
                    entry.digest,
                    entry.state,
                    entry.binding,
                    entry.source,
                    entry.cosine,
                    time.time(),
                ),
            )
            return int(cursor.lastrowid or 0)

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM rosetta_entries").fetchone()
        return int(row["n"])

    def recent(self, limit: int = 10) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT preset, step, formula, digest, binding, source, cosine "
                "FROM rosetta_entries ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        if self._shared is not None:
            self._shared.close()
            self._shared = None


# ---------------------------------------------------------------------------
# Blind decoding
# ---------------------------------------------------------------------------

#: A vessel encodes to exactly this many ``SEP``-delimited fields.
VESSEL_FIELDS = 6
#: Three vessels plus the operator pictogram, all in one flat split.
TOTAL_FIELDS = 3 * VESSEL_FIELDS + 1


def _pictorial() -> Dict[str, str]:
    """``pictogram -> glyph key`` for the 24 radicals."""
    return {glyph.pictogram: glyph.key for glyph in GLYPHS.values()}


def _operator_pictorial() -> Dict[str, str]:
    """``pictogram -> wazn key`` for the five conduits.

    Kept separate from :func:`_pictorial` because conduit pictograms are not in
    :data:`GLYPHS`; the two maps are asserted disjoint in the tests, otherwise a
    vessel field could be misread as an operator.
    """
    return {operator.pictogram: key for key, operator in WAZN.items()}


def _decode_vessel(fields: Sequence[str], pictorial: Dict[str, str], key: str) -> dict:
    """Turn six encoded fields back into a slot dict."""
    if len(fields) != VESSEL_FIELDS:
        raise ValueError("vessel has %d fields, expected %d" % (len(fields), VESSEL_FIELDS))
    crown, wall, tagged, bucket, affect, base = fields
    length, _, subject = tagged.partition(":")
    for name, pictogram in (("crown", crown), ("wall", wall), ("affect", affect), ("base", base)):
        if pictogram not in pictorial:
            raise ValueError("unknown %s pictogram: %r" % (name, pictogram))
    return {
        "key": key,
        "crown": pictorial[crown],
        "wall": pictorial[wall],
        "subject": subject[: int(length)],
        "bucket": int(bucket),
        "affect": pictorial[affect],
        "base": pictorial[base],
    }


def _vessel_holon(decoded: dict) -> Holon:
    """Rebuild a placeholder holon from glyph keys alone.

    ``title`` and ``color`` are placeholders precisely because the formula does
    not carry them: if the recovered physics depended on either, the blind test
    would be cheating.
    """
    return Holon(
        id=decoded["key"],
        title="recovered %s" % decoded["key"],
        color="#888888",
        subject=decoded["subject"],
        crown=decoded["crown"],
        wall=decoded["wall"],
        affect=decoded["affect"],
        base=decoded["base"],
        stock=clamp_stock(decoded["bucket"] / 100.0),
        # A leaf holon must declare a quantitative rule, but the formula carries
        # no micro-structure, so this placeholder stands in.  ``score_holon``
        # never reads it, which the blind test verifies by reproducing h.
        micro=["no local rule recovered: 0"],
    )


def blind_decode(formula: str) -> dict:
    """Recover state, physics and description from a wordless formula."""
    fields = formula.split(SEP)
    if len(fields) != TOTAL_FIELDS:
        raise ValueError(
            "formula has %d fields, expected %d" % (len(fields), TOTAL_FIELDS)
        )
    pictorial = _pictorial()
    operators = _operator_pictorial()
    operator_pictogram = fields[VESSEL_FIELDS]
    if operator_pictogram not in operators:
        raise ValueError("unknown operator pictogram: %r" % (operator_pictogram,))
    wazn = operators[operator_pictogram]
    if wazn not in WAZN:
        raise ValueError("pictogram %r is not a conduit operator" % (operator_pictogram,))

    groups = {
        "A": fields[0:VESSEL_FIELDS],
        "B": fields[VESSEL_FIELDS + 1 : 2 * VESSEL_FIELDS + 1],
        "M": fields[2 * VESSEL_FIELDS + 1 : 3 * VESSEL_FIELDS + 1],
    }
    vessels = {key: _decode_vessel(group, pictorial, key) for key, group in groups.items()}
    triad = Triad(wazn=wazn, holons={key: _vessel_holon(v) for key, v in vessels.items()})
    report = evaluate_triad_physics(triad)
    description = " ".join(
        describe_vessel(triad.holons[key], wazn, key) for key in VESSEL_ORDER
    )
    return {
        "wazn": wazn,
        "vessels": vessels,
        "binding": report["binding"],
        "safe": report["safe"],
        "h": report["cbf_hx"],
        "scores": report["scores"],
        "description": description,
        "formula": formula,
    }


def recover_operator_sequence(formulas: Iterable[str]) -> List[str]:
    """The conduit operators, in order, from a trace's formulas alone."""
    return [blind_decode(formula)["wazn"] for formula in formulas]


def reconstruction_cosine(triad: Triad, wazn: Optional[str] = None) -> dict:
    """Measure how much labelled meaning survives the wordless round trip.

    Both documents are prose; only the canonical one contains English titles.
    The score is therefore a real measurement of what the pictogram preserves,
    not a self-grade.
    """
    operator = wazn or triad.wazn
    formula = serialize_state(triad, operator)
    decoded = blind_decode(formula)
    canonical = describe_state(triad, operator)
    space = LexicalSpace({"decoded": decoded["description"], "canonical": canonical})
    truth = evaluate_triad_physics(triad)
    field_match = sum(
        1
        for key in VESSEL_ORDER
        for expected, got in zip(
            state_tuple(triad.holons[key], operator),
            (
                decoded["vessels"][key]["crown"],
                decoded["vessels"][key]["wall"],
                decoded["vessels"][key]["subject"],
                decoded["vessels"][key]["bucket"],
                decoded["vessels"][key]["affect"],
                decoded["vessels"][key]["base"],
                operator,
            ),
        )
        if expected == got
    )
    return {
        "cosine": space.similarity("decoded", "canonical"),
        "fields_matched": field_match,
        "fields_total": len(VESSEL_ORDER) * 7,
        "binding_expected": truth["binding"],
        "binding_recovered": decoded["binding"],
        "binding_agrees": decoded["binding"] == truth["binding"],
        "h_expected": truth["cbf_hx"],
        "h_recovered": decoded["h"],
        "h_delta": abs(decoded["h"] - truth["cbf_hx"]),
        "safe_agrees": decoded["safe"] == truth["safe"],
        "formula": formula,
    }


# ---------------------------------------------------------------------------
# Deterministic corpora
# ---------------------------------------------------------------------------


def preset_states(keys: Optional[Sequence[str]] = None) -> List[Tuple[str, int, Triad]]:
    """The three authored root triads."""
    return [(name, -1, get_preset(name)) for name in list(keys or PRESETS)]


def _walk_holons(triad: Triad, depth: int = 0) -> Iterator[Tuple[int, Holon]]:
    """Yield every holon in the 3/9/27 lattice with its depth."""
    for key in VESSEL_ORDER:
        holon = triad.holons[key]
        yield depth, holon
        if holon.children is not None:
            for item in _walk_holons(holon.children, depth + 1):
                yield item


def lattice_states(
    keys: Optional[Sequence[str]] = None,
) -> List[Tuple[str, int, Triad]]:
    """Every holon of every preset (39 each), promoted into the focus vessel.

    The holon keeps its slots and stock but is relabelled ``A`` so the triad
    validates; the id is not part of the semantic tuple, so this changes nothing
    the encoding is supposed to preserve.
    """
    states: List[Tuple[str, int, Triad]] = []
    for name in list(keys or PRESETS):
        root = get_preset(name)
        for index, (depth, holon) in enumerate(_walk_holons(root)):
            promoted = holon.model_copy(update={"id": "A", "children": None})
            holons = {"A": promoted, "M": root.holons["M"], "B": root.holons["B"]}
            states.append((name, index, root.model_copy(update={"holons": holons})))
    return states


def trace_states(keys: Optional[Sequence[str]] = None) -> List[Tuple[str, int, Triad]]:
    """The state after each of the four trace steps, per preset.

    Stocks are the step's own post-operator levels, so these are genuinely
    distinct states rather than the same triad relabelled.
    """
    states: List[Tuple[str, int, Triad]] = []
    for name in list(keys or PRESETS):
        triad = get_preset(name)
        trace = run_trace(triad)
        for index, step in enumerate(trace.steps):
            stocks = dict(step.stocks)
            holons = {
                key: triad.holons[key].model_copy(update={"stock": stocks[key]})
                for key in VESSEL_ORDER
            }
            states.append(
                (name, index, triad.model_copy(update={"wazn": step.form, "holons": holons}))
            )
    return states


def synthetic_states(base_preset: str = "neighborhood") -> List[Tuple[str, int, Triad]]:
    """Deterministic mutations: cycle every slot value and cross stock buckets.

    Generated locally, never from a model, so the corpus is reproducible and
    costs nothing.
    """
    triad = get_preset(base_preset)
    states: List[Tuple[str, int, Triad]] = []
    for slot in ("crown", "wall", "affect", "base"):
        for glyph in RADICALS[slot]:
            holons = dict(triad.holons)
            holons["A"] = holons["A"].model_copy(update={slot: glyph.key})
            states.append((base_preset, -1, triad.model_copy(update={"holons": holons})))
    for bucket in range(int(round(STOCK_MIN * 100)), int(round(STOCK_MAX * 100)) + 1, 5):
        holons = dict(triad.holons)
        holons["B"] = holons["B"].model_copy(update={"stock": bucket / 100.0})
        states.append((base_preset, -1, triad.model_copy(update={"holons": holons})))
    for operator in WAZN:
        states.append((base_preset, -1, triad.model_copy(update={"wazn": operator})))
    return states


def collision_report(states: Sequence[Tuple[str, int, Triad]]) -> dict:
    """Distinct formulas/digests versus distinct semantic tuples.

    A formula collision means two *different* semantic tuples rendered to the
    same picture — exactly what the injectivity test forbids.
    """
    by_formula: Dict[str, set] = {}
    by_digest: Dict[str, set] = {}
    for _, _, triad in states:
        tuple_key = tuple(
            state_tuple(triad.holons[key], triad.wazn) for key in VESSEL_ORDER
        ) + (triad.wazn,)
        by_formula.setdefault(serialize_state(triad), set()).add(tuple_key)
        by_digest.setdefault(state_digest(triad), set()).add(tuple_key)
    return {
        "states": len(states),
        "formulas": len(by_formula),
        "digests": len(by_digest),
        "formula_collisions": sum(1 for group in by_formula.values() if len(group) > 1),
        "digest_collisions": sum(1 for group in by_digest.values() if len(group) > 1),
    }


#: Largest ``h`` shift a 1% stock bucket can cause.
#:
#: ``dh/dscore = 1/(100*(1-theta))`` and ``dscore <= 0.40*(0.005/STOCK_SPAN)*100``,
#: so the bound is ~0.0061; 0.01 is a deliberately loose multiple of it.
H_TOLERANCE = 0.01


# ---------------------------------------------------------------------------
# Harvest drivers
# ---------------------------------------------------------------------------


def harvest(states: Sequence[Tuple[str, int, Triad]], store: RosettaStore) -> dict:
    """Verify each state by blind round trip and persist the survivors."""
    stored = 0
    skipped = 0
    worst = 1.0
    for preset, step, triad in states:
        result = reconstruction_cosine(triad)
        if result["h_delta"] > H_TOLERANCE:
            # A decode that cannot reproduce the physics within the documented
            # quantisation bound is a bug, not a datum.
            skipped += 1
            continue
        store.add(
            RosettaEntry(
                preset=preset,
                step=step,
                formula=result["formula"],
                digest=state_digest(triad),
                state=json.dumps(
                    {
                        key: state_tuple(triad.holons[key], triad.wazn)
                        for key in VESSEL_ORDER
                    }
                ),
                binding=result["binding_recovered"],
                source="preset" if step >= 0 else "synthetic",
                cosine=result["cosine"],
            )
        )
        stored += 1
        worst = min(worst, result["cosine"])
    return {
        "stored": stored,
        "skipped": skipped,
        "worst_cosine": round(worst, 6) if stored else 0.0,
    }


def harvest_offline(
    store: Optional[RosettaStore] = None,
    presets: Optional[Sequence[str]] = None,
    with_synthetic: bool = True,
) -> dict:
    """Full offline corpus: presets, trace states and synthetic mutations."""
    store = store or RosettaStore()
    states = preset_states(presets) + lattice_states(presets) + trace_states(presets)
    synthetic = synthetic_states() if with_synthetic else []
    summary = harvest(states + synthetic, store)
    return {
        "mode": "offline",
        "collisions": collision_report(states + synthetic),
        "stored": summary["stored"],
        "skipped": summary["skipped"],
        "worst_cosine": summary["worst_cosine"],
        "rows": store.count(),
    }


async def harvest_live(
    store: RosettaStore,
    max_calls: int,
    preset: str = "neighborhood",
    prompt: str = "harvest a verified chain",
) -> dict:
    """Ask the model for plans, hard-capped at ``max_calls``.

    The cap is charged *before* each request, so a crash cannot overspend; the
    engine still owns the verdict, so a live harvest can only add chains the
    verifier accepts.
    """
    from .settings import settings as llm_settings
    from .glyphlang.llm_plan import propose_plan

    if max_calls < 1:
        raise ValueError("--max-calls must be >= 1")
    if not llm_settings.configured:
        raise SpendCapExceeded("no OPENROUTER_API_KEY configured; refusing to run live")

    triad = get_preset(preset)
    calls = 0
    stored = 0
    sources: List[str] = []
    while calls < max_calls:
        calls += 1
        plan = await propose_plan(prompt, triad)
        sources.append(plan.source)
        if plan.source != "llm":
            continue
        trace = run_trace(triad, plans=plan.plans)
        if trace.issues:
            continue
        for index, step in enumerate(trace.steps):
            holons = {
                key: triad.holons[key].model_copy(update={"stock": step.stocks[key]})
                for key in VESSEL_ORDER
            }
            state = triad.model_copy(update={"wazn": step.form, "holons": holons})
            result = reconstruction_cosine(state)
            if result["h_delta"] > H_TOLERANCE:
                continue
            store.add(
                RosettaEntry(
                    preset=preset,
                    step=index,
                    formula=result["formula"],
                    digest=state_digest(state),
                    state=json.dumps(
                        {
                            key: state_tuple(state.holons[key], state.wazn)
                            for key in VESSEL_ORDER
                        }
                    ),
                    binding=result["binding_recovered"],
                    source="llm",
                    cosine=result["cosine"],
                )
            )
            stored += 1
    return {"mode": "live", "calls": calls, "cap": max_calls, "stored": stored, "sources": sources}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m backend.rosetta_harvester",
        description="Blind-reconstruction harvester for the glyph language.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="allow network calls (requires --max-calls); offline is the default",
    )
    parser.add_argument(
        "--max-calls",
        type=int,
        default=0,
        help="hard cap on model calls in live mode (required with --live)",
    )
    parser.add_argument(
        "--preset",
        action="append",
        choices=sorted(PRESETS),
        help="restrict to one preset (repeatable); default is all three",
    )
    parser.add_argument(
        "--db", default=None, help="sqlite path (default .urp_cache/rosetta.db)"
    )
    parser.add_argument(
        "--no-synthetic", action="store_true", help="skip locally generated mutations"
    )
    parser.add_argument("--json", action="store_true", help="emit the summary as JSON")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    store = RosettaStore(args.db) if args.db else RosettaStore()
    try:
        if args.live:
            if args.max_calls < 1:
                print("refusing: --live requires an explicit --max-calls N")
                return 2
            import asyncio

            chosen = (args.preset or ["neighborhood"])[0]
            summary = asyncio.run(harvest_live(store, args.max_calls, preset=chosen))
        else:
            summary = harvest_offline(
                store, presets=args.preset, with_synthetic=not args.no_synthetic
            )
        if args.json:
            print(json.dumps(summary, indent=2, ensure_ascii=False))
        else:
            print("mode          %s" % summary.get("mode"))
            if "collisions" in summary:
                for key, value in summary["collisions"].items():
                    print("%-13s %s" % (key, value))
            for key in ("stored", "skipped", "worst_cosine", "rows", "calls", "cap"):
                if key in summary:
                    print("%-13s %s" % (key, summary[key]))
            for row in store.recent(3):
                print(
                    "  . %s[%s] %s  cos=%.3f"
                    % (
                        row["preset"],
                        row["step"],
                        row["formula"][:46],
                        row["cosine"] or 0.0,
                    )
                )
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "H_TOLERANCE",
    "RosettaEntry",
    "RosettaStore",
    "SpendCapExceeded",
    "blind_decode",
    "build_parser",
    "collision_report",
    "harvest",
    "harvest_live",
    "harvest_offline",
    "lattice_states",
    "main",
    "preset_states",
    "reconstruction_cosine",
    "recover_operator_sequence",
    "synthetic_states",
    "trace_states",
]

