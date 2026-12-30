"""Canonical 64-symbol Glyphlang IR, parser, and compact <=32B binary wire codec.

Pure Python standard library. Synchronized with assets/atlas_manifest.json.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import struct
from typing import Literal, Optional

MANIFEST_PATH = Path(__file__).parent / "assets" / "atlas_manifest.json"


def _load_manifest() -> dict:
    with MANIFEST_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


MANIFEST = _load_manifest()

ID_TO_CODE: dict[int, str] = {g["id"]: g["code"] for g in MANIFEST["glyphs"]}
CODE_TO_ID: dict[str, int] = {g["code"]: g["id"] for g in MANIFEST["glyphs"]}
CANONICAL_EMOJI: dict[str, str] = {g["code"]: g["emoji"] for g in MANIFEST["glyphs"]}

MEMBRANE_CODES: list[str] = [m["id"] for m in MANIFEST["membranes"]]
MEMBRANE_TO_ID: dict[str, int] = {m: i for i, m in enumerate(MEMBRANE_CODES)}
ID_TO_MEMBRANE: dict[int, str] = {i: m for i, m in enumerate(MEMBRANE_CODES)}

TONE_IDS: set[str] = {g["code"] for g in MANIFEST["glyphs"] if g["id"] >= 51}

# Common near-miss LLM/user emojis -> canonical code
SYNONYM_MAP: dict[str, str] = {v: k for k, v in CANONICAL_EMOJI.items()}
SYNONYM_MAP.update({
    "🏕": "HEARTH", "🪵": "HEARTH", "🕯": "HEARTH",
    "😴": "FALLOW", "💤": "FALLOW", "🛏": "FALLOW",
    "🌿": "SPROUT", "🍀": "SPROUT", "🌾": "SPROUT",
    "🍖": "MEAL", "🍎": "MEAL", "🍲": "MEAL",
    "🌊": "FLOW", "💦": "FLOW",
    "⛩": "THRESHOLD", "🌉": "THRESHOLD",
    "🏡": "ENCLAVE", "🛖": "ENCLAVE",
    "🎁": "KULA", "🌰": "KULA",
    "❤": "VITALITY", "💚": "VITALITY",
    "♨": "HEAT", "🥵": "HEAT",
    "🌬": "BREATH", "🍃": "BREATH",
    "🌩": "PUNCTURE", "⚠": "PUNCTURE",
    "->": "FLOW_FWD", "<-": "FLOW_BACK",
    "🤢": "TOXIN", "☣": "TOXIN",
})

SORTED_SYMBOLS = sorted(SYNONYM_MAP.keys(), key=len, reverse=True)
IDENT_RE = re.compile(r"_[A-Za-z0-9]+")

TWO_CHAR_TOKS = {"(*": "L_SANC", "*)": "R_SANC", "=>": "CAUSES"}
ONE_CHAR_TOKS = {
    "(": "L_AURA", ")": "R_AURA", "[": "L_BARR", "]": "R_BARR",
    "{": "L_OSMO", "}": "R_OSMO", "<": "L_DASH", ">": "R_DASH",
    "+": "PLUS", ",": "COMMA", "|": "PIPE", ":": "COLON", "!": "BANG",
}
MEMBRANE_PAIRS = {
    "L_AURA": ("R_AURA", "AURA_SKIN"),
    "L_BARR": ("R_BARR", "ROOT_BARRIER"),
    "L_OSMO": ("R_OSMO", "OSMOTIC_VEIL"),
    "L_DASH": ("R_DASH", "DASHED_SHELL"),
    "L_SANC": ("R_SANC", "SANCTUARY_SHELL"),
}
MEM_DELIMS = {
    "AURA_SKIN": ("(", ")"),
    "ROOT_BARRIER": ("[", "]"),
    "OSMOTIC_VEIL": ("{", "}"),
    "DASHED_SHELL": ("<", ">"),
    "SANCTUARY_SHELL": ("(*", "*)"),
}


@dataclass(frozen=True)
class Atom:
    glyph: str
    entity: Optional[str] = None
    kind: Literal["atom"] = "atom"


@dataclass(frozen=True)
class Op:
    symbol: str
    kind: Literal["op"] = "op"


@dataclass(frozen=True)
class Membrane:
    membrane_kind: Literal[
        "AURA_SKIN", "ROOT_BARRIER", "OSMOTIC_VEIL", "DASHED_SHELL", "SANCTUARY_SHELL"
    ]
    body: tuple[object, ...]
    allow: tuple[str, ...] = ()
    reflect: tuple[str, ...] = ()
    kind: Literal["membrane"] = "membrane"


@dataclass(frozen=True)
class ParseResult:
    nodes: tuple[object, ...]
    synonym_folds: tuple[tuple[str, str], ...]
    tone_tags: tuple[str, ...]


@dataclass(frozen=True)
class Token:
    ttype: str
    value: str
    raw: str = ""


def tokenize(text: str) -> tuple[list[Token], list[tuple[str, str]]]:
    cleaned = text.replace("\ufe0f", "")
    tokens: list[Token] = []
    folds: list[tuple[str, str]] = []
    i, n = 0, len(cleaned)

    while i < n:
        if cleaned[i].isspace():
            i += 1
            continue

        two = cleaned[i:i + 2]
        if two in TWO_CHAR_TOKS:
            tokens.append(Token(TWO_CHAR_TOKS[two], two, two))
            i += 2
            continue

        matched_sym = None
        for sym in SORTED_SYMBOLS:
            if cleaned.startswith(sym, i):
                matched_sym = sym
                break

        if matched_sym is not None:
            canon = SYNONYM_MAP[matched_sym]
            if matched_sym != CANONICAL_EMOJI[canon]:
                folds.append((matched_sym, canon))
            i += len(matched_sym)
            entity = None
            m = IDENT_RE.match(cleaned, i)
            if m:
                entity = m.group(0)[1:]
                i = m.end()
            val = f"{canon}:{entity}" if entity else canon
            tokens.append(Token("GLYPH", val, matched_sym))
            continue

        ch = cleaned[i]
        if ch in ONE_CHAR_TOKS:
            tokens.append(Token(ONE_CHAR_TOKS[ch], ch, ch))
            i += 1
            continue

        raise ValueError(f"Unknown character at index {i}: {cleaned[i:i+6]!r}")

    return tokens, folds


class Parser:
    def __init__(self, tokens: list[Token], max_depth: int = 2):
        self.toks = tokens
        self.pos = 0
        self.max_depth = max_depth
        self.tones: list[str] = []

    def peek(self, offset: int = 0) -> Optional[Token]:
        idx = self.pos + offset
        return self.toks[idx] if idx < len(self.toks) else None

    def consume(self, expected: Optional[str] = None) -> Token:
        tok = self.peek()
        if tok is None:
            raise ValueError(f"Unexpected end of input (expected {expected})")
        if expected and tok.ttype != expected:
            raise ValueError(f"Expected {expected}, got {tok.ttype} ({tok.value!r})")
        self.pos += 1
        return tok

    def parse_seq(self, stop_type: Optional[str] = None, depth: int = 0) -> tuple[object, ...]:
        items: list[object] = []
        while (tok := self.peek()) is not None:
            if stop_type and tok.ttype == stop_type:
                break
            if tok.ttype in MEMBRANE_PAIRS:
                if depth >= self.max_depth:
                    raise ValueError(f"Membrane nesting exceeded max_depth={self.max_depth}")
                items.append(self.parse_membrane(depth=depth + 1))
            elif tok.ttype == "GLYPH":
                self.consume()
                glyph, _, ent = tok.value.partition(":")
                if glyph in TONE_IDS:
                    self.tones.append(glyph)
                items.append(Atom(glyph=glyph, entity=ent or None))
            elif tok.ttype in ("PLUS", "COLON", "PIPE", "CAUSES"):
                self.consume()
                items.append(Op(symbol=tok.value))
            else:
                raise ValueError(f"Unexpected token {tok.ttype} ({tok.value!r})")
        return tuple(items)

    def parse_membrane(self, depth: int) -> Membrane:
        open_tok = self.consume()
        close_type, mem_kind = MEMBRANE_PAIRS[open_tok.ttype]
        body = self.parse_seq(stop_type=close_type, depth=depth)
        self.consume(close_type)

        allow: list[str] = []
        reflect: list[str] = []
        if mem_kind == "OSMOTIC_VEIL" and self.peek() and self.peek().ttype == "L_AURA":
            nxt = self.peek(1)
            if nxt and nxt.ttype in ("PLUS", "BANG"):
                self.consume("L_AURA")
                while True:
                    sign = self.consume()
                    if sign.ttype not in ("PLUS", "BANG"):
                        raise ValueError("Osmotic filter entries must start with '+' or '!'")
                    g_tok = self.consume("GLYPH")
                    glyph = g_tok.value.split(":")[0]
                    (allow if sign.ttype == "PLUS" else reflect).append(glyph)
                    if self.peek() and self.peek().ttype == "COMMA":
                        self.consume("COMMA")
                    else:
                        break
                self.consume("R_AURA")

        return Membrane(
            membrane_kind=mem_kind, body=body, allow=tuple(allow), reflect=tuple(reflect)
        )


def parse_glyphlang(text: str, max_depth: int = 2) -> ParseResult:
    tokens, folds = tokenize(text)
    parser = Parser(tokens, max_depth=max_depth)
    nodes = parser.parse_seq()
    if parser.pos != len(tokens):
        raise ValueError(f"Unconsumed tokens starting at {tokens[parser.pos]}")
    return ParseResult(nodes=nodes, synonym_folds=tuple(folds), tone_tags=tuple(parser.tones))


def render_canonical(nodes: tuple[object, ...]) -> str:
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, Atom):
            sym = CANONICAL_EMOJI[node.glyph]
            parts.append(f"{sym}_{node.entity}" if node.entity else sym)
        elif isinstance(node, Op):
            parts.append(node.symbol)
        elif isinstance(node, Membrane):
            l_d, r_d = MEM_DELIMS[node.membrane_kind]
            inner = render_canonical(node.body)
            rendered = f"{l_d} {inner} {r_d}"
            if node.allow or node.reflect:
                flts = [f"+{CANONICAL_EMOJI[g]}" for g in node.allow] + [
                    f"!{CANONICAL_EMOJI[g]}" for g in node.reflect
                ]
                rendered += f" ({', '.join(flts)})"
            parts.append(rendered)
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Compact Binary Wire Codec (<= 24 bytes per 4-channel utterance for Mesh/LoRa)
# ---------------------------------------------------------------------------
# Layout (22 bytes fixed):
#   B  version (1)
#   I  lamport_clock (4)
#   H  speaker_hash16 (2)
#   H  target_hash16 (2)
#   B  pose_id (1)
#   H  packed_face (eye:4 | brow:4 | mouth:4 | accent:4) (2)
#   B  membrane_and_len (membrane_id:4 | glyph_count:4) (1)
#   4B glyph_ids[0..3] (0..127, 255=empty) (4)
#   B  world_pin_id (0=none, 1..255) (1)
#   I  crc32_short (4)
WIRE_FMT = "!BIHHBHB4BBI"
WIRE_VERSION = 1


@dataclass(frozen=True)
class WireUtterance:
    lamport_clock: int
    speaker_hash16: int
    target_hash16: int
    pose_id: int
    eye: int
    brow: int
    mouth: int
    accent: int
    membrane_kind: str
    glyph_ids: tuple[int, ...]
    world_pin_id: int = 0


def pack_utterance_binary(u: WireUtterance) -> bytes:
    """Pack a 4-channel Glyphlang utterance into a deterministic 22-byte frame."""
    import zlib

    if not (0 <= len(u.glyph_ids) <= 4):
        raise ValueError("Wire frame supports 0..4 glyph IDs")
    mem_id = MEMBRANE_TO_ID[u.membrane_kind]
    face_bits = ((u.eye & 0xF) << 12) | ((u.brow & 0xF) << 8) | ((u.mouth & 0xF) << 4) | (u.accent & 0xF)
    mem_len = ((mem_id & 0xF) << 4) | (len(u.glyph_ids) & 0xF)
    padded = list(u.glyph_ids) + [255] * (4 - len(u.glyph_ids))
    header = struct.pack(
        "!BIHHBHB4BB",
        WIRE_VERSION,
        u.lamport_clock & 0xFFFFFFFF,
        u.speaker_hash16 & 0xFFFF,
        u.target_hash16 & 0xFFFF,
        u.pose_id & 0xFF,
        face_bits,
        mem_len,
        padded[0], padded[1], padded[2], padded[3],
        u.world_pin_id & 0xFF,
    )
    crc = zlib.crc32(header) & 0xFFFFFFFF
    return header + struct.pack("!I", crc)


def unpack_utterance_binary(frame: bytes) -> WireUtterance:
    """Unpack and CRC-verify a 22-byte Glyphlang wire frame."""
    import zlib

    if len(frame) != struct.calcsize(WIRE_FMT):
        raise ValueError(f"Invalid frame size: {len(frame)}")
    body, expected_crc = frame[:-4], struct.unpack("!I", frame[-4:])[0]
    actual_crc = zlib.crc32(body) & 0xFFFFFFFF
    if actual_crc != expected_crc:
        raise ValueError("Wire frame CRC32 mismatch")
    ver, clock, spk, tgt, pose, face_bits, mem_len, g0, g1, g2, g3, pin = struct.unpack(
        "!BIHHBHB4BB", body
    )
    if ver != WIRE_VERSION:
        raise ValueError(f"Unsupported wire version: {ver}")
    mem_id = (mem_len >> 4) & 0xF
    count = mem_len & 0xF
    glyphs = tuple([g0, g1, g2, g3][:count])
    return WireUtterance(
        lamport_clock=clock,
        speaker_hash16=spk,
        target_hash16=tgt,
        pose_id=pose,
        eye=(face_bits >> 12) & 0xF,
        brow=(face_bits >> 8) & 0xF,
        mouth=(face_bits >> 4) & 0xF,
        accent=face_bits & 0xF,
        membrane_kind=ID_TO_MEMBRANE[mem_id],
        glyph_ids=glyphs,
        world_pin_id=pin,
    )
