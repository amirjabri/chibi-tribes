"""Bounded loopback coach client (pure Python stdlib).

The coach is a *bounded* LLM worker, not a chat window. Three rules hold no
matter what the model says:

1. **Loopback only.** ``airgap_enforced`` means student work never leaves the
   machine: the endpoint must be ``http://127.0.0.1`` / ``localhost`` / ``::1``
   and the default transport disables HTTP proxies so an ``http_proxy``
   environment variable cannot reroute it either.
2. **Offline is a first-class answer.** If ``llama-server`` is unreachable,
   times out, or answers with garbage, the worker returns a deterministic
   fallback built from the ``VerifierVerdict`` and the ``TurnPrescription``
   (``gate_action="OFFLINE_FALLBACK"``). The notebook never crashes.
3. **Fifteen lines, one retry, then clip.** Every fenced code block in the
   reply is counted; the effective limit is
   ``min(prescription.max_code_lines, viability_floors.max_code_lines_per_turn)``
   and can never exceed 15. An over-long or empty reply earns exactly **one**
   rewrite request; if that is still over the limit the code is clipped
   deterministically at the limit and ends with
   ``# ... (paused here — predict what happens next!)``.

The offline cheatsheet is the single matching card (<= 600 chars) from
``pyxel_studio/cheatsheets/`` — no SQLite-vec, no embedding model.

Stdlib only: ``json``, ``urllib``, ``pathlib``, ``re``, ``dataclasses``.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from core.harness.canonical import canonical_json, canonical_sha256, quantize
from core.harness.charter import CharterViolation, require

from .cognitive_planner import TurnPrescription
from .manifest_schema import DEFAULT_MANIFEST_PATH, EduCartridgeManifest
from .verifiers.contracts import VerifierVerdict

#: Default HTTP budget for one completion call.
DEFAULT_TIMEOUT_S = 12.0

#: How many characters of a cheatsheet card may ride in the prompt.
MAX_CHEATSHEET_CHARS = 600

#: How many characters of student code may ride in the prompt.
MAX_STUDENT_CODE_CHARS = 600

#: Upper bound on ``max_tokens`` for the coach reply.
MAX_REPLY_TOKENS = 400

#: The only hosts the worker will talk to.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

#: Offline reference cards, keyed by lab tag.
LAB_TAGS = {
    "python": "python_basics.md",
    "pyxel": "pyxel_quickref.md",
    "sympy_z3": "sympy_z3_logic.md",
}

CHEATSHEET_DIR = DEFAULT_MANIFEST_PATH.parent / "pyxel_studio" / "cheatsheets"

#: Marker appended when a reply is clipped.
PAUSE_MARKER = "# ... (paused here — predict what happens next!)"

#: The single retry instruction (exactly one is ever issued).
RETRY_INSTRUCTION = (
    "Rewrite in <= %d lines of code; give only the next micro-step and one "
    "prediction question."
)

#: ``model_id`` reported for a deterministic offline reply.
OFFLINE_MODEL_ID = "offline-fallback"


class LlmWorkerError(CharterViolation):
    """Base class for everything the worker refuses or cannot do."""


class LlmTransportError(LlmWorkerError):
    """The loopback server was unreachable, timed out, or returned junk."""


class LlmResponseError(LlmWorkerError):
    """The reply was not an OpenAI-compatible chat completion."""


Transport = Callable[[str, Mapping[str, Any], float], Mapping[str, Any]]


# ---------------------------------------------------------------------------
# Fenced code blocks: extract, count, clip
# ---------------------------------------------------------------------------


def extract_code_blocks(content: str) -> list[str]:
    """Return the contents of every fenced block, tolerating an unclosed fence."""
    blocks: list[str] = []
    current: list[str] = []
    in_block = False
    for line in (content or "").splitlines():
        if line.strip().startswith("```"):
            if in_block:
                blocks.append("\n".join(current))
                current = []
                in_block = False
            else:
                in_block = True
                current = []
            continue
        if in_block:
            current.append(line)
    if in_block and current:
        blocks.append("\n".join(current))
    return blocks


def count_code_lines(content: str) -> int:
    """Total non-blank code lines across every fenced block in ``content``."""
    total = 0
    for block in extract_code_blocks(content):
        total += sum(1 for line in block.splitlines() if line.strip())
    return total


def clip_code_blocks(content: str, max_lines: int) -> str:
    """Clip fenced blocks so ``count_code_lines(result) <= max_lines``.

    Deterministic: blocks are consumed in order, blank lines are free, and one
    line of the budget is reserved for :data:`PAUSE_MARKER` so the marker never
    pushes the reply back over the cap. A block that lost lines closes with the
    marker instead of the student's missing code.
    """
    require(
        isinstance(max_lines, int) and max_lines >= 0,
        "max_lines must be a non-negative int, got %r" % (max_lines,),
    )
    if count_code_lines(content) <= max_lines:
        return content
    use_marker = max_lines >= 1
    remaining = max(0, max_lines - 1) if use_marker else 0
    output: list[str] = []
    in_block = False
    clipped_here = False
    for line in (content or "").splitlines():
        if line.strip().startswith("```"):
            if in_block and clipped_here and use_marker:
                output.append(PAUSE_MARKER)
            output.append(line)
            in_block = not in_block
            clipped_here = False
            continue
        if in_block:
            if not line.strip():
                output.append(line)
                continue
            if remaining > 0:
                output.append(line)
                remaining -= 1
            else:
                clipped_here = True
            continue
        output.append(line)
    if in_block and clipped_here and use_marker:
        output.append(PAUSE_MARKER)
    return "\n".join(output)


def enforce_code_line_gate(content: str, max_lines: int) -> str:
    """Clip ``content`` if it exceeds ``max_lines``; otherwise return it as-is."""
    if count_code_lines(content) <= max_lines:
        return content
    return clip_code_blocks(content, max_lines)


# ---------------------------------------------------------------------------
# Offline cheatsheet card
# ---------------------------------------------------------------------------


def load_cheatsheet(
    lab_tag: str,
    directory: Path | str | None = None,
    max_chars: int = MAX_CHEATSHEET_CHARS,
) -> str:
    """Load the one matching offline card, trimmed to ``max_chars``."""
    require(
        lab_tag in LAB_TAGS,
        "unknown lab tag %r (known: %s)" % (lab_tag, sorted(LAB_TAGS)),
    )
    root = Path(CHEATSHEET_DIR if directory is None else directory)
    path = root / LAB_TAGS[lab_tag]
    require(path.is_file(), "offline cheatsheet is missing: %s" % path)
    text = path.read_text(encoding="utf-8").strip()
    if len(text) <= max_chars:
        return text
    excerpt = text[:max_chars]
    cut = excerpt.rfind("\n")
    if cut > max_chars // 2:
        excerpt = excerpt[:cut]
    return excerpt[:max_chars].rstrip()


# ---------------------------------------------------------------------------
# Loopback transport
# ---------------------------------------------------------------------------


def loopback_url_ok(url: str) -> bool:
    """True only for ``http(s)`` URLs on a loopback host."""
    if not isinstance(url, str):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    return (parts.hostname or "") in LOOPBACK_HOSTS


def default_transport(
    url: str, payload: Mapping[str, Any], timeout_s: float = DEFAULT_TIMEOUT_S
) -> Mapping[str, Any]:
    """POST ``payload`` to a loopback llama-server and decode the JSON reply.

    Proxies are disabled explicitly: an ``http_proxy`` in the environment must
    not be able to carry student work off the machine.
    """
    require(
        loopback_url_ok(url),
        "airgap_enforced: refusing to send student work to %r" % (url,),
    )
    body = json.dumps(payload, sort_keys=True).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout_s) as response:
            raw = response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise LlmTransportError(
            "llama-server unreachable at %s: %s" % (url, exc)
        ) from exc
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LlmResponseError("llama-server returned non-JSON: %s" % exc) from exc
    if not isinstance(decoded, dict):
        raise LlmResponseError(
            "llama-server reply must be a JSON object, got %s" % type(decoded).__name__
        )
    return decoded


# ---------------------------------------------------------------------------
# The reply contract
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CoachReply:
    """The gated coach reply, with a record of what the gate had to do."""

    content: str
    code_line_count: int
    retries_used: int
    gate_action: str
    model_id: str
    prompt_digest: str
    note: str = ""
    raw_code_line_count: int = 0

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "code_line_count": self.code_line_count,
            "content": self.content,
            "gate_action": self.gate_action,
            "model_id": self.model_id,
            "note": self.note,
            "prompt_digest": self.prompt_digest,
            "raw_code_line_count": self.raw_code_line_count,
            "retries_used": self.retries_used,
        }

    def digest(self) -> str:
        return canonical_sha256(self.to_canonical_dict())


def offline_fallback_content(
    prescription: TurnPrescription, verdict: VerifierVerdict | None = None
) -> str:
    """A deterministic reply for when the model cannot answer.

    Built from the prescription and the last verdict only, so the same
    situation always produces the same text (and never a code block).
    """
    lines = [
        prescription.to_four_line_directive(),
        "",
        "Coach offline: llama-server is not answering, so work the next micro-step yourself.",
    ]
    if verdict is None:
        lines.append("Verifier: not run yet.")
    elif verdict.passed:
        lines.append("Last check: passed (%s)." % verdict.verifier)
    else:
        lines.append(
            "Last check: %s — %s"
            % (
                verdict.violation_code or "FAILED",
                verdict.counterexample_or_error or "not passing yet",
            )
        )
    lines.append(
        "Write at most %d lines, then answer: %s"
        % (prescription.max_code_lines, prescription.check_question)
    )
    if prescription.grace_valve_prompt:
        lines.append(
            "Grace valve open: take a 4-bar cooldown (a tiny sprite animation or a 4-note MML bar) if you are stuck."
        )
    return "\n".join(lines)


def build_messages(
    prescription: TurnPrescription,
    lab_tag: str,
    verdict: VerifierVerdict | None = None,
    student_code: str = "",
    cheatsheet_dir: Path | str | None = None,
) -> list[dict[str, str]]:
    """Assemble the chat payload: charter, four-line directive, offline card."""
    card = load_cheatsheet(lab_tag, directory=cheatsheet_dir)
    system = "\n".join(
        [
            "You are a patient PRIMM coach for a student learning to code on a local machine.",
            "Give ONE micro-step, never more than the line budget, and always end with one concrete prediction question.",
            "Never paste a finished program. Never exceed the budget. If the student is stuck, offer the smallest next step.",
            prescription.to_four_line_directive(),
            "OFFLINE CARD (%s):" % lab_tag,
            card,
        ]
    )
    user_parts: list[str] = []
    code = (student_code or "").strip()
    if code:
        user_parts.append("STUDENT CODE (last edit):\n" + code[:MAX_STUDENT_CODE_CHARS])
    if verdict is not None:
        user_parts.append(
            "LAST VERIFIER VERDICT: " + canonical_json(verdict.to_canonical_dict())
        )
    user_parts.append(
        "Reply with the next micro-step (<= %d code lines) and one prediction question."
        % prescription.max_code_lines
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


# ---------------------------------------------------------------------------
# The worker
# ---------------------------------------------------------------------------


class LlmWorker:
    """Bounded coach client: one retry, hard line cap, never crashes."""

    def __init__(
        self,
        manifest: EduCartridgeManifest,
        hardware_plan: Any = None,
        transport: Transport | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        cheatsheet_dir: Path | str | None = None,
        endpoint_url: str | None = None,
    ) -> None:
        self.manifest = manifest
        self.hardware_plan = hardware_plan
        self.timeout_s = float(timeout_s)
        self.cheatsheet_dir = cheatsheet_dir
        self.transport: Transport = transport or default_transport
        base = manifest.hardware_tiers.api_base.rstrip("/")
        url = endpoint_url or (base + "/chat/completions")
        require(
            loopback_url_ok(url),
            "airgap_enforced: coach endpoint %r is not a loopback URL" % (url,),
        )
        self.endpoint_url = url

    # -- budgets ---------------------------------------------------------
    @property
    def floor_lines(self) -> int:
        """The immutable per-turn code floor from ``viability_floors``."""
        return int(self.manifest.viability_floors.max_code_lines_per_turn)

    def effective_max_lines(self, prescription: TurnPrescription) -> int:
        """``min(prescription budget, floor)`` — never more than 15 lines."""
        return min(int(prescription.max_code_lines), self.floor_lines)

    def _model_hint(self) -> str:
        if self.hardware_plan is not None:
            recommended = getattr(self.hardware_plan, "recommended_model", "")
            if recommended:
                return str(recommended)
        return "local-coach"

    # -- transport -------------------------------------------------------
    def _payload(
        self, messages: Sequence[Mapping[str, str]], max_tokens: int = MAX_REPLY_TOKENS
    ) -> dict[str, Any]:
        return {
            "model": self._model_hint(),
            "messages": [dict(message) for message in messages],
            "temperature": float(self.manifest.hardware_tiers.temperature),
            "max_tokens": int(max_tokens),
            "stream": False,
        }

    def complete(
        self, messages: Sequence[Mapping[str, str]], *, max_tokens: int = MAX_REPLY_TOKENS
    ) -> tuple[str, str]:
        """One raw bounded completion: ``(content, model_id)``.

        Used by callers that are not a PRIMM turn (the game director).
        """
        return self._complete(messages, max_tokens=max_tokens)

    def _complete(
        self, messages: Sequence[Mapping[str, str]], max_tokens: int = MAX_REPLY_TOKENS
    ) -> tuple[str, str]:
        payload = self._payload(messages, max_tokens)
        try:
            response = self.transport(self.endpoint_url, payload, self.timeout_s)
        except LlmWorkerError:
            raise
        except Exception as exc:  # a transport bug must not crash the notebook
            raise LlmTransportError("coach transport failed: %s" % exc) from exc
        if not isinstance(response, Mapping):
            raise LlmResponseError(
                "coach reply must be a mapping, got %s" % type(response).__name__
            )
        choices = response.get("choices")
        if (
            not isinstance(choices, Sequence)
            or isinstance(choices, (str, bytes))
            or not choices
        ):
            raise LlmResponseError("coach reply has no choices")
        first = choices[0]
        if not isinstance(first, Mapping):
            raise LlmResponseError("coach reply choices[0] is not an object")
        message = first.get("message")
        if not isinstance(message, Mapping):
            raise LlmResponseError("coach reply has no message")
        content = message.get("content", "")
        if content is None:
            content = ""
        if not isinstance(content, str):
            raise LlmResponseError("coach message content is not a string")
        return content, str(response.get("model") or self._model_hint())

    # -- the gate --------------------------------------------------------
    def _needs_retry(self, content: str, effective: int, force_nonempty: bool) -> bool:
        if not content.strip():
            return force_nonempty
        return count_code_lines(content) > effective

    def _offline(
        self,
        prescription: TurnPrescription,
        verdict: VerifierVerdict | None,
        prompt_digest: str,
        note: str,
    ) -> CoachReply:
        content = offline_fallback_content(prescription, verdict)
        return CoachReply(
            content=content,
            code_line_count=count_code_lines(content),
            retries_used=0,
            gate_action="OFFLINE_FALLBACK",
            model_id=OFFLINE_MODEL_ID,
            prompt_digest=prompt_digest,
            note=note,
        )

    def coach(
        self,
        prescription: TurnPrescription,
        *,
        lab_tag: str = "python",
        verdict: VerifierVerdict | None = None,
        student_code: str = "",
    ) -> CoachReply:
        """Ask the coach for the next micro-step, then gate the answer."""
        require(
            lab_tag in LAB_TAGS,
            "unknown lab tag %r (known: %s)" % (lab_tag, sorted(LAB_TAGS)),
        )
        messages = build_messages(
            prescription, lab_tag, verdict, student_code, self.cheatsheet_dir
        )
        prompt_digest = canonical_sha256({"messages": messages, "model": self._model_hint()})
        effective = self.effective_max_lines(prescription)
        force_nonempty = bool(self.manifest.hardware_tiers.force_nonempty_content)

        try:
            content, model_id = self._complete(messages)
        except LlmWorkerError as exc:
            return self._offline(prescription, verdict, prompt_digest, str(exc))

        retries = 0
        action = "PASS"
        raw_lines = count_code_lines(content)
        if self._needs_retry(content, effective, force_nonempty):
            retries = 1
            retry_messages = list(messages) + [
                {"role": "user", "content": RETRY_INSTRUCTION % effective}
            ]
            try:
                second, model_id = self._complete(retry_messages)
            except LlmWorkerError as exc:
                return self._offline(prescription, verdict, prompt_digest, str(exc))
            raw_lines = count_code_lines(second)
            if second.strip():
                if raw_lines <= effective:
                    content, action = second, "RETRY_PASS"
                else:
                    content = clip_code_blocks(second, effective)
                    action = "CLIPPED_AFTER_RETRY"
            else:
                content = offline_fallback_content(prescription, verdict)
                model_id = OFFLINE_MODEL_ID
                action = "EMPTY_REJECTED"
                raw_lines = 0

        return CoachReply(
            content=content,
            code_line_count=count_code_lines(content),
            retries_used=retries,
            gate_action=action,
            model_id=model_id,
            prompt_digest=prompt_digest,
            raw_code_line_count=raw_lines,
        )


def request_coach_reply(
    manifest: EduCartridgeManifest,
    prescription: TurnPrescription,
    *,
    lab_tag: str = "python",
    verdict: VerifierVerdict | None = None,
    student_code: str = "",
    hardware_plan: Any = None,
    transport: Transport | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    cheatsheet_dir: Path | str | None = None,
    endpoint_url: str | None = None,
) -> CoachReply:
    """One-shot convenience wrapper around :class:`LlmWorker`."""
    worker = LlmWorker(
        manifest,
        hardware_plan=hardware_plan,
        transport=transport,
        timeout_s=timeout_s,
        cheatsheet_dir=cheatsheet_dir,
        endpoint_url=endpoint_url,
    )
    return worker.coach(
        prescription, lab_tag=lab_tag, verdict=verdict, student_code=student_code
    )
