/**
 * Swappable local-first TransportAdapter for Chibi Tribes.
 * Phase 1: HttpSyncTransport (talks to server/relay.py over HTTP JSON)
 * Phase 2: Swap in WebRTCTransport
 * Phase 3: Swap in WebSerial / BLE-to-LoRa binary frame transport (<= 22 bytes)
 */
export class HttpSyncTransport {
  constructor(baseUrl = "") {
    this.baseUrl = baseUrl;
  }

  async fetchState() {
    const res = await fetch(`${this.baseUrl}/api/state`);
    if (!res.ok) throw new Error(`State fetch failed (${res.status})`);
    return res.json();
  }

  async sendUtterance(payload) {
    const res = await fetch(`${this.baseUrl}/api/utterance`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`Utterance failed (${res.status})`);
    return res.json();
  }

  async saveCustomGlyph(payload) {
    const res = await fetch(`${this.baseUrl}/api/custom_glyph`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`Custom glyph failed (${res.status})`);
    return res.json();
  }

  async adoptCustomGlyph(customId) {
    const res = await fetch(`${this.baseUrl}/api/adopt`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ custom_id: customId }),
    });
    if (!res.ok) throw new Error(`Adopt failed (${res.status})`);
    return res.json();
  }
}
