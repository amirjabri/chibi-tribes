"""URP mediation: conversation-first depolarisation harness.

The static scenario simulator (``octave_topology`` + ``state_engine`` sliders) is
no longer the primary input.  A *conversation* is.  This package turns two
people's turns into an auditable graph of claims, positions, underlying needs and
third-way bridges, and computes every displayed number rather than asserting it.

Modules
-------
``models``       pydantic domain objects (provenance-stamped, span-verified)
``llm_schema``   the strict JSON contract the model must satisfy + verification
``llm``          OpenRouter transport (server-side only)
``analyze``      local text analytics: tension, lexical geometry, coverage, Pareto
``store``        sqlite3 persistence for conversations and turns

Provenance vocabulary
---------------------
``local``     computed here from the participants' own words (TF-IDF, lexicons)
``llm``       declared by the language model and verified against the text
``residual``  derived from a local model's attention/residual stream (Tier 3)
``computed``  a number derived by this package from the above (never from the LLM)
"""

from __future__ import annotations

__all__ = [
    "analyze",
    "llm",
    "llm_schema",
    "models",
    "store",
]
