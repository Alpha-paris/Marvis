/* Marvis as a human hologram: a real portrait (assets/human/marvis_human.png) turned into a living figure of light.
   Two layers share the same motion field so they never drift apart:
     1. the portrait itself, softly warped (breathing, head sway and nods, blinks, gaze, jaw, smile)
     2. ~150k particles sampled from the portrait's own pixels, shimmering, dissolving into dust at the edges,
        with a slow wave of light that re-forms the body from bottom to top.
   Plus: a heartbeat glow behind the sternum, a ripple of light in front of the mouth while speaking,
   floating motes, and bloom. Landmarks (eyes, mouth, neck, chest…) live in assets/human/landmarks.json,
   in image UV (0..1, origin bottom-left), so a new portrait only needs a new JSON. */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const BASE = '/assets/human/';
const DEFAULT_MARKS = {
  image: 'marvis_human.png',
  eyeL: [0.441, 0.709], eyeR: [0.566, 0.709], eyeR_size: [0.034, 0.022],
  mouth: [0.508, 0.506], mouthW: 0.045,
  head: [0.505, 0.66], headR: [0.16, 0.3],
  neck: [0.5, 0.33], chest: [0.53, 0.06],
  maxParticles: 150000,
};

const clamp01 = v => Math.max(0, Math.min(1, v));
const wob = (t, s, ph = 0) => Math.sin(t * s + ph) * 0.6 + Math.sin(t * s * 2.13 + ph * 1.7 + 1.3) * 0.4;
const ease = (cur, target, dt, speed) => cur + (target - cur) * Math.min(1, dt * speed);

/* How each state feels. Values are eased, never snapped. */
const STATE = {
  idle:      { lean: 0.0, smile: 0.35, gazeAmp: 1.0, sway: 1.0, swirl: 0.0, glow: 0.9, nod: 0.0 },
  listening: { lean: 1.0, smile: 0.45, gazeAmp: 0.15, sway: 0.6, swirl: 0.0, glow: 1.1, nod: 0.6 },
  thinking:  { lean: 0.3, smile: 0.05, gazeAmp: 0.0, sway: 0.4, swirl: 1.0, glow: 1.0, nod: 0.0 },
  speaking:  { lean: 0.5, smile: 0.5, gazeAmp: 0.2, sway: 0.8, swirl: 0.2, glow: 1.25, nod: 1.0 },
  error:     { lean: 0.0, smile: 0.0, gazeAmp: 0.4, sway: 0.5, swirl: 0.0, glow: 0.6, nod: 0.0 },
};

/* ---------------------------------------------------------------- shared GLSL: the motion field */
function motionGLSL(m) {
  const v = a => `vec2(${a[0].toFixed(4)}, ${a[1].toFixed(4)})`;
  return `
uniform float uTime, uBreath, uHead, uNod, uLean, uBlink, uMouth, uSmile, uVoice, uSwirl;
uniform vec2 uGaze;
const vec2 EYE_L = ${v(m.eyeL)}; const vec2 EYE_R = ${v(m.eyeR)}; const vec2 EYE_S = ${v(m.eyeR_size)};
const vec2 MOUTH = ${v(m.mouth)}; const float MOUTH_W = ${m.mouthW.toFixed(4)};
const vec2 HEAD = ${v(m.head)}; const vec2 HEAD_R = ${v(m.headR)};
const vec2 NECK = ${v(m.neck)}; const vec2 CHEST = ${v(m.chest)};

float blob(vec2 p, vec2 c, vec2 r){ return 1.0 - smoothstep(0.0, 1.0, length((p - c) / r)); }

/* Where a point of the portrait moves to this frame (forward motion, in image UV). */
vec2 moveTo(vec2 p){
  vec2 o = p;
  // breathing: chest and shoulders rise and widen a little; the head rides on top
  float torso = smoothstep(NECK.y + 0.05, NECK.y - 0.25, p.y);
  p.y += uBreath * 0.0032 * (0.4 + 0.6 * torso);
  p.x = 0.5 + (p.x - 0.5) * (1.0 + uBreath * 0.0022 * torso);
  // leaning in (listening): head and shoulders come a little closer
  float upper = smoothstep(CHEST.y, NECK.y + 0.1, p.y);
  p = HEAD + (p - HEAD) * (1.0 + uLean * 0.018 * upper);
  // head: turns around the neck, nods
  float head = blob(o, HEAD, HEAD_R);
  float a = uHead * 0.03 * head;
  vec2 q = p - NECK;
  q = vec2(cos(a) * q.x - sin(a) * q.y, sin(a) * q.x + cos(a) * q.y);
  p = mix(p, NECK + q, head);
  p.y += uNod * 0.006 * head;
  // eyes: lids close toward the eye line (blink); irises glance
  float eL = blob(o, EYE_L, EYE_S), eR = blob(o, EYE_R, EYE_S);
  float eyes = max(eL, eR);
  float eyeY = eL > eR ? EYE_L.y : EYE_R.y;
  p.y += (eyeY + uNod * 0.006 - p.y) * uBlink * eyes * 0.9;
  float iris = max(blob(o, EYE_L, EYE_S * 0.55), blob(o, EYE_R, EYE_S * 0.55));
  p += uGaze * vec2(0.006, 0.004) * iris;
  // mouth: jaw and lower lip drop with the voice; corners lift with the smile
  float below = smoothstep(MOUTH.y + 0.004, MOUTH.y - 0.012, o.y);
  float jaw = blob(o, MOUTH - vec2(0.0, 0.05), vec2(MOUTH_W * 2.4, 0.09)) * below;
  p.y -= uMouth * 0.014 * jaw;
  float corners = blob(o, MOUTH + vec2(-MOUTH_W, 0.0), vec2(0.018)) + blob(o, MOUTH + vec2(MOUTH_W, 0.0), vec2(0.018));
  p.y += uSmile * 0.0035 * corners;
  float cheeks = blob(o, MOUTH + vec2(-MOUTH_W * 1.6, 0.05), vec2(0.03)) + blob(o, MOUTH + vec2(MOUTH_W * 1.6, 0.05), vec2(0.03));
  p.y += uSmile * 0.002 * cheeks;
  return p;
}`;
}

/* ---------------------------------------------------------------- layer 1: the portrait */
const PLANE_VERT = `
uniform vec2 uVis; varying vec2 vUv;
void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

const planeFrag = m => `
uniform sampler2D uTex; uniform vec2 uVis; uniform vec3 uFrame; uniform vec3 uTint; uniform float uBase, uBeat, uGlow, uFlick;
varying vec2 vUv;
${motionGLSL(m)}
void main(){
  vec2 s = uFrame.xy + (vUv - 0.5) * uVis / uFrame.z;   // screen point -> portrait point
  vec2 d = moveTo(s) - s;
  vec2 p = s - d;                              // inverse of the motion (good enough: motions are small)
  p = s - (moveTo(p) - p);                     // one refinement step
  vec3 col = texture2D(uTex, p).rgb;
  vec2 edge = smoothstep(vec2(0.0, 0.0), vec2(0.03, 0.16), p) * smoothstep(vec2(0.0), vec2(0.03), 1.0 - p);
  col *= edge.x * edge.y;                      // nothing outside the portrait, soft border
  // inside of the mouth when it opens
  float open = blob(p, MOUTH - vec2(0.0, 0.006), vec2(MOUTH_W * 0.75, 0.002 + 0.012 * uMouth));
  col = mix(col, vec3(0.02, 0.03, 0.06), clamp(uMouth * 1.6, 0.0, 1.0) * open);
  // heartbeat behind the sternum (warm gold), and the life glow on cheeks and lips
  vec2 dc = (p - CHEST) * vec2(1.0, 1.4);
  col += vec3(1.0, 0.72, 0.35) * exp(-dot(dc, dc) / 0.0018) * (0.08 + 0.22 * uBeat + 0.18 * uVoice) * uGlow;
  float life = blob(p, MOUTH, vec2(MOUTH_W * 1.4, 0.02)) * 0.5
             + blob(p, MOUTH + vec2(-MOUTH_W * 1.7, 0.06), vec2(0.035)) * 0.35
             + blob(p, MOUTH + vec2( MOUTH_W * 1.7, 0.06), vec2(0.035)) * 0.35;
  col += vec3(1.0, 0.7, 0.4) * life * (0.05 + 0.08 * uVoice);
  col *= uTint * (1.0 - uFlick);
  col = max(col - 0.025, 0.0) * 1.03;          // the portrait's own black stays black
  gl_FragColor = vec4(col * uBase, 1.0);
}`;

/* ---------------------------------------------------------------- layer 2: particles */
const pointsVert = m => `
attribute vec2 aUv; attribute vec3 aCol; attribute float aLum; attribute float aRnd;
uniform vec2 uVis; uniform vec3 uFrame; uniform float uSize, uWave, uFlick; uniform vec2 uCam;
varying vec3 vCol; varying float vA;
${motionGLSL(m)}
void main(){
  vec2 p = moveTo(aUv);
  float r = aRnd;
  // shimmer: every particle breathes on its own; dim ones wander more
  float w = 1.0 - aLum;
  p += vec2(sin(uTime * (0.7 + r * 1.9) + r * 41.0), cos(uTime * (0.6 + r * 1.7) + r * 17.0)) * (0.0004 + 0.0018 * w * w);
  // thinking: a slow swirl of the loose particles around the head
  vec2 hq = p - HEAD; float hr = length(hq);
  float sw = uSwirl * w * smoothstep(0.35, 0.05, hr) * 0.01;
  p += vec2(-hq.y, hq.x) * sw * sin(uTime * 0.8 + r * 6.0);
  // dust: the faintest particles drift up and fade, then come back
  float dust = step(aLum, 0.22) * step(0.45, r);
  float rise = fract(uTime * (0.015 + 0.03 * r) + r * 7.0);
  p.y += dust * rise * 0.05;
  p.x += dust * sin(uTime * 0.5 + r * 30.0) * 0.006 * rise;
  // a wave of light slowly re-forms the body from bottom to top
  float band = exp(-pow((aUv.y - uWave) * 22.0, 2.0));
  p.x += band * (r - 0.5) * 0.004;
  // speaking: particles around the mouth vibrate with the voice
  float lips = blob(aUv, MOUTH, vec2(MOUTH_W * 1.8, 0.03));
  p += vec2(r - 0.5, fract(r * 13.7) - 0.5) * lips * uVoice * 0.004;
  // depth parallax: bright (near) particles move more with the camera drift
  p += uCam * (aLum - 0.4) * 0.006;
  vec2 s = 0.5 + (p - uFrame.xy) * uFrame.z / uVis;
  gl_Position = vec4(s * 2.0 - 1.0, 0.0, 1.0);
  float face = blob(aUv, HEAD, HEAD_R);
  gl_PointSize = uSize * (0.55 + 0.9 * aLum) * (1.0 - 0.25 * face);
  vCol = aCol * (1.0 + band * 1.2);
  vA = smoothstep(0.0, 0.16, aUv.y) * (0.05 + 0.2 * aLum) * (1.0 - dust * rise) * (1.0 - uFlick) * (0.85 + 0.15 * sin(uTime * 3.0 + r * 50.0));
}`;

const POINTS_FRAG = `
varying vec3 vCol; varying float vA;
void main(){
  float d = length(gl_PointCoord - 0.5);
  float a = smoothstep(0.5, 0.0, d);
  gl_FragColor = vec4(vCol * a * vA, 1.0);
}`;

/* ---------------------------------------------------------------- ripple of light in front of the mouth */
const rippleVert = m => `
attribute float aRing; attribute float aAng;
uniform vec2 uVis; uniform vec3 uFrame; uniform float uTime, uVoice, uSize; uniform vec2 uMouthNow;
varying float vA;
void main(){
  float k = fract(uTime * 0.9 + aRing / 3.0);
  float rad = 0.006 + k * 0.035;
  vec2 p = uMouthNow + vec2(cos(aAng) * rad * 1.6, sin(aAng) * rad * 0.45 - 0.004);
  vec2 s = 0.5 + (p - uFrame.xy) * uFrame.z / uVis;
  gl_Position = vec4(s * 2.0 - 1.0, 0.0, 1.0);
  gl_PointSize = uSize * 0.9;
  vA = (1.0 - k) * uVoice * smoothstep(0.0, 0.15, k) * 0.35 * fract(sin(aAng * 91.7 + aRing) * 4375.5) * (0.4 + 0.6 * abs(sin(aAng * 3.0 + uTime)));
}`;
const RIPPLE_FRAG = `
varying float vA;
void main(){ float d = length(gl_PointCoord - 0.5); gl_FragColor = vec4(vec3(0.6, 0.9, 1.0) * smoothstep(0.5, 0.0, d) * vA, 1.0); }`;

/* ---------------------------------------------------------------- animated background */
const BG_FRAG = `
uniform vec2 uRes, uHeadScreen; uniform float uTime, uVoice, uGlow, uBeat;
varying vec2 vUv;
float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(h(i), h(i + vec2(1, 0)), f.x), mix(h(i + vec2(0, 1)), h(i + vec2(1, 1)), f.x), f.y); }
float fbm(vec2 p){ float s = 0.0, a = 0.5; for (int i = 0; i < 5; i++) { s += a * n(p); p = p * 2.02 + 3.1; a *= 0.5; } return s; }
void main(){
  vec2 asp = vec2(uRes.x / uRes.y, 1.0);
  vec2 p = vUv * asp, c = uHeadScreen * asp;
  float t = uTime * 0.025;
  // deep space: two slow layers of nebula, cyan and violet, very dark
  float a = fbm(p * 1.6 + vec2(t, -t * 0.6));
  float b = fbm(p * 2.4 - vec2(t * 0.7, t * 0.4) + a * 1.5);
  vec3 col = vec3(0.004, 0.008, 0.018);
  col += vec3(0.02, 0.09, 0.14) * pow(a, 2.2) * 0.9;
  col += vec3(0.09, 0.03, 0.16) * pow(b, 2.6) * 0.8;
  // a soft halo and slow light rays behind the head, breathing with the voice
  vec2 d = p - c; float r = length(d); float ang = atan(d.y, d.x);
  float rays = pow(0.5 + 0.5 * sin(ang * 9.0 + uTime * 0.12) * sin(ang * 5.0 - uTime * 0.07), 3.0);
  float halo = exp(-r * r / 0.12) * (0.05 + 0.07 * uVoice + 0.015 * uBeat) * uGlow;
  col += vec3(0.25, 0.65, 0.9) * halo;
  col += vec3(0.2, 0.5, 0.8) * rays * exp(-r * 2.2) * 0.05 * (0.6 + uVoice);
  // faint far stars that twinkle
  vec2 g = floor(vUv * uRes / 3.0);
  float star = step(0.9985, h(g)) * (0.5 + 0.5 * sin(uTime * (1.0 + h(g + 7.0) * 3.0) + h(g) * 50.0));
  col += vec3(0.6, 0.85, 1.0) * star * 0.35;
  // vignette
  vec2 v = vUv - 0.5; col *= 1.0 - dot(v, v) * 1.1;
  gl_FragColor = vec4(col, 1.0);
}`;

/* ---------------------------------------------------------------- the figure */
export class Human {
  constructor(canvas, viz) {
    this.canvas = canvas;
    this.viz = viz;
    this.mode = 'idle';
    this.t = 0; this.last = 0; this.raf = 0; this.visible = false;
    this.quality = 1; this.bloomOn = true; this.slow = 0;
    this.cur = { ...STATE.idle, mouth: 0, blink: 0, voice: 0 };
    this.gaze = [0, 0]; this.gazeTarget = [0, 0]; this.nextGlance = 1.5;
    this.blinkAt = 1.5 + Math.random() * 2; this.blinkT = -1;
    this.nodT = -1; this.nodAt = 0; this.flick = 0; this.lastVoice = 0;

    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'high-performance' });
    this.renderer.setClearColor(0x000000, 1);
    this.camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.scene = new THREE.Scene();

    this.ready = this.load();
    this.ready.catch(() => {});
  }

  async load() {
    let marks = DEFAULT_MARKS;
    try {
      const r = await fetch(BASE + 'landmarks.json', { cache: 'no-cache' });
      if (r.ok) marks = { ...DEFAULT_MARKS, ...(await r.json()) };
    } catch { /* defaults */ }
    this.marks = marks;
    const img = await new Promise((resolve, reject) => {
      const im = new Image();
      im.onload = () => resolve(im);
      im.onerror = () => reject(new Error('portrait did not load'));
      im.src = BASE + marks.image;
    });
    this.aspect = img.width / img.height;
    this.build(img, marks);
    this.resize();
    new ResizeObserver(() => this.resize()).observe(this.canvas);
    new IntersectionObserver(([e]) => { this.visible = e.isIntersecting; this.wake(); }).observe(this.canvas);
    document.addEventListener('visibilitychange', () => this.wake());
    this.wake();
    return this;
  }

  build(img, marks) {
    const texture = new THREE.Texture(img);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.minFilter = THREE.LinearFilter;
    texture.needsUpdate = true;

    const U = this.uniforms = {
      uTex: { value: texture }, uVis: { value: new THREE.Vector2(1, 1) }, uTint: { value: new THREE.Vector3(1, 1, 1) },
      uTime: { value: 0 }, uBreath: { value: 0 }, uHead: { value: 0 }, uNod: { value: 0 }, uLean: { value: 0 },
      uBlink: { value: 0 }, uMouth: { value: 0 }, uSmile: { value: 0.3 }, uVoice: { value: 0 }, uSwirl: { value: 0 },
      uGaze: { value: new THREE.Vector2() }, uBase: { value: 0.9 }, uBeat: { value: 0 }, uGlow: { value: 1 },
      uFlick: { value: 0 }, uSize: { value: 2 }, uWave: { value: -1 }, uCam: { value: new THREE.Vector2() },
      uMouthNow: { value: new THREE.Vector2(...marks.mouth) },
      uFrame: { value: new THREE.Vector3(0.5, 0.5, 1) },
    };

    U.uRes = { value: new THREE.Vector2(1, 1) };
    U.uHeadScreen = { value: new THREE.Vector2(0.5, 0.6) };
    const bg = new THREE.Mesh(new THREE.PlaneGeometry(2, 2),
      new THREE.ShaderMaterial({ vertexShader: PLANE_VERT, fragmentShader: BG_FRAG, uniforms: U, depthTest: false }));
    bg.renderOrder = -1; bg.frustumCulled = false;
    // the portrait is added on top of the background (its black adds nothing)
    const plane = new THREE.Mesh(new THREE.PlaneGeometry(2, 2),
      new THREE.ShaderMaterial({ vertexShader: PLANE_VERT, fragmentShader: planeFrag(marks), uniforms: U, depthTest: false,
        transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
    plane.renderOrder = 0; plane.frustumCulled = false;

    const points = new THREE.Points(this.sample(img, marks),
      new THREE.ShaderMaterial({ vertexShader: pointsVert(marks), fragmentShader: POINTS_FRAG, uniforms: U,
        transparent: true, depthTest: false, depthWrite: false, blending: THREE.AdditiveBlending }));
    points.frustumCulled = false; points.renderOrder = 1;

    const ripple = new THREE.Points(this.rippleGeometry(),
      new THREE.ShaderMaterial({ vertexShader: rippleVert(marks), fragmentShader: RIPPLE_FRAG, uniforms: U,
        transparent: true, depthTest: false, depthWrite: false, blending: THREE.AdditiveBlending }));
    ripple.frustumCulled = false; ripple.renderOrder = 2;

    this.motes = this.buildMotes();
    this.scene.add(bg, plane, points, ripple, this.motes);

    const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType });
    this.composer = new EffectComposer(this.renderer, target);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.32, 0.4, 0.62);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());
  }

  /* Particles come from the portrait's own pixels: denser where it is bright (eyes, face, lips),
     sparse in the dark. The face gets extra particles so its details stay sharp. */
  sample(img, marks) {
    const W = Math.min(1100, img.width), H = Math.round(W / this.aspect);
    const c = document.createElement('canvas'); c.width = W; c.height = H;
    const g = c.getContext('2d', { willReadFrequently: true });
    g.drawImage(img, 0, 0, W, H);
    const px = g.getImageData(0, 0, W, H).data;
    const face = (u, v) => {
      const dx = (u - marks.head[0]) / marks.headR[0], dy = (v - marks.head[1]) / marks.headR[1];
      return Math.max(0, 1 - Math.sqrt(dx * dx + dy * dy));
    };
    const uv = [], col = [], lum = [], rnd = [];
    let rand = 12345;
    const next = () => ((rand = (rand * 1664525 + 1013904223) >>> 0) / 4294967296);
    const max = marks.maxParticles;
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const i = (y * W + x) * 4;
        const r = px[i] / 255, gg = px[i + 1] / 255, b = px[i + 2] / 255;
        const l = Math.max(r, gg, b);
        if (l < 0.05) continue;
        const u = (x + 0.5) / W, v = 1 - (y + 0.5) / H;
        const keep = Math.pow(l, 1.3) * 0.34 * (1 + 1.6 * face(u, v));
        if (next() > keep) continue;
        uv.push(u + (next() - 0.5) / W, v + (next() - 0.5) / H);
        col.push(r * 1.15, gg * 1.15, b * 1.2);
        lum.push(l); rnd.push(next());
        if (lum.length >= max) break;
      }
      if (lum.length >= max) break;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(lum.length * 3), 3));
    geo.setAttribute('aUv', new THREE.BufferAttribute(new Float32Array(uv), 2));
    geo.setAttribute('aCol', new THREE.BufferAttribute(new Float32Array(col), 3));
    geo.setAttribute('aLum', new THREE.BufferAttribute(new Float32Array(lum), 1));
    geo.setAttribute('aRnd', new THREE.BufferAttribute(new Float32Array(rnd), 1));
    this.count = lum.length;
    return geo;
  }

  rippleGeometry() {
    const n = 3 * 90, ring = new Float32Array(n), ang = new Float32Array(n);
    for (let i = 0; i < n; i++) { ring[i] = Math.floor(i / 90); ang[i] = ((i % 90) / 90) * Math.PI * 2; }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    geo.setAttribute('aRing', new THREE.BufferAttribute(ring, 1));
    geo.setAttribute('aAng', new THREE.BufferAttribute(ang, 1));
    return geo;
  }

  buildMotes() {
    const n = 140;
    this.moteSeed = Array.from({ length: n }, () => ({ x: Math.random() * 2 - 1, y: Math.random() * 2 - 1, s: Math.random() }));
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    const m = new THREE.Points(geo, new THREE.PointsMaterial({
      color: 0xa8f0ff, size: 2, sizeAttenuation: false, transparent: true, opacity: 0.5,
      blending: THREE.AdditiveBlending, depthWrite: false, depthTest: false,
    }));
    m.frustumCulled = false; m.renderOrder = 3;
    return m;
  }

  setMode(mode) {
    const next = STATE[mode] ? mode : 'idle';
    if (next !== this.mode) this.flick = 1;            // a soft shimmer when the state changes
    this.mode = next;
  }

  resize() {
    if (!this.composer) return;
    const { width, height } = this.canvas.getBoundingClientRect();
    if (!width || !height) return;
    const pr = Math.min(2, window.devicePixelRatio || 1) * this.quality;
    this.renderer.setPixelRatio(pr);
    this.renderer.setSize(width, height, false);
    this.composer.setPixelRatio(pr);
    this.composer.setSize(width, height);
        const a = width / height;
    // the full height always fits; wide stages show more of the background on the sides, tall ones crop the sides
    const vis = this.uniforms.uVis.value.set(a / this.aspect, 1);
    this.uniforms.uRes.value.set(width, height);
    // frame: the portrait a little smaller than the stage, centred on the figure, so there is air around the head
    const zoom = this.marks.zoom ?? 0.86, cy = this.marks.frameY ?? 0.56;
    const F = this.uniforms.uFrame.value.set(0.5, cy, zoom);
    const hd = this.marks.head;
    this.uniforms.uHeadScreen.value.set(0.5 + (hd[0] - F.x) * F.z / vis.x, 0.5 + (hd[1] - F.y) * F.z / vis.y);
    this.uniforms.uSize.value = Math.max(1.4, 2.1 * pr * Math.sqrt(height / 900));
    this.moteSize = 1.6 * pr;
  }

  running() { return this.visible && !document.hidden && Boolean(this.composer); }
  wake() { if (!this.raf && this.running()) { this.last = 0; this.raf = requestAnimationFrame(this.tick); } }
  tick = ts => {
    this.raf = 0;
    if (!this.running()) return;
    this.frame(ts);
    this.raf = requestAnimationFrame(this.tick);
  };

  frame(ts) {
    const dt = Math.min(0.05, this.last ? (ts - this.last) / 1000 : 0.016);
    this.last = ts;
    this.t += dt;
    const t = this.t, U = this.uniforms, c = this.cur, S = STATE[this.mode];
    this.adapt(dt);

    for (const k of ['lean', 'smile', 'gazeAmp', 'sway', 'swirl', 'glow', 'nod']) c[k] = ease(c[k], S[k], dt, 2.2);

    // the real sound: the user's voice while listening, Marvis's own voice while speaking
    const loud = clamp01(this.viz?.calm || 0);
    const parts = this.viz?.parts || [0, 0, 0];
    const speaking = this.mode === 'speaking';
    c.voice = ease(c.voice, speaking ? loud : 0, dt, 12);

    // breathing (~4.5 s); quicker and shallower while speaking
    U.uBreath.value = wob(t, speaking ? 1.9 : 1.4);
    // head: slow, never-repeating sway; small nods on stressed syllables while speaking or listening
    let nod = 0;
    const accent = speaking ? parts[0] : (this.mode === 'listening' ? loud : 0);
    if (c.nod > 0.3 && this.nodT < 0 && t > this.nodAt && accent > 0.45) { this.nodT = 0; }
    if (this.nodT >= 0) {
      this.nodT += dt;
      const p = this.nodT / 0.45;
      if (p >= 1) { this.nodT = -1; this.nodAt = t + 0.6 + Math.random() * 1.2; } else nod = -Math.sin(Math.PI * p);
    }
    U.uHead.value = wob(t, 0.21, 3) * 0.5 * c.sway + (this.mode === 'listening' ? 0.35 : 0) * c.lean;
    U.uNod.value = ease(U.uNod.value, nod * c.nod + (this.mode === 'thinking' ? 0.25 : 0), dt, 10);
    U.uLean.value = c.lean;
    U.uSmile.value = c.smile + (speaking ? 0.15 * parts[1] : 0);
    U.uSwirl.value = c.swirl;

    // eyes: glance around when idle, hold eye contact when listening, look up and aside when thinking
    if (t > this.nextGlance) {
      this.gazeTarget = [(Math.random() - 0.5) * 1.6, (Math.random() - 0.5) * 0.8];
      this.nextGlance = t + 1.8 + Math.random() * 3.2;
    }
    const tx = this.mode === 'thinking' ? 0.8 : this.gazeTarget[0] * c.gazeAmp;
    const ty = this.mode === 'thinking' ? 0.9 : this.gazeTarget[1] * c.gazeAmp;
    this.gaze[0] = ease(this.gaze[0], tx, dt, 6);   // eyes move fast, like saccades
    this.gaze[1] = ease(this.gaze[1], ty, dt, 6);
    U.uGaze.value.set(this.gaze[0], this.gaze[1]);

    // blinks every 2–6 s (a little more often while thinking), sometimes a double blink
    if (this.blinkT < 0 && t > this.blinkAt) this.blinkT = 0;
    let closed = 0;
    if (this.blinkT >= 0) {
      this.blinkT += dt;
      const p = this.blinkT / 0.16;
      if (p >= 1) {
        this.blinkT = -1;
        this.blinkAt = t + (Math.random() < 0.15 ? 0.18 : (this.mode === 'thinking' ? 1.5 : 2.2) + Math.random() * 3.8);
      } else closed = Math.sin(Math.PI * p);
    }
    U.uBlink.value = closed;

    // mouth: opens with the voice, shaped by the low/mid bands so it doesn't flap
    const target = speaking ? clamp01((loud - 0.06) * 2.4) * (0.65 + 0.35 * parts[1]) : 0;
    c.mouth = ease(c.mouth, target, dt, target > c.mouth ? 22 : 14);
    U.uMouth.value = c.mouth;
    U.uVoice.value = c.voice;
    U.uMouthNow.value.set(this.marks.mouth[0], this.marks.mouth[1] - c.mouth * 0.007);

    // heartbeat: "lub-dub" about 64 bpm, stronger when speaking
    const beatT = (t * 64 / 60) % 1;
    const beat = Math.exp(-Math.pow((beatT - 0.05) / 0.04, 2)) + 0.6 * Math.exp(-Math.pow((beatT - 0.2) / 0.045, 2));
    U.uBeat.value = beat;
    U.uGlow.value = c.glow + (this.mode === 'listening' ? loud * 0.4 : 0);

    // a wave of light re-forms the body every ~9 s
    U.uWave.value = ((t / 9) % 1) * 1.6 - 0.3;

    // slow cinematic drift (parallax)
    U.uCam.value.set(Math.sin(t * 0.13) * 0.8, Math.sin(t * 0.09 + 1) * 0.5);

    // state-change shimmer
    this.flick = Math.max(0, this.flick - dt * 3);
    U.uFlick.value = this.flick * 0.15 * (0.5 + 0.5 * Math.sin(t * 60));
    const tint = this.mode === 'error' ? [1.1, 0.85, 0.9] : this.mode === 'thinking' ? [0.98, 0.96, 1.08] : [1, 1, 1];
    U.uTint.value.set(...tint);
    U.uTime.value = t;

    // motes drift upward
    const pos = this.motes.geometry.attributes.position;
    this.moteSeed.forEach((m, i) => {
      m.y += dt * (0.008 + m.s * 0.02);
      if (m.y > 1) { m.y = -1; m.x = Math.random() * 2 - 1; }
      pos.setXYZ(i, m.x + 0.01 * Math.sin(t * 0.7 + m.s * 9), m.y, 0);
    });
    pos.needsUpdate = true;
    this.motes.material.size = this.moteSize || 2;

    this.composer.render();
  }

  /* Keep it smooth: turn the bloom off first, then lower the resolution, if frames get slow. */
  adapt(dt) {
    if (dt > 1 / 40) this.slow++; else this.slow = Math.max(0, this.slow - 1);
    if (this.slow > 90 && this.bloomOn) { this.bloomOn = false; this.bloom.enabled = false; this.slow = 0; }
    else if (this.slow > 90 && this.quality > 0.7) { this.quality = 0.75; this.resize(); this.slow = 0; }
  }
}
