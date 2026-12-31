/**
 * Swappable local-first TransportAdapter for Chibi Tribes v7.
 * Supports real-time multi-phone room push via pure-stdlib SSE (/api/stream)
 * with automatic versioned polling fallback (/api/state?since=<rev>).
 */
export class HttpSyncTransport {
  constructor(baseUrl = "") {
    this.baseUrl = baseUrl;
    this._es = null;
    this._pollTimer = null;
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
}
