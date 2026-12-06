/* Microphone capture with an adaptive voice detector.
   Audio is reduced to 16 kHz mono in the browser: 3x smaller uploads, and exactly what Whisper wants. */
const TARGET_RATE = 16000;

const WORKLET = `
class Tap extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(1024); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) for (let i = 0; i < ch.length; i++) {
      this.buf[this.n++] = ch[i];
      if (this.n === this.buf.length) { this.port.postMessage(this.buf.slice(0)); this.n = 0; }
    }
    return true;
  }
}
registerProcessor('tap', Tap);`;

export function downsample(samples, rate) {
  if (rate === TARGET_RATE) return samples;
  const ratio = rate / TARGET_RATE;
  const out = new Float32Array(Math.floor(samples.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio), end = Math.min(samples.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += samples[j];
    out[i] = sum / Math.max(1, end - start);
  }
  return out;
}

export function wavBytes(samples, rate = TARGET_RATE) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const text = (o, s) => { for (let i = 0; i < s.length; i++) view.setUint8(o + i, s.charCodeAt(i)); };
  text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE'); text(12, 'fmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true);
  view.setUint16(34, 16, true); text(36, 'data'); view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Uint8Array(buffer);
}

export function toBase64(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

function concat(frames) {
  const out = new Float32Array(frames.reduce((n, f) => n + f.length, 0));
  let offset = 0;
  for (const f of frames) { out.set(f, offset); offset += f.length; }
  return out;
}

export class Mic {
  constructor({ silenceMs = 520, prerollMs = 320, maxMs = 15000, minMs = 420, partialMs = 900, startMs = 90 } = {}) {
    Object.assign(this, { silenceMs, prerollMs, maxMs, minMs, partialMs, startMs });
    this.holdUntil = 0;
    this.listeners = {};
    this.active = false;
    this.paused = false;
    this.noise = 0.004;
    this.reset();
  }
  on(name, fn) { this.listeners[name] = fn; return this; }
  emit(name, ...args) { this.listeners[name]?.(...args); }
  reset() {
    this.frames = []; this.preroll = []; this.speaking = false; this.loudRun = 0;
    this.silence = 0; this.duration = 0; this.sinceTail = 0; this.lastPartial = 0; this.voiced = 0;
  }
  get threshold() { return Math.min(0.05, Math.max(0.006, this.noise * 3)); }

  async start() {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      throw new Error('The microphone needs this page opened at http://127.0.0.1:8765 on the Mac (or over HTTPS).');
    }
    const audio = { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true };
    this.stream = await navigator.mediaDevices.getUserMedia({ audio });
    // A chosen microphone (AirPods, glasses, a speakerphone): switch to it once its name is visible.
    if (this.preferName) {
      try {
        const want = this.preferName.toLowerCase();
        const dev = (await navigator.mediaDevices.enumerateDevices())
          .find(d => d.kind === 'audioinput' && d.label && (d.label.toLowerCase().includes(want) || want.includes(d.label.toLowerCase())));
        const current = this.stream.getAudioTracks()[0]?.getSettings?.().deviceId;
        if (dev && dev.deviceId !== current) {
          const chosen = await navigator.mediaDevices.getUserMedia({ audio: { ...audio, deviceId: { exact: dev.deviceId } } });
          this.stream.getTracks().forEach(t => t.stop());
          this.stream = chosen;
        }
      } catch { /* keep the default microphone */ }
    }
    const Ctx = window.AudioContext || window.webkitAudioContext;
    this.ctx = new Ctx({ latencyHint: 'interactive' });
    await this.ctx.resume();
    const source = this.ctx.createMediaStreamSource(this.stream);
    const sink = this.ctx.createGain();
    sink.gain.value = 0;
    try {
      const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }));
      await this.ctx.audioWorklet.addModule(url);
      URL.revokeObjectURL(url);
      this.node = new AudioWorkletNode(this.ctx, 'tap');
      this.node.port.onmessage = e => this.frame(e.data);
    } catch {
      this.node = this.ctx.createScriptProcessor(2048, 1, 1);   // older browsers
      this.node.onaudioprocess = e => this.frame(new Float32Array(e.inputBuffer.getChannelData(0)));
    }
    source.connect(this.node);
    this.node.connect(sink);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 512;
    this.analyser.smoothingTimeConstant = 0.5;
    source.connect(this.analyser);
    sink.connect(this.ctx.destination);
    this.source = source; this.sink = sink;
    this.active = true;
    this.reset();
  }

  stop(flush = false) {
    if (flush && this.speaking) this.finish();
    this.active = false;
    this.reset();
    try { this.source?.disconnect(); this.node?.disconnect(); this.sink?.disconnect(); } catch {}
    this.stream?.getTracks().forEach(t => t.stop());
    this.ctx?.close().catch(() => {});
    this.stream = this.ctx = this.node = this.analyser = null;
  }

  /* Let go of the microphone while Marvis talks. On macOS an open microphone turns on "voice processing",
     which makes every other sound much quieter (and Bluetooth glasses drop to call quality) —
     that is why replies were hard to hear. listen() takes it back in a fraction of a second. */
  release() {
    if (!this.active) return;
    this.stop();
    this.released = true;
  }
  async listen() {
    if (!this.released) return false;
    this.released = false;
    await this.start();
    return true;
  }

  pause() { this.paused = true; if (this.speaking) this.reset(); }
  /* holdMs: ignore the room's echo of the reply that just ended before listening again. */
  resume(holdMs = 0) { this.paused = false; this.reset(); this.holdUntil = performance.now() + holdMs; }

  frame(samples) {
    if (!this.active || !this.ctx) return;
    const frameMs = samples.length / this.ctx.sampleRate * 1000;
    let energy = 0;
    for (let i = 0; i < samples.length; i++) energy += samples[i] * samples[i];
    const level = Math.sqrt(energy / samples.length);
    this.emit('level', Math.min(1, level / (this.threshold * 4)), level);
    if (this.paused) {
      // While the AI talks we only watch for a deliberate interruption.
      if (level > this.threshold * 2.6) { this.loudRun += frameMs; if (this.loudRun > 220) { this.loudRun = 0; this.emit('interrupt'); } }
      else this.loudRun = 0;
      return;
    }
    const loud = level >= this.threshold;
    if (performance.now() < this.holdUntil) {           // echo tail: learn the room noise, never start a turn
      this.noise = this.noise * 0.9 + Math.min(level, 0.02) * 0.1;
      return;
    }
    if (!this.speaking) {
      if (!loud) this.noise = this.noise * 0.96 + level * 0.04;
      this.preroll.push(samples);
      let total = this.preroll.length * frameMs;
      while (total > this.prerollMs) { this.preroll.shift(); total -= frameMs; }
      this.loudRun = loud ? this.loudRun + frameMs : 0;
      if (this.loudRun >= this.startMs) {               // a real voice, not a click or a cough
        this.speaking = true;
        this.frames = this.preroll.slice();
        this.preroll = [];
        this.duration = this.frames.length * frameMs;
        this.silence = 0;
        this.emit('start');
      }
      return;
    }
    this.frames.push(samples);
    this.duration += frameMs;
    if (loud) this.voiced += frameMs;
    this.silence = loud ? 0 : this.silence + frameMs;
    if (this.listeners.partial && this.duration - this.lastPartial >= this.partialMs && this.silence < 200) {
      this.lastPartial = this.duration;
      this.emit('partial', downsample(concat(this.frames), this.ctx.sampleRate));
    }
    if (this.silence >= this.silenceMs || this.duration >= this.maxMs) this.finish();
  }

  finish() {
    const frameMs = this.frames.length ? this.duration / this.frames.length : 20;
    // Drop most of the trailing silence: less audio for Whisper to process.
    const keep = Math.max(1, this.frames.length - Math.floor(Math.max(0, this.silence - 160) / frameMs));
    const frames = this.frames.slice(0, keep);
    const spoken = this.voiced + this.startMs;
    const rate = this.ctx.sampleRate;
    this.reset();
    if (spoken < this.minMs) { this.emit('discard'); return; }   // too short to be a question
    this.emit('end', downsample(concat(frames), rate));
  }
}

/* The Mac's own microphone, used when this window cannot open one (for example inside Marvis.app).
   The server records and cuts the question; same events as Mic: level, start, discard, end(samples at 16 kHz). */
export class ServerMic {
  constructor() { this.listeners = {}; this.active = false; this.paused = false; this.speaking = false; this.analyser = null; this.server = true; }
  on(name, fn) { this.listeners[name] = fn; return this; }
  emit(name, ...args) { this.listeners[name]?.(...args); }

  async start() {
    const r = await fetch('/api/listen/check').then(x => x.json()).catch(() => ({ ok: false, error: 'Marvis is not reachable.' }));
    if (!r.ok) throw new Error(r.error || 'The Mac microphone is not available.');
    this.active = true; this.paused = false; this.released = false; this.claimed = false;
    this.loop();
  }

  async loop() {
    while (this.active) {
      if (this.paused) { await new Promise(res => setTimeout(res, 120)); continue; }
      this.ctrl = new AbortController();
      try {
        const resp = await fetch('/api/listen', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ wait_s: 600, page: ServerMic.page, claim: !this.claimed }), signal: this.ctrl.signal });
        this.claimed = true;
        const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let i;
          while ((i = buf.indexOf('\n')) >= 0) {
            const line = buf.slice(0, i); buf = buf.slice(i + 1);
            if (!line.trim()) continue;
            const e = JSON.parse(line);
            if (e.type === 'level') { this.fails = 0; this.emit('level', e.v); }
            else if (e.type === 'start') { this.speaking = true; this.emit('start'); }
            else if (e.type === 'discard') { this.speaking = false; this.emit('discard'); }
            else if (e.type === 'audio') { this.speaking = false; if (!this.paused) this.emit('end', ServerMic.decode(e.wav)); }
            else if (e.type === 'busy') { await new Promise(r => setTimeout(r, 500)); }   // the old stream is still closing: just try again
            else if (e.type === 'error' && e.taken) { this.active = false; this.emit('error', e.error); }
            else if (e.type === 'error') {
              if ((this.fails = (this.fails || 0) + 1) <= 4) { await new Promise(r => setTimeout(r, 800)); }   // macOS audio hiccup: try again quietly
              else { this.active = false; this.emit('error', e.error); }
            }
          }
        }
      } catch { /* stopped or paused: the request was cancelled */ }
    }
  }

  static page = Math.random().toString(36).slice(2, 12);   // this window's id: the newest window gets the microphone

  static decode(b64) {               // WAV (16-bit mono 16 kHz) -> Float32 samples
    const bin = atob(b64); const n = (bin.length - 44) >> 1; const out = new Float32Array(Math.max(0, n));
    for (let i = 0; i < n; i++) { let v = bin.charCodeAt(44 + 2 * i) | (bin.charCodeAt(45 + 2 * i) << 8); if (v >= 0x8000) v -= 0x10000; out[i] = v / 32768; }
    return out;
  }

  cancel() { this.ctrl?.abort(); fetch('/api/listen/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {}); }
  stop() { this.active = false; this.speaking = false; this.cancel(); }
  release() { if (!this.active) return; this.stop(); this.released = true; }
  async listen() { if (!this.released) return false; this.released = false; await this.start(); return true; }
  pause() { this.paused = true; this.speaking = false; this.cancel(); }
  resume(holdMs = 0) { setTimeout(() => { this.paused = false; }, holdMs); }
}
