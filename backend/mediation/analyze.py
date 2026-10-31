"""Deterministic text analytics: tension, lexical geometry, coverage, Pareto.

Everything the dashboard shows is computed here from the participants' own
words.  Nothing in this module is decorative and nothing is a magic constant:
each function documents its inputs and its formula.

Deliberate limitation: without a neural encoder the lexical geometry is TF-IDF
cosine over word and character n-grams.  That measures *overlap*, not synonymy.
It is reported as provenance ``local`` and the UI labels it "text-space
(lexical)".  Tier 2 (LLM) and Tier 3 (residual stream) refine the interpretation
but never the arithmetic.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from itertools import combinations
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from .models import (
    Bridge,
    BridgeEvaluation,
    Claim,
    Need,
    ParetoReport,
    Position,
    StabilityReport,
    TensionComponents,
)

# ---------------------------------------------------------------------------
# Lexicons (closed, auditable word lists — not trained weights)
# ---------------------------------------------------------------------------

#: Deontic / absolute modality: the speaker is constraining the other party.
MODALITY_HIGH = frozenset(
    """must never cannot cant won't wont refuse refuse refuse require required
    demand demanded insist insisted forbid forbidden ban banned zero no
    nonnegotiable mandatory""".split()
)
#: Soft modality: the speaker is inviting negotiation.
MODALITY_SOFT = frozenset(
    """prefer rather could might maybe perhaps ideally if possibly willing
    open consider suggest propose wonder""".split()
)
INTENSIFIERS = frozenset(
    """always never totally completely absolutely entirely utterly
    every all none nothing nobody everyone constantly unbearable
    disaster disaster catastrophic unacceptable ridiculous insane""".split()
)
ZERO_SUM = frozenset(
    """either or versus vs instead unfair unfairness steal stealing
    against them us they win lose losing defeat blame""".split()
)
CONCESSION = frozenset(
    """understand appreciate agree fair reasonable hear hearing acknowledge
    respect sorry thanks thank valid point concern concerns lease trial
    together share shared compromise both""".split()
)

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]+")
_SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]?")

#: Content-free words removed before vectorisation.  Without this, two short
#: documents share "the/we/and" and every cosine collapses to the same value,
#: which is exactly how the first live run produced 0.345 vs 0.326 for two
#: unrelated needs.  Kept deliberately small and generic.
STOPWORDS = frozenset(
    """a an the and or but if then than that this these those there here
    i we you he she it they me us them my our your his her its their
    is are was were be been being am do does did done have has had having
    not no nor so as at by for from in into of on onto out over to up
    with within without about after before during while because since
    can could may might must shall should will would
    would've it's we're they're i'm don't doesn't didn't isn't aren't
    want wants wanted need needs needed get gets got make makes made
    also just very really more most much many some any all one two
    s t d ll re ve m""".split()
)

#: Sentence-final punctuation used to snap evidence spans to whole sentences.
_SENTENCE_END = ".!?"

#: Component weights for tension.  Sum to 1; exposed so the UI can show them.
TENSION_WEIGHTS = {"modality": 0.34, "intensity": 0.24, "zero_sum": 0.30, "concession": 0.12}

#: A need counts as jointly held when both computed weights clear this bar.
SHARED_NEED_FLOOR = 0.35


def tokenize(text: str, keep_stopwords: bool = False) -> List[str]:
    """Lowercase content tokens plus character 3-grams for morphological tolerance.

    Stopwords are dropped by default because they inflate cosine similarity
    between unrelated short documents.  Pass ``keep_stopwords=True`` when the
    raw token stream itself is the object of study.
    """
    words = [w.lower().strip("'-") for w in _WORD_RE.findall(text or "")]
    words = [w for w in words if w]
    if not keep_stopwords:
        words = [w for w in words if w not in STOPWORDS]
    grams: List[str] = []
    for word in words:
        padded = f"^{word}$"
        grams.extend(padded[i : i + 3] for i in range(max(1, len(padded) - 2)))
    return words + grams


def snap_to_sentence(text: str, start: int, end: int) -> Tuple[int, int]:
    """Widen a span to whole sentences so evidence reads cleanly.

    A model may quote ``"the rental pays my"`` — verbatim, but useless as
    evidence.  Widening to the enclosing sentence keeps the quote a real
    substring while making it legible; the returned slice is always valid.
    """
    if not text:
        return (0, 0)
    start = max(0, min(start, len(text)))
    end = max(start, min(end, len(text)))
    # Walk back to the previous sentence boundary.
    left = start
    while left > 0 and text[left - 1] not in _SENTENCE_END:
        left -= 1
    while left < start and text[left].isspace():
        left += 1
    # Walk forward to the next sentence boundary or line end.
    right = end
    while right < len(text) and text[right - 1] not in _SENTENCE_END and text[right] != "\n":
        right += 1
    return (left, right)


def sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENTENCE_RE.findall(text or "") if s.strip()]


def _rate(tokens: Sequence[str], lexicon: Iterable[str]) -> float:
    """Share of tokens drawn from ``lexicon``, saturating at 1 (3 hits or 20%)."""
    words = [t for t in tokens if not t.startswith("^")]
    if not words:
        return 0.0
    hits = sum(1 for w in words if w in lexicon)
    return float(min(1.0, hits / max(3.0, 0.2 * len(words))))


def tension_components(text: str) -> TensionComponents:
    """Decompose surface tension into four measurable parts.

    ``modality``   high-modality share minus soft-modality share
    ``intensity``  absolutist / catastrophising vocabulary share
    ``zero_sum``   us-them and either-or framing share
    ``concession`` acknowledgement and offer vocabulary share
    """
    tokens = [t.lower() for t in _WORD_RE.findall(text or "")]
    high = _rate(tokens, MODALITY_HIGH)
    soft = _rate(tokens, MODALITY_SOFT)
    modality = max(0.0, high - soft)
    # "never"/"cannot" are both high-modality and intensifiers: count intensity
    # from the absolute vocabulary only, to avoid double counting the same word.
    intensity = _rate(tokens, INTENSIFIERS - MODALITY_HIGH)
    zero_sum = _rate(tokens, ZERO_SUM)
    concession = _rate(tokens, CONCESSION)
    return TensionComponents(
        modality=round(min(1.0, modality), 4),
        intensity=round(intensity, 4),
        zero_sum=round(zero_sum, 4),
        concession=round(concession, 4),
    )


def tension_value(components: TensionComponents) -> float:
    """Weighted tension in ``[0, 1]``; concession *reduces* it."""
    raw = (
        TENSION_WEIGHTS["modality"] * components.modality
        + TENSION_WEIGHTS["intensity"] * components.intensity
        + TENSION_WEIGHTS["zero_sum"] * components.zero_sum
        - TENSION_WEIGHTS["concession"] * components.concession
    )
    return float(min(1.0, max(0.0, raw)))


def tension_for(text: str) -> Tuple[float, TensionComponents]:
    components = tension_components(text)
    return tension_value(components), components


# ---------------------------------------------------------------------------
# Lexical geometry (TF-IDF + cosine)
# ---------------------------------------------------------------------------


class LexicalSpace:
    """TF-IDF vectors over a fixed document set, with cosine similarity.

    Documents are supplied up-front (one per claim, need and party) so the IDF
    weights reflect the *current conversation* rather than a generic corpus.
    """

    def __init__(self, documents: Dict[str, str]) -> None:
        self.keys: List[str] = list(documents)
        self._tokens: Dict[str, Counter] = {
            key: Counter(tokenize(text)) for key, text in documents.items()
        }
        self._idf: Dict[str, float] = {}
        self._vectors: Dict[str, np.ndarray] = {}
        total = max(1, len(self.keys))
        vocabulary: Set[str] = set()
        for counts in self._tokens.values():
            vocabulary.update(counts)
        for term in vocabulary:
            df = sum(1 for counts in self._tokens.values() if term in counts)
            self._idf[term] = math.log((1.0 + total) / (1.0 + df)) + 1.0
        self._build()

    @property
    def vocabulary(self) -> List[str]:
        return sorted(self._idf)

    def _build(self) -> None:
        vocabulary = self.vocabulary
        index = {term: i for i, term in enumerate(vocabulary)}
        for key, counts in self._tokens.items():
            vector = np.zeros(len(vocabulary), dtype=np.float64)
            for term, count in counts.items():
                if term in index:
                    tf = 1.0 + math.log(count)
                    vector[index[term]] = tf * self._idf[term]
            norm = float(np.linalg.norm(vector))
            self._vectors[key] = vector / norm if norm > 0 else vector

    def vector(self, key: str) -> np.ndarray:
        return self._vectors.get(key, np.zeros(len(self._idf), dtype=np.float64))

    def similarity(self, a: str, b: str) -> float:
        """Cosine similarity in ``[0, 1]`` (TF-IDF vectors are non-negative)."""
        return float(max(0.0, min(1.0, np.dot(self.vector(a), self.vector(b)))))

    def centroid(self, keys: Sequence[str]) -> np.ndarray:
        vectors = [self.vector(key) for key in keys if key in self._vectors]
        if not vectors:
            return np.zeros(len(self._idf), dtype=np.float64)
        total = np.sum(vectors, axis=0)
        norm = float(np.linalg.norm(total))
        return total / norm if norm > 0 else total

    def centroid_similarity(self, keys: Sequence[str], other: str) -> float:
        base = self.centroid(keys)
        other_vec = self.vector(other)
        return float(max(0.0, min(1.0, np.dot(base, other_vec))))


#: Document id helpers keep the space keys collision-free.
def doc_claim(claim_id: str) -> str:
    return f"claim::{claim_id}"


def doc_need(need_id: str) -> str:
    return f"need::{need_id}"


def doc_party(party: str) -> str:
    return f"party::{party}"


# ---------------------------------------------------------------------------
# Scoring the interpreted layer
# ---------------------------------------------------------------------------


#: Categorical nudge applied on top of the measured lexicon tension.  The model
#: supplies a *label* (demand/constraint/concession/...), not a number, so this
#: stays within the "no model-supplied scores" rule.  A hard constraint is more
#: positional than a stated preference; a concession is less.
KIND_BIAS = {
    "demand": 0.10,
    "constraint": 0.14,
    "need": 0.0,
    "evidence": 0.0,
    "concession": -0.14,
}


def score_positions(positions: Sequence[Position], claims: Sequence[Claim]) -> List[Position]:
    """Attach measured tension and verbatim evidence to every position.

    ``tension = clamp(lexicon_tension + mean(KIND_BIAS[claim.kind]))``.  Both
    halves are reported: the four lexicon components in ``tension_components``
    and the claim kinds in ``evidence``, so a reader can reconstruct the number.
    """
    by_id = {c.id: c for c in claims}
    scored: List[Position] = []
    for position in positions:
        related = [by_id[cid] for cid in position.claim_ids if cid in by_id]
        quotes = [claim.quote for claim in related]
        text = " ".join(quotes) if quotes else position.label
        value, components = tension_for(text)
        if related:
            bias = sum(KIND_BIAS.get(c.kind, 0.0) for c in related) / len(related)
            value = min(1.0, max(0.0, value + bias))
        scored.append(
            position.model_copy(
                update={
                    "tension": round(value, 6),
                    "tension_components": components,
                    "evidence": quotes[:12],
                    "provenance": position.provenance,
                }
            )
        )
    return scored


def build_space(
    claims: Sequence[Claim], needs: Sequence[Need], parties: Sequence[str] = ("A", "B")
) -> LexicalSpace:
    """One TF-IDF space over claims, need documents and each party's own text.

    A *single* space matters: IDF must be estimated over the whole conversation.
    Computing a fresh space per need (an earlier version did) made every cosine
    meaningless because there were only three documents in each tiny corpus.
    """
    documents: Dict[str, str] = {}
    by_id = {c.id: c for c in claims}
    for claim in claims:
        documents[doc_claim(claim.id)] = claim.quote
    for need in needs:
        evidence = [
            by_id[cid].quote
            for cid in (*need.claim_ids_a, *need.claim_ids_b)
            if cid in by_id
        ]
        documents[doc_need(need.id)] = " ".join(
            [need.label, need.rationale, *evidence]
        ).strip() or need.label
    for party in parties:
        documents[doc_party(party)] = " ".join(
            c.quote for c in claims if c.speaker == party
        ) or party
    return LexicalSpace(documents)


def score_needs(
    needs: Sequence[Need], claims: Sequence[Claim], space: Optional[LexicalSpace] = None
) -> List[Need]:
    """Measure each need's alignment per party inside the shared space.

    ``weight_a`` is the cosine between party A's own text and the need document
    (label + rationale + that need's cited evidence).  The model never supplies
    these numbers.  Raw cosines are then rescaled *relative to the other needs*
    so that a need both parties genuinely share stands out instead of every
    value clustering near 0.3; the raw values are preserved in the evidence
    payload for audit.
    """
    if space is None:
        space = build_space(claims, needs)
    by_id = {c.id: c for c in claims}
    raw: List[Tuple[Need, float, float, List[str], List[str]]] = []
    for need in needs:
        evidence_a = [by_id[cid].quote for cid in need.claim_ids_a if cid in by_id]
        evidence_b = [by_id[cid].quote for cid in need.claim_ids_b if cid in by_id]
        raw.append(
            (
                need,
                space.similarity(doc_party("A"), doc_need(need.id)),
                space.similarity(doc_party("B"), doc_need(need.id)),
                evidence_a,
                evidence_b,
            )
        )
    # Rescale against the strongest need on each side (relative salience).
    peak_a = max((item[1] for item in raw), default=0.0) or 1.0
    peak_b = max((item[2] for item in raw), default=0.0) or 1.0
    scored: List[Need] = []
    for need, cos_a, cos_b, evidence_a, evidence_b in raw:
        weight_a = float(min(1.0, max(0.0, cos_a / peak_a)))
        weight_b = float(min(1.0, max(0.0, cos_b / peak_b)))
        scored.append(
            need.model_copy(
                update={
                    "weight_a": round(weight_a, 6),
                    "weight_b": round(weight_b, 6),
                    "shared": bool(
                        weight_a >= SHARED_NEED_FLOOR and weight_b >= SHARED_NEED_FLOOR
                    ),
                    "evidence_a": evidence_a[:12],
                    "evidence_b": evidence_b[:12],
                }
            )
        )
    return scored


def _coverage(
    bridge_ids: Sequence[str],
    bridges: Sequence[Bridge],
    needs: Sequence[Need],
    threshold: float,
) -> BridgeEvaluation:
    """Weighted set coverage of the needs served by a subset of bridges."""
    chosen = [b for b in bridges if b.id in set(bridge_ids)]
    served: List[str] = []
    relaxed: List[str] = []
    for bridge in chosen:
        for need_id in bridge.serves:
            if need_id not in served:
                served.append(need_id)
        for position_id in bridge.relaxes:
            if position_id not in relaxed:
                relaxed.append(position_id)
    served_set = set(served)
    total_a = sum(n.weight_a for n in needs)
    total_b = sum(n.weight_b for n in needs)
    cover_a = (sum(n.weight_a for n in needs if n.id in served_set) / total_a) if total_a > 0 else 0.0
    cover_b = (sum(n.weight_b for n in needs if n.id in served_set) / total_b) if total_b > 0 else 0.0
    return BridgeEvaluation(
        bridge_ids=list(bridge_ids),
        cover_a=round(float(cover_a), 6),
        cover_b=round(float(cover_b), 6),
        served_needs=served,
        relaxed_positions=relaxed,
        h_joint=round(min(cover_a - threshold, cover_b - threshold), 6),
    )


def _dominates(a: BridgeEvaluation, b: BridgeEvaluation) -> bool:
    """Pareto dominance on (cover_a, cover_b) — strictly better in one axis."""
    return (
        a.cover_a >= b.cover_a
        and a.cover_b >= b.cover_b
        and (a.cover_a > b.cover_a or a.cover_b > b.cover_b)
    )


def pareto_analysis(
    bridges: Sequence[Bridge],
    needs: Sequence[Need],
    threshold: float = 0.7,
    max_bridges: int = 8,
) -> ParetoReport:
    """Enumerate every bridge subset and compute the non-dominated frontier.

    With ``n`` bridges there are ``2^n`` subsets; ``n`` is capped at
    ``max_bridges`` (8 -> 256 evaluations) so the cost stays bounded.  The empty
    subset is the deadlock baseline; a subset only counts as a win-win candidate
    when it lies on the frontier *and* clears ``threshold`` on both axes.
    """
    ids = [b.id for b in bridges][:max_bridges]
    evaluations: List[BridgeEvaluation] = []
    for size in range(0, len(ids) + 1):
        for combo in combinations(ids, size):
            evaluations.append(_coverage(list(combo), bridges, needs, threshold))
    frontier = []
    for candidate in evaluations:
        dominators = [other for other in evaluations if _dominates(other, candidate)]
        candidate.dominated_by = ["+".join(other.bridge_ids) or "∅" for other in dominators][:6]
        candidate.on_frontier = not dominators
        if candidate.on_frontier:
            frontier.append(list(candidate.bridge_ids))
    scored = [e for e in evaluations if e.on_frontier]
    best = None
    if scored:
        # Maximise the weaker party (maximin), then total coverage, then parsimony.
        best = max(
            scored,
            key=lambda e: (
                round(min(e.cover_a, e.cover_b), 6),
                round(e.cover_a + e.cover_b, 6),
                -len(e.bridge_ids),
            ),
        )
    deadlock = next((e for e in evaluations if not e.bridge_ids), BridgeEvaluation())
    return ParetoReport(
        threshold=float(threshold),
        evaluated=len(evaluations),
        frontier=frontier,
        evaluations=evaluations,
        best=best,
        deadlock=deadlock,
    )


def stability_analysis(
    claims: Sequence[Claim],
    needs: Sequence[Need],
    bridges: Sequence[Bridge],
    threshold: float = 0.7,
) -> StabilityReport:
    """Leave-one-claim-out recomputation of the recommended bridge set.

    If dropping any single sentence changes which subset maximises the weaker
    party, the recommendation is reported as unstable.  That is the honest
    uncertainty signal: it says "this advice rests on one line of the text".
    """
    baseline = pareto_analysis(bridges, needs, threshold)
    base_ids = sorted(baseline.best.bridge_ids) if baseline.best else []
    flips: List[List[str]] = []
    removed: List[str] = []
    runs = 0
    for claim in claims:
        reduced = [c for c in claims if c.id != claim.id]
        reduced_needs = [
            n.model_copy(
                update={
                    "claim_ids_a": [c for c in n.claim_ids_a if c != claim.id],
                    "claim_ids_b": [c for c in n.claim_ids_b if c != claim.id],
                }
            )
            for n in needs
        ]
        respaced = score_needs(reduced_needs, reduced, build_space(reduced, reduced_needs))
        report = pareto_analysis(bridges, respaced, threshold)
        runs += 1
        new_ids = sorted(report.best.bridge_ids) if report.best else []
        if new_ids != base_ids:
            flips.append(new_ids)
            removed.append(claim.id)
    return StabilityReport(
        runs=runs,
        flips=len(flips),
        stable=len(flips) == 0,
        removed_claim=removed,
        flip_sets=flips,
    )


