"""The verdict contract shared by every verifier (pure stdlib).

A verdict is what the graph reducer and the evidence log consume, so it has to
be deterministic: :meth:`VerifierVerdict.to_canonical_dict` drops the wall
clock (``elapsed_ms`` is for humans), rounds ``code_diff_ratio`` to four
decimals and sorts ``counterexample_model`` keys at every level. Two runs that
reached the same conclusion therefore hash to the same digest even when one
took longer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from core.harness.canonical import canonical_sha256

#: Decimals kept for ``code_diff_ratio`` in the canonical form.
DIFF_RATIO_PLACES = 4


def _sorted_model(value: Any) -> Any:
    """Recursively sort mapping keys so the canonical form is order-free."""
    if isinstance(value, Mapping):
        return {str(key): _sorted_model(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        return [_sorted_model(item) for item in value]
    return value


@dataclass(frozen=True)
class VerifierVerdict:
    """One verifier's answer about one piece of student work."""

    verifier: str
    passed: bool
    concept_tag: str
    code_diff_ratio: float = 0.0
    counterexample_or_error: str | None = None
    counterexample_model: Mapping[str, Any] = field(default_factory=dict)
    violation_code: str | None = None
    elapsed_ms: int = 0

    def to_canonical_dict(self) -> dict[str, Any]:
        """Deterministic, JSON-safe verdict; ``elapsed_ms`` is omitted."""
        return {
            "code_diff_ratio": round(float(self.code_diff_ratio), DIFF_RATIO_PLACES),
            "concept_tag": self.concept_tag,
            "counterexample_model": _sorted_model(self.counterexample_model or {}),
            "counterexample_or_error": self.counterexample_or_error,
            "passed": bool(self.passed),
            "verifier": self.verifier,
            "violation_code": self.violation_code,
        }

    def digest(self) -> str:
        """``canonical_sha256`` of :meth:`to_canonical_dict`."""
        return canonical_sha256(self.to_canonical_dict())


def canonical_verdict_dict(verdict: VerifierVerdict) -> dict[str, Any]:
    """Module-level alias so callers need not import the class just to render."""
    return verdict.to_canonical_dict()
