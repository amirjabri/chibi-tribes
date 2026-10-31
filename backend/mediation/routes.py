"""FastAPI routes for the mediation harness.

Mounted by ``backend.server``.  The conversation is the primary object; the
original scenario endpoints remain available as demos.

Every response that could carry a computed verdict also carries its provenance
(``tier``, ``degraded``, ``warnings``, ``timings_ms``), so the dashboard cannot
present a local heuristic as if a language model had endorsed it.
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .llm import key_status
from .models import Analysis
from .service import DEFAULT_THRESHOLD, analyze, selection_report
from .store import ConversationNotFound, Store

router = APIRouter(prefix="/api/mediation", tags=["mediation"])

_store: Optional[Store] = None
#: Latest analysis per conversation, so selection can be re-evaluated without
#: paying for another model call.
_analyses: Dict[str, Analysis] = {}


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store


def set_store(store: Store) -> None:
    """Swap the store (tests use an in-memory database)."""
    global _store
    _store = store


def _load(conversation_id: str) -> dict:
    try:
        return get_store().get(conversation_id)
    except ConversationNotFound as exc:
        raise HTTPException(status_code=404, detail="unknown conversation") from exc


class CreateConversation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field("", max_length=200)
    party_a: str = Field("Person A", min_length=1, max_length=80)
    party_b: str = Field("Person B", min_length=1, max_length=80)


class AddTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    speaker: str = Field(..., pattern="^[AB]$")
    text: str = Field(..., min_length=1, max_length=8000)


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    threshold: float = Field(DEFAULT_THRESHOLD, ge=0.0, le=1.0)
    prefer_llm: bool = True
    with_stability: bool = True


class SelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bridge_ids: List[str] = Field(default_factory=list, max_length=12)
    threshold: float = Field(DEFAULT_THRESHOLD, ge=0.0, le=1.0)


@router.post("/conversations")
def create_conversation(body: CreateConversation) -> dict:
    convo = get_store().create(body.topic, body.party_a, body.party_b)
    return {"ok": True, "conversation": _serialise(convo)}


@router.get("/conversations")
def list_conversations(limit: int = Query(20, ge=1, le=100)) -> dict:
    return {"ok": True, "conversations": get_store().list(limit)}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str) -> dict:
    convo = _load(conversation_id)
    analysis = _analyses.get(conversation_id)
    return {
        "ok": True,
        "conversation": _serialise(convo),
        "analysis": analysis.model_dump(mode="json") if analysis else None,
    }


@router.post("/conversations/{conversation_id}/turns")
def add_turn(conversation_id: str, body: AddTurn) -> dict:
    try:
        convo = get_store().append_turn(conversation_id, body.speaker, body.text)
    except ConversationNotFound as exc:
        raise HTTPException(status_code=404, detail="unknown conversation") from exc
    # Any new turn invalidates the cached analysis.
    _analyses.pop(conversation_id, None)
    return {"ok": True, "conversation": _serialise(convo)}


@router.post("/conversations/{conversation_id}/analyze")
async def analyze_conversation(
    conversation_id: str, body: Optional[AnalyzeRequest] = None
) -> dict:
    convo = _load(conversation_id)
    request = body or AnalyzeRequest()
    started = time.perf_counter()
    analysis = await analyze(
        conversation_id=conversation_id,
        turns=convo["turns"],
        topic=convo["topic"],
        threshold=request.threshold,
        prefer_llm=request.prefer_llm,
        with_stability=request.with_stability,
    )
    _analyses[conversation_id] = analysis
    payload = analysis.model_dump(mode="json")
    payload["provenance_counts"] = analysis.counts_by_provenance()
    payload["wall_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
    return {"ok": True, "analysis": payload}


@router.get("/conversations/{conversation_id}/analysis")
def get_analysis(conversation_id: str) -> dict:
    analysis = _analyses.get(conversation_id)
    if analysis is None:
        raise HTTPException(
            status_code=404, detail="no analysis yet; POST .../analyze first"
        )
    payload = analysis.model_dump(mode="json")
    payload["provenance_counts"] = analysis.counts_by_provenance()
    return {"ok": True, "analysis": payload}


@router.post("/conversations/{conversation_id}/selection")
def set_selection(conversation_id: str, body: SelectionRequest) -> dict:
    analysis = _analyses.get(conversation_id)
    if analysis is None:
        raise HTTPException(
            status_code=404, detail="no analysis yet; POST .../analyze first"
        )
    report = selection_report(analysis, body.bridge_ids, body.threshold)
    return {"ok": True, "selection": report}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str) -> dict:
    removed = get_store().delete(conversation_id)
    _analyses.pop(conversation_id, None)
    if not removed:
        raise HTTPException(status_code=404, detail="unknown conversation")
    return {"ok": True}


@router.get("/llm/health")
async def llm_health() -> dict:
    status = await key_status()
    return {"ok": True, "llm": status}


def _serialise(convo: dict) -> dict:
    return {
        "id": convo["id"],
        "topic": convo["topic"],
        "party_a": convo["party_a"],
        "party_b": convo["party_b"],
        "created_at": convo["created_at"],
        "updated_at": convo["updated_at"],
        "turns": [
            {
                "index": t.index,
                "speaker": t.speaker,
                "text": t.text,
                "created_at": t.created_at,
            }
            for t in convo["turns"]
        ],
    }


__all__ = ["router", "get_store", "set_store"]
