/**
 * Pure-JS mirror of the 22-byte Glyphlang binary wire codec (Milestone 6).
 * Byte-for-byte parity with apps/chibi_tribes/glyph_ir.py:
 *   WIRE_FMT = "!BIHHBHB4BBI" (big-endian, 18-byte body + 4-byte zlib CRC32).
 * No dependencies; usable from browsers, WebRTC data channels, and LoRa bridges.
 */
export const WIRE_VERSION = 1;
export const WIRE_SIZE = 22;
export const CRC32_POLY = 0xEDB88320;
export const MEMBRANE_CODES = [
  "AURA_SKIN",
  "DASHED_SHELL",
  "ROOT_BARRIER",
  "OSMOTIC_VEIL",
  "SANCTUARY_SHELL",
];
export const MEMBRANE_TO_ID = Object.fromEntries(MEMBRANE_CODES.map((m, i) => [m, i]));
export const ID_TO_MEMBRANE = Object.fromEntries(MEMBRANE_CODES.map((m, i) => [i, m]));

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) {
      c = (c & 1) ? (CRC32_POLY ^ (c >>> 1)) : (c >>> 1);
    }
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes, start = 0, end = bytes.length) {
  let crc = 0xFFFFFFFF;
  for (let i = start; i < end; i++) {
    crc = CRC_TABLE[(crc ^ bytes[i]) & 0xFF] ^ (crc >>> 8);
  }
  return (crc ^ 0xFFFFFFFF) >>> 0;
}

function toInt(value) {
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : 0;
}

/**
 * Pack a WireUtterance-shaped object into a 22-byte big-endian frame.
 * Fields match glyph_ir.py: lamport_clock, speaker_hash16, target_hash16,
 * pose_id, eye, brow, mouth, accent, membrane_kind, glyph_ids, world_pin_id.
 */
export function packUtteranceBinary(u = {}) {
  const glyphs = Array.isArray(u.glyph_ids) ? u.glyph_ids : [];
  if (glyphs.length > 4) {
    throw new Error("Wire frame supports 0..4 glyph IDs");
  }
  for (const g of glyphs) {
    if (!Number.isInteger(g) || g < 0 || g > 255) {
      throw new Error("glyph_ids must be integers 0..255");
    }
  }
  let memId;
  if (typeof u.membrane_kind === "string") {
    if (!Object.prototype.hasOwnProperty.call(MEMBRANE_TO_ID, u.membrane_kind)) {
      throw new Error(`Unknown membrane_kind: ${u.membrane_kind}`);
    }
    memId = MEMBRANE_TO_ID[u.membrane_kind];
  } else if (
    Number.isInteger(u.membrane_id) &&
    Object.prototype.hasOwnProperty.call(ID_TO_MEMBRANE, u.membrane_id)
  ) {
    memId = u.membrane_id;
  } else {
    throw new Error("Unknown membrane_kind");
  }
  const clock = toInt(u.lamport_clock) >>> 0;
  const speaker = toInt(u.speaker_hash16) & 0xFFFF;
  const target = toInt(u.target_hash16) & 0xFFFF;
  const pose = toInt(u.pose_id) & 0xFF;
  const faceBits = (
    ((toInt(u.eye) & 0x0F) << 12) |
    ((toInt(u.brow) & 0x0F) << 8) |
    ((toInt(u.mouth) & 0x0F) << 4) |
    (toInt(u.accent) & 0x0F)
  ) & 0xFFFF;
  const memLen = ((memId & 0x0F) << 4) | (glyphs.length & 0x0F);
  const padded = [glyphs[0] ?? 255, glyphs[1] ?? 255, glyphs[2] ?? 255, glyphs[3] ?? 255];
  const pin = toInt(u.world_pin_id) & 0xFF;

  const buf = new ArrayBuffer(WIRE_SIZE);
  const view = new DataView(buf);
  const bytes = new Uint8Array(buf);
  view.setUint8(0, WIRE_VERSION);
  view.setUint32(1, clock, false);
  view.setUint16(5, speaker, false);
  view.setUint16(7, target, false);
  view.setUint8(9, pose);
  view.setUint16(10, faceBits, false);
  view.setUint8(12, memLen);
  view.setUint8(13, padded[0] & 0xFF);
  view.setUint8(14, padded[1] & 0xFF);
  view.setUint8(15, padded[2] & 0xFF);
  view.setUint8(16, padded[3] & 0xFF);
  view.setUint8(17, pin);
  view.setUint32(18, crc32(bytes, 0, 18), false);
  return bytes;
}

/**
 * Unpack and CRC-verify a 22-byte big-endian Glyphlang wire frame.
 * Check order mirrors glyph_ir.py: size -> CRC -> version -> membrane id.
 */
export function unpackUtteranceBinary(frame) {
  let bytes;
  if (frame instanceof Uint8Array) bytes = frame;
  else if (frame instanceof ArrayBuffer) bytes = new Uint8Array(frame);
  else throw new Error("Wire frame must be Uint8Array or ArrayBuffer");
  if (bytes.length !== WIRE_SIZE) {
    throw new Error(`Invalid frame size: ${bytes.length}`);
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const expectedCrc = view.getUint32(18, false) >>> 0;
  const actualCrc = crc32(bytes, 0, 18);
  if (actualCrc !== expectedCrc) {
    throw new Error("Wire frame CRC32 mismatch");
  }
  const version = view.getUint8(0);
  if (version !== WIRE_VERSION) {
    throw new Error(`Unsupported wire version: ${version}`);
  }
  const clock = view.getUint32(1, false);
  const speaker = view.getUint16(5, false);
  const target = view.getUint16(7, false);
  const pose = view.getUint8(9);
  const faceBits = view.getUint16(10, false);
  const memLen = view.getUint8(12);
  const memId = (memLen >> 4) & 0x0F;
  const count = memLen & 0x0F;
  if (!Object.prototype.hasOwnProperty.call(ID_TO_MEMBRANE, memId)) {
    throw new Error(`Unsupported membrane id: ${memId}`);
  }
  const glyphs = [
    view.getUint8(13),
    view.getUint8(14),
    view.getUint8(15),
    view.getUint8(16),
  ];
  return {
    lamport_clock: clock,
    speaker_hash16: speaker,
    target_hash16: target,
    pose_id: pose,
    eye: (faceBits >> 12) & 0x0F,
    brow: (faceBits >> 8) & 0x0F,
    mouth: (faceBits >> 4) & 0x0F,
    accent: faceBits & 0x0F,
    membrane_kind: ID_TO_MEMBRANE[memId],
    glyph_ids: glyphs.slice(0, Math.min(count, 4)),
    world_pin_id: view.getUint8(17),
  };
}

export function frameToHex(frame) {
  const bytes = frame instanceof Uint8Array ? frame : new Uint8Array(frame);
  return Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function hexToFrame(hex) {
  const clean = String(hex || "").trim().toLowerCase();
  if (!/^[0-9a-f]*$/.test(clean) || clean.length % 2 !== 0) {
    throw new Error("hex string must have an even number of 0-9a-f chars");
  }
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

/**
 * Cross-language parity vectors generated by Python pack_utterance_binary().
 * The same (fields, hex) pairs are asserted in tests/test_chibi_tribes.py.
 */
export const WIRE_PARITY_VECTORS = [
  {
    label: "baseline_sanctuary",
    fields: {
      lamport_clock: 305, speaker_hash16: 4386, target_hash16: 13124, pose_id: 1,
      eye: 2, brow: 3, mouth: 4, accent: 5, membrane_kind: "SANCTUARY_SHELL",
      glyph_ids: [52, 54, 55, 62], world_pin_id: 4,
    },
    hex: "010000013111223344012345443436373e04b83c4161",
  },
  {
    label: "zeroed_aura",
    fields: {
      lamport_clock: 0, speaker_hash16: 0, target_hash16: 0, pose_id: 0,
      eye: 0, brow: 0, mouth: 0, accent: 0, membrane_kind: "AURA_SKIN",
      glyph_ids: [], world_pin_id: 0,
    },
    hex: "01000000000000000000000000ffffffff00b194714e",
  },
  {
    label: "custom_high_root",
    fields: {
      lamport_clock: 4294967295, speaker_hash16: 43981, target_hash16: 1, pose_id: 255,
      eye: 5, brow: 5, mouth: 5, accent: 6, membrane_kind: "ROOT_BARRIER",
      glyph_ids: [0, 63, 64, 127], world_pin_id: 200,
    },
    hex: "01ffffffffabcd0001ff555624003f407fc8063634a7",
  },
  {
    label: "dashed_boundary",
    fields: {
      lamport_clock: 42, speaker_hash16: 3855, target_hash16: 61680, pose_id: 3,
      eye: 1, brow: 0, mouth: 1, accent: 2, membrane_kind: "DASHED_SHELL",
      glyph_ids: [0, 4], world_pin_id: 255,
    },
    hex: "010000002a0f0ff0f0031012120004ffffff2fc4e882",
  },
  {
    label: "osmotic_veil_high_glyph",
    fields: {
      lamport_clock: 7, speaker_hash16: 1, target_hash16: 2, pose_id: 2,
      eye: 4, brow: 1, mouth: 3, accent: 6, membrane_kind: "OSMOTIC_VEIL",
      glyph_ids: [200], world_pin_id: 0,
    },
    hex: "01000000070001000202413631c8ffffff00975c8ddf",
  },
  {
    label: "mask_truncation_root",
    fields: {
      lamport_clock: 8589934591, speaker_hash16: 74565, target_hash16: 109517, pose_id: 511,
      eye: 31, brow: 47, mouth: 63, accent: 79, membrane_kind: "ROOT_BARRIER",
      glyph_ids: [53], world_pin_id: 511,
    },
    hex: "01ffffffff2345abcdffffff2135ffffffffc188a933",
  },
];

/**
 * Optional self-test (run from devtools): packs/unpacks every parity vector
 * and verifies byte-for-byte equality against Python-generated hex.
 */
export function verifyWireParityVectors() {
  const failures = [];
  let passed = 0;
  for (const vector of WIRE_PARITY_VECTORS) {
    try {
      const frame = packUtteranceBinary(vector.fields);
      const hex = frameToHex(frame);
      if (hex !== vector.hex) {
        failures.push({ label: vector.label, reason: "pack mismatch", actual: hex, expected: vector.hex });
        continue;
      }
      const decoded = unpackUtteranceBinary(frame);
      const round = frameToHex(packUtteranceBinary(decoded));
      if (round !== vector.hex) {
        failures.push({ label: vector.label, reason: "round-trip mismatch", actual: round });
        continue;
      }
      passed += 1;
    } catch (err) {
      failures.push({ label: vector.label, reason: String((err && err.message) || err) });
    }
  }
  return { ok: failures.length === 0, passed, total: WIRE_PARITY_VECTORS.length, failures };
}
