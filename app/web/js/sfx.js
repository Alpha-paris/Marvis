/* Small synthesised interface sounds (no audio files, works offline). */
let ctx = null;
export const sfx = { enabled: true };

export function unlockSfx() {
  if (ctx) { ctx.resume?.(); return; }
  try { ctx = new (window.AudioContext || window.webkitAudioContext)(); } catch { ctx = null; }
}

function tone(freq, start, length, { type = 'sine', gain = 0.06, to = null } = {}) {
  const osc = ctx.createOscillator();
  const amp = ctx.createGain();
  const t0 = ctx.currentTime + start;
  osc.type = type;
  osc.frequency.setValueAtTime(freq, t0);
  if (to) osc.frequency.exponentialRampToValueAtTime(to, t0 + length);
  amp.gain.setValueAtTime(0.0001, t0);
  amp.gain.exponentialRampToValueAtTime(gain, t0 + 0.015);
  amp.gain.exponentialRampToValueAtTime(0.0001, t0 + length);
  osc.connect(amp).connect(ctx.destination);
  osc.start(t0);
  osc.stop(t0 + length + 0.02);
}

const SOUNDS = {
  listen: () => { tone(660, 0, 0.12); tone(990, 0.09, 0.18); },
  send: () => tone(880, 0, 0.09, { to: 620, gain: 0.045 }),
  done: () => { tone(1320, 0, 0.35, { gain: 0.03 }); tone(1980, 0.02, 0.3, { gain: 0.018 }); },
  action: () => { tone(1046, 0, 0.07, { gain: 0.04 }); tone(1318, 0.06, 0.07, { gain: 0.04 }); tone(1568, 0.12, 0.12, { gain: 0.035 }); },
  off: () => { tone(740, 0, 0.1, { gain: 0.04 }); tone(494, 0.08, 0.16, { gain: 0.04 }); },
  error: () => { tone(330, 0, 0.16, { type: 'triangle', gain: 0.05 }); tone(220, 0.13, 0.22, { type: 'triangle', gain: 0.05 }); },
};

export function play(name) {
  if (!sfx.enabled || !ctx || !SOUNDS[name]) return;
  try { SOUNDS[name](); } catch {}
}
