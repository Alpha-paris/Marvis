/* The living presence of the assistant: a soft 3D body of light (WebGL, no libraries, works offline).
   It breathes when idle, leans in and follows your voice when listening, swirls while thinking and moves
   with the real sound of its own voice when speaking. It also glances toward the pointer, like eyes would.
   All sound values come from LensVisualizer (the same analysers that drive the waves). */

const VERT = `attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }`;

const FRAG = `
precision highp float;
uniform vec2 uRes;
uniform float uTime, uEnergy, uLow, uMid, uHigh, uSpin, uScale, uFlow;
uniform vec3 uA, uB, uC;
uniform vec2 uGaze;
uniform float uWave[24];

float hash(vec3 p){ p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
float noise(vec3 x){
  vec3 i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1,0,0)), f.x), mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x), mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z);
}
float fbm(vec3 p){ float s = 0.0, a = 0.5; for (int i = 0; i < 3; i++) { s += a * noise(p); p = p * 2.03 + 1.7; a *= 0.5; } return s; }

float waveAt(float u){                 // the real waveform, wrapped around the body
  float x = u * 24.0; float fi = floor(x); float f = fract(x);
  int i0 = int(mod(fi, 24.0)); int i1 = int(mod(fi + 1.0, 24.0));
  float a = 0.0, b = 0.0;
  for (int j = 0; j < 24; j++) { if (j == i0) a = uWave[j]; if (j == i1) b = uWave[j]; }
  return mix(a, b, smoothstep(0.0, 1.0, f));
}

vec3 vivid(vec3 c, float k){ float g = dot(c, vec3(0.333)); return clamp(mix(vec3(g), c, k), 0.0, 1.0); }

mat2 rot(float a){ float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }

float body(vec3 p){
  p.xz *= rot(uTime * uSpin);
  p.xy *= rot(sin(uTime * 0.3) * 0.15);
  float r = length(p);
  vec3 q = p * 1.5 + vec3(0.0, uTime * 0.22 * uFlow, uTime * 0.13 * uFlow);
  float n = fbm(q) - 0.5;
  float u = atan(p.z, p.x) / 6.2831853 + 0.5;
  float lat = p.y / max(r, 1e-3);
  float w = waveAt(u) * (1.0 - lat * lat);
  float disp = n * (0.11 + uEnergy * 0.2 + uLow * 0.1)
             + w * (uMid * 0.09 + uEnergy * 0.03)
             + (noise(p * 6.5 + uTime * 2.6) - 0.5) * uHigh * 0.035;
  vec3 g = normalize(vec3(uGaze, 1.4));
  disp += pow(max(dot(p / max(r, 1e-3), g), 0.0), 5.0) * 0.07;   // leans toward where it "looks"
  return r - uScale - disp;
}

vec3 normalAt(vec3 p){
  const vec2 k = vec2(1.0, -1.0); const float e = 0.004;
  return normalize(k.xyy * body(p + k.xyy * e) + k.yyx * body(p + k.yyx * e) +
                   k.yxy * body(p + k.yxy * e) + k.xxx * body(p + k.xxx * e));
}

void main(){
  vec2 uv = (gl_FragCoord.xy - 0.5 * uRes) / min(uRes.x, uRes.y);
  vec3 ro = vec3(0.0, 0.0, 5.6);
  vec3 rd = normalize(vec3(uv * 1.08, -1.55));
  float t = 3.6, glow = 0.0, d = 1.0;
  bool hit = false;
  for (int i = 0; i < 44; i++) {
    vec3 p = ro + rd * t;
    d = body(p);
    glow += exp(-max(d, 0.0) * 4.0) * 0.016;
    if (d < 0.002) { hit = true; break; }
    t += d * 0.62;
    if (t > 7.6) break;
  }
  float hue = 0.5 + 0.5 * sin(uTime * 0.35);
  vec3 halo = vivid(mix(mix(uA, uB, hue), uC, 0.25), 2.0);
  vec3 col = halo * glow * (0.55 + uEnergy * 1.2);
  float alpha = clamp(glow * (0.7 + uEnergy), 0.0, 1.0);
  if (hit) {
    vec3 p = ro + rd * t;
    vec3 n = normalAt(p);
    float fres = pow(1.0 - max(dot(n, -rd), 0.0), 2.2);
    vec3 A = vivid(uA, 2.2), B = vivid(uB, 2.2), C = vivid(uC, 2.2);
    vec3 base = mix(A, B, 0.5 + 0.5 * n.y);
    base = mix(base, C, 0.5 + 0.5 * sin(n.x * 3.0 + n.z * 2.0 + uTime * 0.6));
    vec3 l = normalize(vec3(-0.5, 0.65, 0.8));
    float spec = pow(max(dot(reflect(rd, n), l), 0.0), 28.0);
    float inner = 0.06 + uEnergy * 0.4;                                  // light inside grows with the voice
    // glowing currents under the surface, like something alive inside the glass
    vec3 q = p * 2.2 + vec3(uTime * 0.25 * uFlow, -uTime * 0.18 * uFlow, 0.0);
    float veins = pow(fbm(q), 3.0) * 2.4;
    vec3 glowIn = mix(A, B, clamp(veins * 0.6, 0.0, 1.0));
    vec3 surf = base * 0.02 + glowIn * (inner + veins * (0.3 + uEnergy * 0.9)) * (1.0 - fres * 0.7)
              + mix(B, C, 0.5 + 0.5 * n.y) * fres * 0.85 + vec3(spec) * 0.35;
    surf += vec3(1.0) * pow(fres, 8.0) * 0.12;
    col = surf + col * 0.6;
    alpha = 1.0;
  }
  col = 1.0 - exp(-col * 1.1);                                          // soft tone mapping, no harsh white
  gl_FragColor = vec4(col * alpha, alpha);
}`;

const PALETTE = {
  idle: [[0.66, 0.89, 0.93], [0.75, 0.71, 1.0], [0.59, 0.77, 1.0]],
  listening: [[0.63, 0.9, 0.95], [0.55, 0.75, 1.0], [0.77, 0.73, 1.0]],
  thinking: [[0.77, 0.73, 1.0], [0.62, 0.55, 0.96], [0.63, 0.9, 0.95]],
  speaking: [[0.96, 0.86, 0.72], [0.93, 0.77, 0.84], [0.66, 0.89, 0.93]],
  error: [[0.94, 0.62, 0.68], [0.85, 0.6, 0.66], [0.8, 0.65, 0.74]],
};

export class Entity {
  constructor(canvas, viz) {
    this.canvas = canvas;
    this.viz = viz;
    this.ok = false;
    const gl = canvas.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: 'low-power' });
    if (!gl) return;
    this.gl = gl;
    const prog = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, FRAG]]) {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src); gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) { console.warn('[entity]', gl.getShaderInfoLog(sh)); return; }
      gl.attachShader(prog, sh);
    }
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { console.warn('[entity]', gl.getProgramInfoLog(prog)); return; }
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, 'p');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    this.u = {};
    for (const name of ['uRes', 'uTime', 'uEnergy', 'uLow', 'uMid', 'uHigh', 'uSpin', 'uScale', 'uFlow', 'uA', 'uB', 'uC', 'uGaze', 'uWave'])
      this.u[name] = gl.getUniformLocation(prog, name);
    this.cols = PALETTE.idle.map(c => c.slice());
    this.gaze = [0, 0]; this.gazeTarget = [0, 0]; this.nextGlance = 0;
    this.spin = 0.08; this.scale = 0.95; this.flow = 1; this.t = 0;
    this.wave = new Float32Array(24);
    this.quality = Math.min(1, window.devicePixelRatio || 1);   // the body is soft: full retina is not needed
    this.slow = 0;
    this.ok = true;
    window.addEventListener('pointermove', e => this.look(e), { passive: true });
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
    const loop = ts => { this.frame(ts); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }

  resize() {
    const { width, height } = this.canvas.getBoundingClientRect();
    this.canvas.width = Math.max(1, Math.round(width * this.quality));
    this.canvas.height = Math.max(1, Math.round(height * this.quality));
    this.gl.viewport(0, 0, this.canvas.width, this.canvas.height);
  }

  /* It glances at the pointer, a little, like eyes following you. */
  look(event) {
    const r = this.canvas.getBoundingClientRect();
    const x = (event.clientX - (r.left + r.width / 2)) / (r.width * 0.9);
    const y = -(event.clientY - (r.top + r.height / 2)) / (r.height * 0.9);
    this.gazeTarget = [Math.max(-1, Math.min(1, x)) * 0.9, Math.max(-1, Math.min(1, y)) * 0.9];
    this.nextGlance = this.t + 3 + Math.random() * 2;
  }

  frame(ts) {
    const dt = Math.min(0.05, ((ts - (this.last || ts)) / 1000) || 0.016);
    this.last = ts;
    if (!this.canvas.offsetParent || document.hidden) return;   // hidden (camera view or another page)
    const v = this.viz, mode = v.mode, e = v.calm;
    this.t += dt * (v.reduced ? 0.25 : 1);

    // state targets
    const target = PALETTE[mode] || PALETTE.idle;
    this.cols.forEach((c, i) => c.forEach((x, k) => { c[k] = x + (target[i][k] - x) * Math.min(1, dt * 2.5); }));
    const spin = mode === 'thinking' ? 0.9 : mode === 'speaking' ? 0.18 : 0.07;
    const scale = mode === 'listening' ? 1.0 + e * 0.06
      : mode === 'speaking' ? 0.97 + e * 0.08
      : mode === 'thinking' ? 0.93 + 0.02 * Math.sin(this.t * 3)
      : 0.92 + 0.025 * Math.sin(this.t * 1.05);                  // slow breathing when idle
    const flow = mode === 'thinking' ? 2.6 : mode === 'idle' ? 0.7 : 1.4;
    this.spin += (spin - this.spin) * Math.min(1, dt * 1.5);
    this.scale += (scale - this.scale) * Math.min(1, dt * 6);
    this.flow += (flow - this.flow) * Math.min(1, dt * 1.2);

    // idle glances when nobody moves the pointer
    if (this.t > this.nextGlance) {
      const calmMode = mode === 'idle' || mode === 'thinking';
      this.gazeTarget = calmMode ? [(Math.random() - 0.5) * 0.9, (Math.random() - 0.4) * 0.6] : [0, 0.05];
      this.nextGlance = this.t + 2.5 + Math.random() * 3.5;
    }
    this.gaze = this.gaze.map((g, i) => g + (this.gazeTarget[i] - g) * Math.min(1, dt * 3.5));

    // real waveform, 24 points around the body
    const shape = v.shape;
    for (let i = 0; i < 24; i++) {
      const s = shape[Math.floor((i / 24) * (shape.length - 1))] || 0;
      this.wave[i] += (s - this.wave[i]) * 0.4;
    }

    const gl = this.gl, u = this.u;
    gl.uniform2f(u.uRes, this.canvas.width, this.canvas.height);
    gl.uniform1f(u.uTime, this.t);
    gl.uniform1f(u.uEnergy, e);
    gl.uniform1f(u.uLow, v.parts[0] * (mode === 'idle' ? 0 : 1));
    gl.uniform1f(u.uMid, v.parts[1] * (mode === 'idle' ? 0 : 1));
    gl.uniform1f(u.uHigh, v.parts[2] * (mode === 'idle' ? 0 : 1));
    gl.uniform1f(u.uSpin, this.spin);
    gl.uniform1f(u.uScale, this.scale);
    gl.uniform1f(u.uFlow, this.flow);
    gl.uniform3fv(u.uA, this.cols[0]); gl.uniform3fv(u.uB, this.cols[1]); gl.uniform3fv(u.uC, this.cols[2]);
    gl.uniform2f(u.uGaze, this.gaze[0], this.gaze[1]);
    gl.uniform1fv(u.uWave, this.wave);
    const started = performance.now();
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

    // keep it smooth on slower Macs: lower the resolution if frames take too long
    if (dt > 0.024) this.slow++; else this.slow = Math.max(0, this.slow - 1);
    if (this.slow > 40 && this.quality > 0.6) { this.quality *= 0.8; this.slow = 0; this.resize(); }
    this.lastDraw = performance.now() - started;
  }
}

/* Drifting motes of light around the presence: pulled in while it listens, pushed out by its voice. */
export class Dust {
  constructor(canvas, viz, count = 70) {
    this.canvas = canvas; this.viz = viz;
    this.ctx = canvas.getContext('2d');
    this.motes = Array.from({ length: count }, () => this.spawn(true));
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
    const loop = ts => { this.frame(ts); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }
  spawn(anywhere) {
    const a = Math.random() * Math.PI * 2, r = anywhere ? 0.25 + Math.random() * 0.75 : 0.95 + Math.random() * 0.1;
    return { a, r, z: Math.random(), s: 0.4 + Math.random() * 1.2, drift: (Math.random() - 0.5) * 0.06, tw: Math.random() * 6 };
  }
  resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const { width, height } = this.canvas.getBoundingClientRect();
    this.w = Math.max(1, width); this.h = Math.max(1, height);
    this.canvas.width = Math.round(this.w * dpr); this.canvas.height = Math.round(this.h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  frame(ts) {
    const dt = Math.min(0.05, ((ts - (this.last || ts)) / 1000) || 0.016);
    this.last = ts;
    if (!this.canvas.offsetParent || document.hidden) return;
    const v = this.viz, e = v.calm, mode = v.mode;
    const { ctx, w, h } = this;
    ctx.clearRect(0, 0, w, h);
    const cx = w / 2, cy = h * 0.42, R = Math.min(w, h) * 0.62;
    const pull = mode === 'listening' ? -0.05 - e * 0.25 : mode === 'speaking' ? 0.02 + e * 0.35 : mode === 'thinking' ? 0 : 0.004;
    const swirl = mode === 'thinking' ? 0.35 : 0.04 + e * 0.15;
    const tint = mode === 'speaking' ? '244,220,184' : mode === 'thinking' ? '196,186,255' : '168,226,236';
    for (let i = 0; i < this.motes.length; i++) {
      const m = this.motes[i];
      m.a += (swirl + m.drift) * dt * (0.6 + m.z);
      m.r += pull * dt * (0.5 + m.z);
      m.tw += dt * 2;
      if (m.r < 0.22 || m.r > 1.1) { this.motes[i] = this.spawn(m.r < 0.22); continue; }
      const x = cx + Math.cos(m.a) * m.r * R, y = cy + Math.sin(m.a) * m.r * R * 0.62;   // tilted orbit = depth
      const alpha = (0.12 + 0.35 * m.z) * (0.6 + 0.4 * Math.sin(m.tw)) * (1 - Math.max(0, m.r - 0.85) * 4);
      ctx.fillStyle = `rgba(${tint},${Math.max(0, alpha) * (0.6 + e)})`;
      ctx.beginPath();
      ctx.arc(x, y, m.s * (0.6 + m.z) * (1 + e * 0.6), 0, Math.PI * 2);
      ctx.fill();
    }
  }
}
