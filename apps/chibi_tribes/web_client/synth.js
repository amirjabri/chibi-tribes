/**
 * Lightweight 16-bit Web Audio prosody synthesizer.
 * Encodes membrane mood as pitch contours (rising fifth for < >, low thud for [ ], warm triad for (* *)).
 */
let audioCtx = null;

function ctx() {
  if (!audioCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC) audioCtx = new AC();
  }
  if (audioCtx && audioCtx.state === "suspended") audioCtx.resume();
  return audioCtx;
}

function beep(freq, startOffset, dur, type = "triangle", gainVal = 0.08) {
  const c = ctx();
  if (!c) return;
  const osc = c.createOscillator();
  const gain = c.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, c.currentTime + startOffset);
  gain.gain.setValueAtTime(gainVal, c.currentTime + startOffset);
  gain.gain.exponentialRampToValueAtTime(0.001, c.currentTime + startOffset + dur);
  osc.connect(gain).connect(c.destination);
  osc.start(c.currentTime + startOffset);
  osc.stop(c.currentTime + startOffset + dur);
}

export function playMembraneProsody(membraneKind, baseFreq = 440) {
  if (membraneKind === "DASHED_SHELL") {
    beep(baseFreq, 0, 0.09, "triangle", 0.08);
    beep(baseFreq * 1.5, 0.08, 0.13, "triangle", 0.08);
  } else if (membraneKind === "ROOT_BARRIER") {
    beep(baseFreq * 0.5, 0, 0.14, "square", 0.05);
  } else if (membraneKind === "OSMOTIC_VEIL") {
    beep(baseFreq * 1.25, 0, 0.16, "sine", 0.07);
  } else if (membraneKind === "SANCTUARY_SHELL") {
    beep(baseFreq, 0, 0.14, "triangle", 0.06);
    beep(baseFreq * 1.25, 0.06, 0.14, "triangle", 0.06);
    beep(baseFreq * 1.5, 0.12, 0.18, "triangle", 0.06);
  } else {
    beep(baseFreq, 0, 0.08, "triangle", 0.07);
    beep(baseFreq * 1.12, 0.07, 0.08, "triangle", 0.06);
  }
}

export function playKeyTap() {
  beep(580, 0, 0.035, "square", 0.025);
}
