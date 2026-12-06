/* Lens visualiser: light ribbons and a ring of bars that follow the REAL sound.
   Listening: your microphone. Speaking: the reply voice itself (through an analyser on the audio output).
   Each ribbon follows one part of the sound: low (body of the voice), middle (vowels), high (s, t, ch).
   The ribbons take their shape from the actual waveform, so loud syllables, pauses and breaths are visible. */
const COLORS = {
  idle: ['168,226,236', '190,182,255', '150,196,255'],
  listening: ['160,228,240', '150,196,255', '196,186,255'],
  thinking: ['196,186,255', '170,160,240', '160,228,240'],
  speaking: ['244,220,184', '236,196,214', '168,226,236'],
  error: ['240,170,180', '230,160,170', '220,170,190'],
};
const SPEED = { idle: 0.35, listening: 0.9, thinking: 0.55, speaking: 1.0, error: 0.4 };
const BANDS = [[70, 320], [320, 2200], [2200, 7000]];   // Hz: low, mid, high
const POINTS = 96;

export class LensVisualizer {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.mode = 'idle';
    this.level = 0; this.target = 0;      // mic loudness from audio.js (fallback)
    this.speech = 0;                      // word pulses (browser voice fallback)
    this.live = 0;                        // smoothed loudness of the real signal
    this.parts = [0, 0, 0];               // smoothed low / mid / high energy
    this.bands = new Float32Array(48);
    this.shape = new Float32Array(POINTS + 1);   // smoothed waveform, -1..1
    this.calm = 0;
    this.mic = null; this.voice = null;
    this.t = 0;
    this.reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    this.resize();
    new ResizeObserver(() => this.resize()).observe(canvas);
    const loop = ts => { this.frame(ts); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }

  resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const { width, height } = this.canvas.getBoundingClientRect();
    this.w = Math.max(1, width); this.h = Math.max(1, height);
    this.canvas.width = Math.round(this.w * dpr);
    this.canvas.height = Math.round(this.h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  setMode(mode) { this.mode = COLORS[mode] ? mode : 'idle'; }
  setLevel(level) { this.target = Math.max(0, Math.min(1, level)); }
  _prep(a) { return a ? { a, time: new Float32Array(a.fftSize), freq: new Uint8Array(a.frequencyBinCount) } : null; }
  setAnalyser(analyser) { this.mic = this._prep(analyser); }          // microphone
  setVoiceAnalyser(analyser) { this.voice = this._prep(analyser); }   // the assistant's own voice
  pulse(strength = 1) { this.speech = Math.min(1.2, this.speech + 0.55 * strength); }

  source() {
    if (this.mode === 'listening') return this.mic;
    if (this.mode === 'speaking' || this.mode === 'thinking') return this.voice;   // fillers ("hmm") play while thinking
    return null;
  }

  /* Read the real signal: loudness, three band energies, frequency ring and waveform shape. */
  analyse(dt) {
    const src = this.source();
    let rms = 0, parts = [0, 0, 0], peak = 0;
    if (src) {
      const { a, time, freq } = src;
      a.getFloatTimeDomainData(time);
      a.getByteFrequencyData(freq);
      for (let i = 0; i < time.length; i++) { rms += time[i] * time[i]; peak = Math.max(peak, Math.abs(time[i])); }
      rms = Math.sqrt(rms / time.length);
      const hzPerBin = a.context.sampleRate / a.fftSize;
      parts = BANDS.map(([lo, hi]) => {
        const from = Math.max(1, Math.floor(lo / hzPerBin)), to = Math.min(freq.length - 1, Math.ceil(hi / hzPerBin));
        let sum = 0;
        for (let i = from; i <= to; i++) sum += freq[i];
        return to >= from ? sum / ((to - from + 1) * 255) : 0;
      });
      // frequency ring: mirrored, log-spaced so the voice range fills it
      const n = this.bands.length, half = n / 2, maxBin = Math.min(freq.length - 1, Math.floor(8000 / hzPerBin));
      for (let i = 0; i < n; i++) {
        const m = i < half ? i : n - 1 - i;
        const bin = Math.max(1, Math.floor(Math.pow(maxBin, (m + 1) / half)));
        const v = Math.pow(freq[bin] / 255, 1.4);
        this.bands[i] += (v - this.bands[i]) * (v > this.bands[i] ? 0.5 : 0.12);
      }
      // waveform: find a rising zero crossing so the shape stands still instead of jittering
      let start = 0;
      for (let i = 1; i < time.length / 2; i++) if (time[i - 1] < 0 && time[i] >= 0) { start = i; break; }
      const span = Math.min(time.length - start, Math.floor(time.length / 2));
      const norm = peak > 0.004 ? 1 / peak : 0;
      for (let p = 0; p <= POINTS; p++) {
        const v = time[start + Math.floor((p / POINTS) * (span - 1))] * norm;
        this.shape[p] += (v - this.shape[p]) * 0.3;
      }
      // soften sharp edges so the ribbons flow like liquid light, not spikes
      for (let pass = 0; pass < 3; pass++) {
        let prev = this.shape[0];
        for (let p = 1; p < POINTS; p++) {
          const cur = this.shape[p];
          this.shape[p] = (prev + 2 * cur + this.shape[p + 1]) / 4;
          prev = cur;
        }
      }
    } else {
      for (let p = 0; p <= POINTS; p++) this.shape[p] *= 0.9;
      const fallback = this.mode === 'listening' ? this.level : 0;
      rms = fallback * 0.25;
      parts = [fallback, fallback * 0.7, fallback * 0.4];
      const n = this.bands.length, e = this.calm;
      for (let i = 0; i < n; i++) {
        const wave = 0.5 + 0.5 * Math.sin(this.t * 3 + i * 0.5) * Math.sin(this.t * 1.3 + i * 0.2);
        this.bands[i] += (e * (0.3 + 0.6 * wave) * 0.7 - this.bands[i]) * 0.08;
      }
    }
    const loud = Math.min(1, rms * 5.5);
    this.live += (loud - this.live) * (loud > this.live ? 0.45 : 0.1);   // fast attack, soft release
    parts.forEach((v, k) => {
      // byte spectrum is in decibels: quiet rooms sit around 0.2, a clear voice around 0.5–0.7
      const g = Math.max(0, Math.min(1, (v - (k === 2 ? 0.12 : 0.2)) * (k === 2 ? 2.4 : 1.9)));
      this.parts[k] += (g - this.parts[k]) * (g > this.parts[k] ? 0.5 : 0.12);
    });
    return Boolean(src && peak > 0.004);
  }

  energy(real) {
    if (real) return this.live;
    if (this.mode === 'listening') return this.level;
    if (this.mode === 'speaking') return 0.15 + this.speech * 0.4;            // browser voice: no signal to read
    if (this.mode === 'thinking') return 0.12 + 0.06 * Math.sin(this.t * 2.2);
    if (this.mode === 'error') return 0.1;
    return 0.05 + 0.025 * Math.sin(this.t * 1.1);
  }

  frame(ts) {
    const dt = Math.min(0.05, ((ts - (this.last || ts)) / 1000) || 0.016);
    this.last = ts;
    this.t += dt * (this.reduced ? 0.2 : SPEED[this.mode] || 0.5);
    this.level += (this.target - this.level) * (this.target > this.level ? 0.18 : 0.06);
    this.speech *= Math.pow(0.25, dt);
    const real = this.analyse(dt);
    this.calm += (this.energy(real) - this.calm) * Math.min(1, dt * (real ? 14 : 4));
    const e = this.calm;
    if (this.mode !== 'listening') this.onEnergy?.(e);
    const { ctx, w, h } = this;
    ctx.clearRect(0, 0, w, h);
    if (this.shouldDraw && !this.shouldDraw()) return;   // the 3D presence is showing instead; sound analysis still runs
    const cx = w / 2, cy = h / 2, R = Math.min(w, h) / 2;
    const cols = COLORS[this.mode];

    // ring of frequency bars just inside the rim
    ctx.save();
    ctx.translate(cx, cy);
    const n = this.bands.length;
    ctx.lineCap = 'round';
    ctx.lineWidth = Math.max(1.2, R * 0.01);
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 - Math.PI / 2;
      const len = 1.5 + this.bands[i] * R * 0.2;
      const r0 = R * 0.87 - len;
      ctx.strokeStyle = `rgba(${cols[i % cols.length]},${0.12 + this.bands[i] * 0.6})`;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * r0, Math.sin(a) * r0);
      ctx.lineTo(Math.cos(a) * (r0 + len), Math.sin(a) * (r0 + len));
      ctx.stroke();
    }
    ctx.restore();

    // light ribbons: one per band, shaped by the real waveform
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, R * 0.76, 0, Math.PI * 2);
    ctx.clip();
    ctx.globalCompositeOperation = 'lighter';
    ctx.shadowBlur = R * 0.06;
    const width = R * 1.52, left = cx - width / 2;
    const mixWave = real ? 0.6 : 0;          // how much of the real waveform shapes the ribbon
    cols.forEach((rgb, k) => {
      const drive = real ? this.parts[k] : e * (1 - k * 0.2);
      const amp = R * (0.025 + drive * 0.3);
      const freq = 1.1 + k * 0.5;
      const speed = (1.5 + k * 0.4) * (k % 2 ? -1 : 1);
      const offset = Math.floor((k * POINTS) / 7);   // each ribbon reads the wave a little shifted
      ctx.shadowColor = `rgba(${rgb},0.6)`;
      const grad = ctx.createLinearGradient(left, 0, left + width, 0);
      grad.addColorStop(0, `rgba(${rgb},0)`);
      grad.addColorStop(0.5, `rgba(${rgb},${0.22 + drive * 0.3})`);
      grad.addColorStop(1, `rgba(${rgb},0)`);
      ctx.fillStyle = grad;
      ctx.beginPath();
      for (let side = 0; side < 2; side++) {
        for (let s = 0; s <= POINTS; s++) {
          const p = side ? POINTS - s : s;
          const x = left + (p / POINTS) * width;
          const u = (p / POINTS) * 2 - 1;
          const att = Math.pow(1 - u * u, 1.6);
          const sine = Math.sin(u * Math.PI * freq + this.t * speed + k);
          const wave = this.shape[(p + offset) % (POINTS + 1)];
          const y = (sine * (1 - mixWave) + wave * mixWave) * amp * att;
          const yy = cy + (side ? -y * 0.3 : y);
          s === 0 && side === 0 ? ctx.moveTo(x, yy) : ctx.lineTo(x, yy);
        }
      }
      ctx.closePath();
      ctx.fill();
    });
    // bright core line: the waveform itself
    ctx.shadowBlur = R * 0.02;
    ctx.shadowColor = 'rgba(255,255,255,0.5)';
    ctx.strokeStyle = `rgba(255,255,255,${0.14 + e * 0.3})`;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    for (let s = 0; s <= POINTS; s++) {
      const u = (s / POINTS) * 2 - 1, x = left + (s / POINTS) * width;
      const att = Math.pow(1 - u * u, 1.6);
      const base = Math.sin(u * Math.PI * 1.6 + this.t * 1.8) * (real ? 0.2 : 1);
      const y = (base + (real ? this.shape[s] : 0)) * R * (0.012 + e * 0.16) * att;
      s ? ctx.lineTo(x, cy + y) : ctx.moveTo(x, cy + y);
    }
    ctx.stroke();
    ctx.restore();
  }
}
