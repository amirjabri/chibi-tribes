"""Deterministic verifiers. Only :mod:`~edu_commons.verifiers.contracts` is
imported eagerly, and it is pure stdlib — so ``import edu_commons.verifiers``
still works on a machine without ``sympy`` or ``z3-solver``.

Import the graders explicitly::

    from edu_commons.verifiers.python_ast_gate import check_python_source
    from edu_commons.verifiers.sympy_grader import grade_symbolic
    from edu_commons.verifiers.z3_logic_grader import grade_logic
"""

from .contracts import VerifierVerdict, canonical_verdict_dict

__all__ = ["VerifierVerdict", "canonical_verdict_dict"]
