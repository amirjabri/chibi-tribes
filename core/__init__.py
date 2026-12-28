"""Tier 0-2 foundation for the edu-commons stack (``core.harness``).

Everything under ``core/`` is **pure Python stdlib**. ``tools/ast_lint.py``
enforces that in CI: any file here that imports ``torch``, ``pydantic``,
``pyxel``, ``ursina``, ``panda3d``, ``marimo``, ``sympy``, ``z3``, ``serial``
or ``fastapi`` (or any other third-party module) fails the build.

Consumers: ``apps/edu-commons`` (Tier 3) and ``apps/dialectic-lab`` (Tier 3B).
Nothing in ``core/`` may import them back.
"""
