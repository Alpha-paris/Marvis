/* The assistant's presence as precise geometry: a geodesic sphere of light with a counter-rotating
   icosahedron "mind" inside, orbital rings and signals that travel along the edges like neurons firing.
   Sharp lines at full screen resolution (no blur). Everything moves with the REAL sound from LensVisualizer:
   the shell ripples with the voice waveform, the low band breathes it, the high band makes nodes sparkle. */

const PALETTE = {                    // [edges, nodes / signals, core]
  idle: ['143,233,255', '200,190,255', '168,226,236'],
  listening: ['120,236,255', '170,250,255', '143,233,255'],
  thinking: ['185,166,255', '235,210,255', '200,180,255'],
  speaking: ['255,206,150', '255,236,205', '255,190,160'],
  error: ['255,143,160', '255,200,210', '255,150,170'],
};
const rgb = s => s.split(',').map(Number);

/* ---------------------------------------------------------------- geometry */
function icosahedron() {
  const t = (1 + Math.sqrt(5)) / 2;
  const v = [[-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0], [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t],
             [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1]].map(norm);
  const f = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6],
             [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]];
  return { v, f };
}
function norm(p) { const l = Math.hypot(...p); return [p[0] / l, p[1] / l, p[2] / l]; }
function subdivide({ v, f }) {
  const verts = v.slice(), cache = new Map(), faces = [];
  const mid = (a, b) => {
    const key = a < b ? `${a}_${b}` : `${b}_${a}`;
    if (!cache.has(key)) { verts.push(norm([(verts[a][0] + verts[b][0]) / 2, (verts[a][1] + verts[b][1]) / 2, (verts[a][2] + verts[b][2]) / 2])); cache.set(key, verts.length - 1); }
    return cache.get(key);
  };
  for (const [a, b, c] of f) { const ab = mid(a, b), bc = mid(b, c), ca = mid(c, a); faces.push([a, ab, ca], [b, bc, ab], [c, ca, bc], [ab, bc, ca]); }
  return { v: verts, f: faces };
}
function edgesOf(f) {
  const seen = new Set(), out = [];
  for (const [a, b, c] of f) for (const [x, y] of [[a, b], [b, c], [c, a]]) {
    const k = x < y ? `${x}_${y}` : `${y}_${x}`;
    if (!seen.has(k)) { seen.add(k); out.push([x, y]); }
  }
  return out;
}

export class Lattice {
  constructor(canvas, viz) {
    this.canvas = canvas; this.viz = viz;
    this.ctx = canvas.getContext('2d');
    this.ok = Boolean(this.ctx);
    if (!this.ok) return;
    const shell = subdivide(subdivide(icosahedron()));          // 162 points, 480 edges
    this.shell = { v: shell.v, e: edgesOf(shell.f), az: shell.v.map(p => Math.atan2(p[2], p[0]) / (Math.PI * 2) + 0.5) };
    this.adj = shell.v.map(() => []);
    for (const [x, y] of this.shell.e) { this.adj[x].push(y); this.adj[y].push(x); }
    const core = icosahedron();
    this.core = { v: core.v, e: edgesOf(core.f) };
    this.signals = [];
    this.cols = PALETTE.idle.map(rgb);
    this.yaw = 0; this.pitch = 0.35; this.innerYaw = 0;
    this.gaze = [0, 0]; this.gazeTarget = [0, 0]; this.nextGlance = 0;
    this.radius = 0.9; this.t = 0;
    this.sparkle = new Float32Array(shell.v.length);
    this.proj = new Float32Array(shell.v.length * 3);
    this.projCore = new Float32Array(12 * 3);
    window.addEventListener('pointermove', e => this.look(e), { passive: true });
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
    const loop = ts => { this.frame(ts); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }

  resize() {
    this.dpr = Math.min(2, window.devicePixelRatio || 1);   // crisp on Retina
    const { width, height } = this.canvas.getBoundingClientRect();
    this.w = Math.max(1, width); this.h = Math.max(1, height);
    this.canvas.width = Math.round(this.w * this.dpr); this.canvas.height = Math.round(this.h * this.dpr);
    this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
  }

  look(event) {
    const r = this.canvas.getBoundingClientRect();
    this.gazeTarget = [Math.max(-1, Math.min(1, (event.clientX - (r.left + r.width / 2)) / r.width)),
                       Math.max(-1, Math.min(1, (event.clientY - (r.top + r.height / 2)) / r.height))];
    this.nextGlance = this.t + 3 + Math.random() * 2;
  }

  /* rotate (yaw, pitch) then perspective-project into out[i*3..] = x, y, depth(0 back .. 1 front) */
  project(v, scaleOf, yaw, pitch, out, cx, cy, R) {
    const cyw = Math.cos(yaw), syw = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    for (let i = 0; i < v.length; i++) {
      const s = scaleOf(i);
      let [x, y, z] = v[i];
      x *= s; y *= s; z *= s;
      const x1 = x * cyw + z * syw, z1 = -x * syw + z * cyw;
      const y2 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
      const f = 3.4 / (3.4 - z2);
      out[i * 3] = cx + x1 * f * R; out[i * 3 + 1] = cy + y2 * f * R; out[i * 3 + 2] = (z2 + 1.3) / 2.6;
    }
  }

  frame(ts) {
    const dt = Math.min(0.05, ((ts - (this.last || ts)) / 1000) || 0.016);
    this.last = ts;
    if (!this.canvas.offsetParent || document.hidden) return;
    const v = this.viz, mode = v.mode, e = v.calm, [low, mid, high] = v.parts;
    const quiet = mode === 'idle' || mode === 'error';
    this.t += dt * (v.reduced ? 0.25 : 1);
    const target = (PALETTE[mode] || PALETTE.idle).map(rgb);
    this.cols.forEach((c, i) => c.forEach((x, k) => { c[k] = x + (target[i][k] - x) * Math.min(1, dt * 3); }));

    // motion: slow drift, faster thinking, glances toward the pointer
    const spin = mode === 'thinking' ? 0.55 : mode === 'speaking' ? 0.16 : 0.07;
    if (this.t > this.nextGlance) {
      this.gazeTarget = quiet || mode === 'thinking' ? [(Math.random() - 0.5) * 0.6, (Math.random() - 0.5) * 0.4] : [0, 0];
      this.nextGlance = this.t + 2.5 + Math.random() * 3.5;
    }
    this.gaze = this.gaze.map((g, i) => g + (this.gazeTarget[i] - g) * Math.min(1, dt * 3));
    this.yaw += spin * dt;
    this.innerYaw -= (spin * 2.2 + e * 0.6) * dt;
    const pitch = 0.32 + this.gaze[1] * 0.5 + Math.sin(this.t * 0.4) * 0.05;
    const yaw = this.yaw + this.gaze[0] * 0.7;
    const radius = mode === 'listening' ? 0.95 + e * 0.07 : mode === 'speaking' ? 0.92 + e * 0.06
      : mode === 'thinking' ? 0.9 : 0.88 + 0.02 * Math.sin(this.t * 1.05);
    this.radius += (radius - this.radius) * Math.min(1, dt * 6);

    const { ctx, w, h } = this;
    ctx.clearRect(0, 0, w, h);
    const cx = w / 2, cy = h / 2, R = Math.min(w, h) * 0.3;
    const [cEdge, cNode, cCore] = this.cols.map(c => c.join(','));

    // per-vertex displacement from the real sound (waveform wrapped around the sphere)
    const shape = v.shape, S = shape.length - 1, amp = quiet ? 0 : 1;
    const shell = this.shell;
    for (let i = 0; i < this.sparkle.length; i++) {
      this.sparkle[i] *= Math.pow(0.05, dt);
      if (!quiet && Math.random() < high * 0.03) this.sparkle[i] = 1;
    }
    const disp = i => {
      const p = shell.v[i];
      const wv = shape[Math.floor(shell.az[i] * S)] || 0;
      const ripple = Math.sin(p[1] * 6 + this.t * 2.4) * 0.5 + 0.5;
      return this.radius * (1 + amp * (wv * mid * 0.14 * (1 - p[1] * p[1]) + low * 0.07 * ripple));
    };
    this.project(shell.v, disp, yaw, pitch, this.proj, cx, cy, R);
    this.project(this.core.v, () => 0.42 + e * 0.08, this.innerYaw, pitch * 1.4 + 0.3, this.projCore, cx, cy, R);
    const P = this.proj, C = this.projCore;

    // 1) orbital rings (three tilted great circles, each with a travelling node)
    ctx.lineWidth = 0.8;
    for (let k = 0; k < 3; k++) {
      const tilt = 0.5 + k * 1.05, rr = this.radius * (1.28 + k * 0.1), speed = (0.35 + k * 0.17) * (k % 2 ? -1 : 1) * (mode === 'thinking' ? 2.2 : 1);
      const ring = a => {
        let x = Math.cos(a) * rr, y = 0, z = Math.sin(a) * rr;
        const ct = Math.cos(tilt), st = Math.sin(tilt);
        [y, z] = [y * ct - z * st, y * st + z * ct];
        const cyw = Math.cos(yaw * 0.6 + k), syw = Math.sin(yaw * 0.6 + k);
        [x, z] = [x * cyw + z * syw, -x * syw + z * cyw];
        const f = 3.4 / (3.4 - z);
        return [cx + x * f * R, cy + y * f * R, (z + 1.6) / 3.2];
      };
      ctx.beginPath();
      for (let s = 0; s <= 120; s++) { const [x, y] = ring((s / 120) * Math.PI * 2); s ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
      ctx.strokeStyle = `rgba(${cEdge},${0.07 + e * 0.08})`;
      ctx.stroke();
      const [nx, ny, nz] = ring(this.t * speed + k * 2);
      ctx.fillStyle = `rgba(${cNode},${0.35 + nz * 0.55})`;
      ctx.beginPath(); ctx.arc(nx, ny, 1.2 + nz * 1.6, 0, Math.PI * 2); ctx.fill();
    }

    // 2) geodesic shell: crisp edges, brighter in front
    ctx.globalCompositeOperation = 'lighter';
    ctx.lineWidth = 0.9;
    const base = 0.06 + e * 0.12;
    for (const [a, b] of shell.e) {
      const d = (P[a * 3 + 2] + P[b * 3 + 2]) / 2;
      const alpha = base + Math.pow(d, 2.2) * (0.32 + e * 0.35);
      ctx.strokeStyle = `rgba(${cEdge},${alpha.toFixed(3)})`;
      ctx.beginPath(); ctx.moveTo(P[a * 3], P[a * 3 + 1]); ctx.lineTo(P[b * 3], P[b * 3 + 1]); ctx.stroke();
    }
    // nodes
    for (let i = 0; i < shell.v.length; i++) {
      const d = P[i * 3 + 2];
      if (d < 0.35) continue;
      const sp = this.sparkle[i];
      ctx.fillStyle = `rgba(${cNode},${(0.25 + d * 0.5 + sp * 0.5).toFixed(3)})`;
      ctx.beginPath(); ctx.arc(P[i * 3], P[i * 3 + 1], 0.7 + d * 1.1 + sp * 1.8, 0, Math.PI * 2); ctx.fill();
    }

    // 3) signals travelling along edges, like thoughts moving through a network
    const rate = mode === 'thinking' ? 26 : mode === 'speaking' ? 4 + e * 30 : mode === 'listening' ? 3 + e * 18 : 0.8;
    if (Math.random() < rate * dt) {
      const [a, b] = shell.e[Math.floor(Math.random() * shell.e.length)];
      this.signals.push({ a, b, t: 0, speed: 1.2 + Math.random() * 1.6, hops: 2 + Math.floor(Math.random() * 4) });
    }
    ctx.lineWidth = 1.6;
    for (let i = this.signals.length - 1; i >= 0; i--) {
      const s = this.signals[i];
      s.t += s.speed * dt;
      if (s.t >= 1) {
        if (--s.hops <= 0) { this.signals.splice(i, 1); continue; }
        const next = this.adj[s.b].filter(n => n !== s.a);      // continue to a neighbouring node
        const to = next[Math.floor(Math.random() * next.length)] ?? s.a;
        s.a = s.b; s.b = to; s.t = 0;
      }
      const ax = P[s.a * 3], ay = P[s.a * 3 + 1], bx = P[s.b * 3], by = P[s.b * 3 + 1];
      const d = (P[s.a * 3 + 2] + P[s.b * 3 + 2]) / 2;
      const hx = ax + (bx - ax) * s.t, hy = ay + (by - ay) * s.t;
      const tt = Math.max(0, s.t - 0.45), tx = ax + (bx - ax) * tt, ty = ay + (by - ay) * tt;
      const g = ctx.createLinearGradient(tx, ty, hx, hy);
      g.addColorStop(0, `rgba(${cNode},0)`); g.addColorStop(1, `rgba(${cNode},${0.3 + d * 0.65})`);
      ctx.strokeStyle = g;
      ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(hx, hy); ctx.stroke();
      ctx.fillStyle = `rgba(255,255,255,${0.35 + d * 0.6})`;
      ctx.beginPath(); ctx.arc(hx, hy, 1.1 + d * 1.2, 0, Math.PI * 2); ctx.fill();
    }
    if (this.signals.length > 60) this.signals.splice(0, this.signals.length - 60);

    // 4) the inner icosahedron and its links to the core
    ctx.lineWidth = 1.1;
    for (const [a, b] of this.core.e) {
      const d = (C[a * 3 + 2] + C[b * 3 + 2]) / 2;
      ctx.strokeStyle = `rgba(${cCore},${(0.18 + d * 0.5 + e * 0.25).toFixed(3)})`;
      ctx.beginPath(); ctx.moveTo(C[a * 3], C[a * 3 + 1]); ctx.lineTo(C[b * 3], C[b * 3 + 1]); ctx.stroke();
    }
    ctx.lineWidth = 0.6;
    for (let i = 0; i < 12; i++) {
      ctx.strokeStyle = `rgba(${cCore},${(0.05 + e * 0.15).toFixed(3)})`;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(C[i * 3], C[i * 3 + 1]); ctx.stroke();
      ctx.fillStyle = `rgba(${cNode},${(0.4 + C[i * 3 + 2] * 0.5).toFixed(3)})`;
      ctx.beginPath(); ctx.arc(C[i * 3], C[i * 3 + 1], 1.4 + C[i * 3 + 2] * 1.4, 0, Math.PI * 2); ctx.fill();
    }

    // 5) the core: a small bright point whose light follows the voice
    const coreR = R * (0.1 + e * 0.12);
    const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR * 2.6);
    g.addColorStop(0, `rgba(255,255,255,${0.75 + e * 0.25})`);
    g.addColorStop(0.18, `rgba(${cCore},${0.55 + e * 0.35})`);
    g.addColorStop(1, `rgba(${cCore},0)`);
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(cx, cy, coreR * 2.6, 0, Math.PI * 2); ctx.fill();
    ctx.globalCompositeOperation = 'source-over';
  }
}
