/**
 * Chibi Tribes v5 — Polyphonic 6-Instrument Shamanic Bonfire & Lookahead Circle Synth.
 * Instruments:
 *   - hand_drum    : Pitch-enveloped shamanic frame drum thump + crisp rim tap
 *   - bamboo_flute : Breathy sine/triangle river flute with subtle vibrato LFO
 *   - gourd_rattle : Bandpass-filtered white noise shaker burst
 *   - didgeridoo   : Low modulated harmonic cedar drone (C2 / G2)
 *   - bone_chimes  : Sparkling high pentatonic metallic bells
 *   - throat_voice : Formant-filtered chibi chant modulated by face_spec
 */
let audioCtx = null;
let noiseBuffer = null;
let circleTimer = null;
let nextBeatTime = 0;
let currentStep = 0;
let circleCallback = null;

const PENTA = [261.63, 293.66, 329.63, 392.00, 440.00, 523.25, 587.33, 659.25, 783.99];
const HIGH_PENTA = [523.25, 587.33, 659.25, 783.99, 880.00, 1046.50];

function ctx() {
  if (!audioCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC) audioCtx = new AC();
  }
  if (audioCtx && audioCtx.state === "suspended") audioCtx.resume();
  return audioCtx;
}

function getNoiseBuffer(c) {
  if (noiseBuffer) return noiseBuffer;
  const len = c.sampleRate * 0.25;
  const buf = c.createBuffer(1, len, c.sampleRate);
  const data = buf.getChannelData(0);
  for (let i = 0; i < len; i++) data[i] = Math.random() * 2 - 1;
  noiseBuffer = buf;
  return buf;
}

export function playInstrument(instrumentId, degree = 0, whenOffset = 0, faceSpec = null, gainScale = 1.0) {
  const c = ctx();
  if (!c) return;
  const t = Math.max(c.currentTime, c.currentTime + whenOffset);

  if (instrumentId === "hand_drum") {
    // Deep frame drum skin thump (pitch envelope 135Hz -> 54Hz)
    const osc = c.createOscillator();
    const g = c.createGain();
    osc.type = "sine";
    const startHz = degree % 2 === 0 ? 132 : 195; // bass thump vs rim tone
    osc.frequency.setValueAtTime(startHz, t);
    osc.frequency.exponentialRampToValueAtTime(degree % 2 === 0 ? 52 : 98, t + 0.14);
    g.gain.setValueAtTime(0.22 * gainScale, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.22);
    osc.connect(g).connect(c.destination);
    osc.start(t);
    osc.stop(t + 0.24);
    return;
  }

  if (instrumentId === "gourd_rattle") {
    const src = c.createBufferSource();
    src.buffer = getNoiseBuffer(c);
    const bp = c.createBiquadFilter();
    bp.type = "bandpass";
    bp.frequency.setValueAtTime(degree % 2 === 0 ? 3400 : 4800, t);
    bp.Q.setValueAtTime(2.5, t);
    const g = c.createGain();
    g.gain.setValueAtTime(0.11 * gainScale, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.075);
    src.connect(bp).connect(g).connect(c.destination);
    src.start(t);
    src.stop(t + 0.09);
    return;
  }

  if (instrumentId === "didgeridoo") {
    const osc = c.createOscillator();
    const lfo = c.createOscillator();
    const lfoGain = c.createGain();
    const lp = c.createBiquadFilter();
    const g = c.createGain();
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(degree % 2 === 0 ? 65.41 : 98.0, t); // C2 or G2
    lp.type = "lowpass";
    lp.frequency.setValueAtTime(260, t);
    lfo.frequency.setValueAtTime(5.5, t);
    lfoGain.gain.setValueAtTime(110, t);
    lfo.connect(lfoGain).connect(lp.frequency);
    g.gain.setValueAtTime(0.09 * gainScale, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.42);
    osc.connect(lp).connect(g).connect(c.destination);
    lfo.start(t); osc.start(t);
    lfo.stop(t + 0.45); osc.stop(t + 0.45);
    return;
  }

  if (instrumentId === "bamboo_flute") {
    const freq = PENTA[(Math.abs(degree) + 3) % PENTA.length];
    const osc = c.createOscillator();
    const vib = c.createOscillator();
    const vibG = c.createGain();
    const g = c.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(freq, t);
    vib.frequency.setValueAtTime(5.2, t);
    vibG.gain.setValueAtTime(4.5, t);
    vib.connect(vibG).connect(osc.frequency);
    g.gain.setValueAtTime(0.001, t);
    g.gain.linearRampToValueAtTime(0.11 * gainScale, t + 0.04);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.36);
    osc.connect(g).connect(c.destination);
    vib.start(t); osc.start(t);
    vib.stop(t + 0.38); osc.stop(t + 0.38);
    return;
  }

  if (instrumentId === "bone_chimes") {
    const freq = HIGH_PENTA[Math.abs(degree) % HIGH_PENTA.length];
    [1, 2.02].forEach((mult, idx) => {
      const osc = c.createOscillator();
      const g = c.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq * mult, t);
      g.gain.setValueAtTime((idx === 0 ? 0.09 : 0.035) * gainScale, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.48);
      osc.connect(g).connect(c.destination);
      osc.start(t); osc.stop(t + 0.50);
    });
    return;
  }

  // throat_voice (Formant chibi chant shaped by face_spec)
  const freq = degree < 0 ? 369.99 : PENTA[Math.abs(degree) % PENTA.length];
  const osc = c.createOscillator();
  const filt = c.createBiquadFilter();
  const g = c.createGain();
  osc.type = (faceSpec && (faceSpec.brow === 2 || faceSpec.brow === 5)) ? "sawtooth" : "triangle";
  osc.frequency.setValueAtTime(freq, t);
  filt.type = "bandpass";
  filt.frequency.setValueAtTime(faceSpec && faceSpec.mouth === 1 ? 1100 : 720, t);
  filt.Q.setValueAtTime(2.0, t);
  g.gain.setValueAtTime(0.11 * gainScale, t);
  g.gain.exponentialRampToValueAtTime(0.001, t + 0.28);
  osc.connect(filt).connect(g).connect(c.destination);
  osc.start(t); osc.stop(t + 0.30);
}

export function playSpiritSightDrone() {
  playInstrument("didgeridoo", 0, 0, null, 0.8);
  playInstrument("bone_chimes", 2, 0.12, null, 0.7);
  playInstrument("bone_chimes", 4, 0.28, null, 0.6);
}


const DYE_TO_INSTRUMENT = {
  1: "hand_drum",     // Charcoal
  2: "throat_voice",  // Fur Cream
  3: "gourd_rattle",  // Berry Crimson
  4: "didgeridoo",    // Clay Ochre
  5: "bamboo_flute",  // Moss Sage
  6: "bone_chimes",   // River Teal
  7: "throat_voice",  // Elder Plum
};

/**
 * Play one vertical column (x = step % 16) of a 16x16 Visual Ikaro pixel grid.
 * Caps simultaneous voices per step to 3 so the mix stays warm and clear.
 */
export function playIkaroStep(pixels, step, whenOffset = 0, faceSpec = null, gainScale = 0.62) {
  if (!Array.isArray(pixels) || pixels.length !== 256) return;
  const x = ((step % 16) + 16) % 16;
  let voices = 0;
  for (let y = 0; y < 16; y++) {
    const ci = pixels[y * 16 + x];
    if (ci > 0 && DYE_TO_INSTRUMENT[ci]) {
      const degree = (15 - y) % 8;
      playInstrument(DYE_TO_INSTRUMENT[ci], degree, whenOffset, faceSpec, gainScale);
      voices += 1;
      if (voices >= 3) break;
    }
  }
}

/**
 * Quick 16-step audio preview of a painted 16x16 pattern right from the Art Pad.
 */
export function previewIkaroPattern(pixels, faceSpec = null) {
  const c = ctx();
  if (!c || !Array.isArray(pixels)) return;
  const stepDur = 0.14;
  for (let s = 0; s < 16; s++) {
    playIkaroStep(pixels, s, s * stepDur, faceSpec, 0.72);
  }
}

export function startBonfireCircleLoop(getEnsembleState, onStep) {
  stopBonfireCircleLoop();
  const c = ctx();
  if (!c) return;
  const stepDur = 60 / 96 / 2; // 96 BPM eighth-note pulse (~0.3125s)
  nextBeatTime = c.currentTime + 0.06;
  currentStep = 0;
  circleCallback = onStep;

  circleTimer = window.setInterval(() => {
    const state = getEnsembleState();
    if (!state || !state.full_moon_active) return;
    while (nextBeatTime < c.currentTime + 0.16) {
      const offset = nextBeatTime - c.currentTime;
      const step = currentStep % 8;
      const r = state.kuramoto_r || 0.35;
      const ens = state.ensemble || {};

      // Kael on Cedar Drone (beat 0 & 4)
      if (step === 0 || step === 4) playInstrument(ens.kael || "didgeridoo", step === 0 ? 0 : 1, offset, null, 0.55);
      // Zor on Seed Rattle (off-beats 1, 3, 5, 7)
      if (step % 2 === 1) playInstrument(ens.zor || "gourd_rattle", step, offset, null, 0.45);
      // Lina on Cedar Flute (gentle pentatonic phrase on 2 & 6)
      if (step === 2 || step === 6) playInstrument(ens.lina || "bamboo_flute", (currentStep >> 1) % 5, offset, null, 0.45 + r * 0.25);
      // Soft bonfire heartbeat drum on 0 & 4 when phase-lock rises
      if (step === 0 || step === 4) playInstrument("hand_drum", step === 0 ? 0 : 1, offset, null, 0.35 + r * 0.25);
      // Play live column of the camp's active 16x16 Visual Ikaro!
      if (state.active_ikaro_pixels) {
        playIkaroStep(state.active_ikaro_pixels, currentStep % 16, offset, null, 0.42 + r * 0.25);
      }
      // Chimes swell automatically as Kuramoto r climbs >= 0.70
      if (r >= 0.70 && step === 6) playInstrument("bone_chimes", (currentStep % 6), offset, null, 0.45);

      if (circleCallback) circleCallback(currentStep % 16);
      nextBeatTime += stepDur;
      currentStep += 1;
    }
  }, 60);
}

export function stopBonfireCircleLoop() {
  if (circleTimer !== null) {
    clearInterval(circleTimer);
    circleTimer = null;
  }
}

export function playMembraneProsody(membraneKind, faceSpec = null, glyphSeq = [], activeInstrument = "throat_voice") {
  if (membraneKind === "SANCTUARY_SHELL") {
    const seq = glyphSeq.length ? glyphSeq : ["FALLOW", "RESONANCE", "HEARTH"];
    seq.forEach((g, idx) => {
      const deg = g === "CLOWN" ? -1 : (g.charCodeAt(0) + idx * 2) % PENTA.length;
      playInstrument(activeInstrument || "throat_voice", deg, idx * 0.14, faceSpec, 0.9);
    });
    return;
  }
  if (membraneKind === "DASHED_SHELL") {
    playInstrument("bamboo_flute", 1, 0, faceSpec, 0.65);
    playInstrument("bamboo_flute", 3, 0.09, faceSpec, 0.65);
  } else if (membraneKind === "ROOT_BARRIER") {
    playInstrument("hand_drum", 0, 0, faceSpec, 0.75);
  } else if (membraneKind === "OSMOTIC_VEIL") {
    playInstrument("bone_chimes", 1, 0, faceSpec, 0.65);
  } else {
    playInstrument("throat_voice", 2, 0, faceSpec, 0.6);
    playInstrument("throat_voice", 4, 0.08, faceSpec, 0.55);
  }
}

export function playKeyTap() {
  const c = ctx();
  if (!c) return;
  const osc = c.createOscillator();
  const g = c.createGain();
  osc.type = "square";
  osc.frequency.setValueAtTime(560, c.currentTime);
  g.gain.setValueAtTime(0.02, c.currentTime);
  g.gain.exponentialRampToValueAtTime(0.001, c.currentTime + 0.03);
  osc.connect(g).connect(c.destination);
  osc.start(c.currentTime);
  osc.stop(c.currentTime + 0.035);
}
