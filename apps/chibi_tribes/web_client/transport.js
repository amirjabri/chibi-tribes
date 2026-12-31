/**
 * Swappable local-first TransportAdapter for Chibi Tribes v7.
 * Supports real-time multi-phone room push via pure-stdlib SSE (/api/stream)
 * with automatic versioned polling fallback (/api/state?since=<rev>).
 */
export class HttpSyncTransport {
  constructor(baseUrl = "", options = {}) {
    this.baseUrl = baseUrl;
    this._es = null;
    this._pollTimer = null;
    // Opt-in only: default null keeps LAN SSE/HTTP behavior byte-for-byte unchanged.
    this.envelopeSigner = options.envelopeSigner || null;
  }

  async _post(path, payload = {}) {
    const res = await fetch(`${this.baseUrl}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`${path} failed (${res.status})`);
    return res.json();
  }

  async fetchState(sinceRev = 0) {
    const q = sinceRev ? `?since=${sinceRev}` : "";
    const res = await fetch(`${this.baseUrl}/api/state${q}`);
    if (!res.ok) throw new Error(`State fetch failed (${res.status})`);
    return res.json();
  }

  subscribeSync(getCurrentRev, onSyncMessage, onStatus) {
    this.disconnectSync();
    if (typeof EventSource !== "undefined") {
      try {
        const es = new EventSource(`${this.baseUrl}/api/stream`);
        this._es = es;
        es.addEventListener("hello", () => { if (onStatus) onStatus("LIVE"); });
        es.addEventListener("sync", (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (onSyncMessage) onSyncMessage(msg);
          } catch { /* ignore malformed frame */ }
        });
        es.onerror = () => { if (onStatus) onStatus("SYNC"); };
        return;
      } catch {
        // Fall through to polling
      }
    }
    // Lightweight fallback polling every 2.5s
    this._pollTimer = window.setInterval(async () => {
      try {
        const data = await this.fetchState(getCurrentRev());
        if (!data.unchanged && onSyncMessage) {
          onSyncMessage({ kind: "poll", state_rev: data.state_rev, state: data.state, events: data.events });
        }
      } catch { /* ignore transient error */ }
    }, 2500);
  }

  disconnectSync() {
    if (this._es) { this._es.close(); this._es = null; }
    if (this._pollTimer) { clearInterval(this._pollTimer); this._pollTimer = null; }
  }

  joinSeat(actorId, clientName) { return this._post("/api/join", { actor_id: actorId, client_name: clientName }); }
  sendUtterance(payload) { return this._post("/api/utterance", payload); }
  saveCustomGlyph(payload) { return this._post("/api/custom_glyph", payload); }
  adoptCustomGlyph(customId) { return this._post("/api/adopt", { custom_id: customId }); }
  worldItemOp(payload) { return this._post("/api/world_items", payload); }
  postTradeOffer(payload) { return this._post("/api/trade_offer", payload); }
  simulateOvernight() { return this._post("/api/visit_overnight", {}); }
  advanceSeason() { return this._post("/api/advance_season", {}); }
  updateZonePolicy(payload) { return this._post("/api/zone_policy", payload); }
  bonfireJam(payload) { return this._post("/api/bonfire_jam", payload); }
  fishRipple(payload) { return this._post("/api/fish_ripple", payload); }
  equipInstrument(payload) { return this._post("/api/instrument", payload); }
  toggleSpiritSight(payload) { return this._post("/api/spirit_sight", payload); }
  interactWildlife(payload) { return this._post("/api/wildlife", payload); }
  moveActor(payload) { return this._post("/api/move", payload); }
  ambientTick() { return this._post("/api/ambient", {}); }
  runTribunal() { return this._post("/api/tribunal", {}); }
  startColdHearth(stage = null) { return this._post("/api/cold_hearth", stage === null ? {} : { stage }); }
  equipOutfit(payload) { return this._post("/api/outfit", payload); }
  mendOutfit(payload) { return this._post("/api/mend_outfit", payload); }
  setActiveIkaro(customId) { return this._post("/api/ikaro", { custom_id: customId }); }
  setCulturalNorm(payload) { return this._post("/api/norm", payload); }
  emitPetCue(payload) { return this._post("/api/pet_cue", payload); }
  async fetchPassport() {
    const res = await fetch(`${this.baseUrl}/api/passport`);
    if (!res.ok) throw new Error(`Passport fetch failed (${res.status})`);
    return res.json();
  }
  importPassport(packet) { return this._post("/api/passport/import", { passport: packet }); }

  setEnvelopeSigner(signer) {
    this.envelopeSigner = signer || null;
  }

  envelopeStatus() {
    return this.envelopeSigner ? this.envelopeSigner.status : "disabled";
  }

  async signOutgoingEvent(kind, payload) {
    if (!this.envelopeSigner) return null;
    return this.envelopeSigner.signEvent(kind, payload);
  }

  async _postSignedEnvelope(path, kind, payload) {
    const envelope = await this.signOutgoingEvent(kind, payload);
    if (!envelope) return this._post(path, payload);
    return this._post(path, envelope);
  }
}

// ---- Opt-in Ed25519 signed envelope (Milestone 6, Web Crypto) ----
export const ENVELOPE_FIELDS = ["event_id", "author_pubkey", "prev_hash", "payload_b64", "sig"];
export const ENVELOPE_GENESIS_PREV_HASH = "0".repeat(24);
export const MAX_ENVELOPE_PAYLOAD_BYTES = 2048;
const ENVELOPE_ID_RX = /^[A-Za-z0-9_-]{1,64}$/;
const ENVELOPE_PREV_RX = /^[0-9a-f]{24}$/;
const ENVELOPE_B64URL_RX = /^[A-Za-z0-9_-]+$/;

function bytesToBase64Url(input) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  let b64 = btoa(binary).split("+").join("-").split("/").join("_");
  while (b64.endsWith("=")) b64 = b64.slice(0, -1);
  return b64;
}

function base64UrlToBytes(str) {
  if (typeof str !== "string" || !ENVELOPE_B64URL_RX.test(str)) {
    throw new Error("invalid base64url input");
  }
  let padded = str.split("-").join("+").split("_").join("/");
  while (padded.length % 4 !== 0) padded += "=";
  const binary = atob(padded);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i);
  return out;
}

/**
 * Synchronous envelope shape gate: exact field set, bounded lengths, base64url/hex
 * patterns. Rejects oversized payload_b64 before any crypto call.
 */
export function isEnvelope(value) {
  if (!value || typeof value !== "object") return false;
  const keys = Object.keys(value);
  if (keys.length !== ENVELOPE_FIELDS.length) return false;
  for (const field of ENVELOPE_FIELDS) {
    if (typeof value[field] !== "string") return false;
  }
  if (!ENVELOPE_ID_RX.test(value.event_id)) return false;
  if (!ENVELOPE_PREV_RX.test(value.prev_hash)) return false;
  if (!ENVELOPE_B64URL_RX.test(value.author_pubkey) || value.author_pubkey.length > 64) return false;
  if (!ENVELOPE_B64URL_RX.test(value.payload_b64)) return false;
  const maxPayloadChars = Math.ceil((MAX_ENVELOPE_PAYLOAD_BYTES * 4) / 3) + 4;
  if (value.payload_b64.length > maxPayloadChars) return false;
  if (!ENVELOPE_B64URL_RX.test(value.sig) || value.sig.length > 128) return false;
  return true;
}

/**
 * Opt-in Web Crypto Ed25519 signer/verifier for P2P frames.
 * Never throws from init()/verifyEnvelope(); returns a clear status when the
 * browser lacks raw Ed25519 support (older Safari/mobile, non-secure origins).
 */
export class Ed25519EnvelopeSigner {
  constructor({ enabled = false, prevHash = ENVELOPE_GENESIS_PREV_HASH, now = null } = {}) {
    this.enabled = Boolean(enabled);
    this.prevHash = prevHash || ENVELOPE_GENESIS_PREV_HASH;
    this.ready = false;
    this.status = this.enabled ? "uninitialized" : "disabled";
    this._keyPair = null;
    this._pubB64 = "";
    this._counter = 0;
    this._now = typeof now === "function" ? now : () => Date.now();
  }

  static async isSupported() {
    try {
      if (!globalThis.crypto || !globalThis.crypto.subtle) return false;
      const pair = await globalThis.crypto.subtle.generateKey(
        { name: "Ed25519" }, true, ["sign", "verify"]
      );
      return Boolean(pair && pair.privateKey && pair.publicKey);
    } catch {
      return false;
    }
  }

  async init() {
    if (!this.enabled) {
      this.ready = false;
      this.status = "disabled";
      return { ok: false, status: "disabled" };
    }
    if (!(await Ed25519EnvelopeSigner.isSupported())) {
      this.ready = false;
      this.status = "unsupported";
      return { ok: false, status: "unsupported", reason: "Web Crypto Ed25519 unavailable" };
    }
    try {
      this._keyPair = await globalThis.crypto.subtle.generateKey(
        { name: "Ed25519" }, true, ["sign", "verify"]
      );
      const raw = new Uint8Array(
        await globalThis.crypto.subtle.exportKey("raw", this._keyPair.publicKey)
      );
      this._pubB64 = bytesToBase64Url(raw);
      this.ready = true;
      this.status = "ready";
      return { ok: true, status: "ready", author_pubkey: this._pubB64, prev_hash: this.prevHash };
    } catch (err) {
      this._keyPair = null;
      this._pubB64 = "";
      this.ready = false;
      this.status = "error";
      return { ok: false, status: "error", reason: String((err && err.message) || err) };
    }
  }

  async signEvent(kind, payload, eventId = null) {
    if (!this.enabled || !this.ready || !this._keyPair) return null;
    const body = { k: String(kind || "event").slice(0, 32), p: payload || {} };
    const payloadBytes = new TextEncoder().encode(JSON.stringify(body));
    if (payloadBytes.length > MAX_ENVELOPE_PAYLOAD_BYTES) {
      throw new Error("envelope payload too large");
    }
    const payloadB64 = bytesToBase64Url(payloadBytes);
    const seq = this._counter++;
    const envId = eventId || `evt_${this._now()}_${seq}`;
    const prev = this.prevHash || ENVELOPE_GENESIS_PREV_HASH;
    const signingInput = `${envId}|${this._pubB64}|${prev}|${payloadB64}`;
    const sigBuf = await globalThis.crypto.subtle.sign(
      { name: "Ed25519" }, this._keyPair.privateKey, new TextEncoder().encode(signingInput)
    );
    const sig = bytesToBase64Url(new Uint8Array(sigBuf));
    const envelope = {
      event_id: envId,
      author_pubkey: this._pubB64,
      prev_hash: prev,
      payload_b64: payloadB64,
      sig,
    };
    const chainBytes = new TextEncoder().encode(`${prev}|${envId}|${payloadB64}|${sig}`);
    const digest = new Uint8Array(await globalThis.crypto.subtle.digest("SHA-256", chainBytes));
    this.prevHash = Array.from(digest)
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("")
      .slice(0, 24);
    return envelope;
  }

  async verifyEnvelope(envelope, expectedPrevHash = null) {
    if (!isEnvelope(envelope)) return false;
    if (expectedPrevHash !== null && envelope.prev_hash !== expectedPrevHash) return false;
    try {
      const pub = base64UrlToBytes(envelope.author_pubkey);
      if (pub.length !== 32) return false;
      const sig = base64UrlToBytes(envelope.sig);
      const key = await globalThis.crypto.subtle.importKey(
        "raw", pub, { name: "Ed25519" }, true, ["verify"]
      );
      const signingInput = `${envelope.event_id}|${envelope.author_pubkey}|${envelope.prev_hash}|${envelope.payload_b64}`;
      return await globalThis.crypto.subtle.verify(
        { name: "Ed25519" }, key, sig, new TextEncoder().encode(signingInput)
      );
    } catch {
      return false;
    }
  }

  decodePayload(envelope) {
    if (!isEnvelope(envelope)) return null;
    try {
      const text = new TextDecoder().decode(base64UrlToBytes(envelope.payload_b64));
      const parsed = JSON.parse(text);
      return parsed && typeof parsed === "object" ? parsed : null;
    } catch {
      return null;
    }
  }

  resetChain() {
    this.prevHash = ENVELOPE_GENESIS_PREV_HASH;
    this._counter = 0;
  }
}
