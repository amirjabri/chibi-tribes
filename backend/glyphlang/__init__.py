"""URP visual radical algebra: the glyph language, its physics, its compiler.

The interface is the language, not a chart of results.  This package holds the
three things that make that true:

``radical_grammar``
    The 24-glyph alphabet, the 5-slot Holon schema, the five Arabic *wazn*
    topological operators, and the recursive presets (depth 0 -> 2).

``physics_verifier``
    A deterministic engine over *normalised* slots: stakeholder scores, the
    Control Barrier ``h(x)`` (certified through :class:`backend.safety.UnionBarrier`),
    and strict stock conservation with an explicit catalyst yield ``eta``.

``operators``
    Analytic operator matrices on the orthonormal octave frame — a projector
    that really satisfies ``P^2 = P``, a 180-degree valence rotation, a damped
    contraction, and a symmetric coupling.  No learned weights, no randomness.

Design rules enforced throughout
--------------------------------
1. **Normalised only.**  Every slot value maps into ``[0, 1]`` before it is
   combined; scores are percentages, barriers are certified in ``[0, 1]^2``.
2. **Mass is conserved.**  Only the catalyst may create stock, and it must
   declare the created amount as ``eta * negative_fraction * rate``.
3. **No model-supplied scores.**  The language declares *structure*; this
   package computes every number.
"""

from __future__ import annotations

from .proposer import (
    DeterministicReflexProposer,
    PlanProposer,
    verify_and_select,
)

__all__ = [
    "DeterministicReflexProposer",
    "PlanProposer",
    "operators",
    "physics_verifier",
    "proposer",
    "radical_grammar",
    "verify_and_select",
]
