/* Marvis's hologram body: points of light, skinned to a skeleton, moved by the real voice.
   The bones are posed on the CPU each frame; the GPU moves every point (skinning) and draws the glow.
   Lip sync uses the sound analysers that the lens already has (mic while listening, voice while speaking). */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { buildAnatomy, BONE, FINGERS } from './anatomy.js';

const BONE_COUNT = 24;

/* ------------------------------------------------------------------ skeleton */
class Rig {
  constructor(bones) {
    this.bones = bones;
    this.bind = bones.map(b => new THREE.Vector3(...b.bind));
    this.local = bones.map((b, i) => (b.parent < 0 ? this.bind[i].clone() : this.bind[i].clone().sub(this.bind[b.parent])));
    this.invBind = this.bind.map(p => new THREE.Matrix4().makeTranslation(-p.x, -p.y, -p.z));
    this.rot = bones.map(() => new THREE.Euler());
    this.loc = bones.map(() => new THREE.Matrix4());
    this.world = bones.map(() => new THREE.Matrix4());
    this.skin = bones.map(() => new THREE.Matrix4());     // sent to the GPU
  }
  update() {
    for (let i = 0; i < this.bones.length; i++) {
      this.loc[i].makeRotationFromEuler(this.rot[i]);
      this.loc[i].setPosition(this.local[i]);
      const p = this.bones[i].parent;
      if (p < 0) this.world[i].copy(this.loc[i]);
      else this.world[i].multiplyMatrices(this.world[p], this.loc[i]);
      this.skin[i].multiplyMatrices(this.world[i], this.invBind[i]);
    }
  }
}

/* ------------------------------------------------------------------ shaders */
const SKIN = `
uniform mat4 uBones[${BONE_COUNT}];
attribute vec2 aBone, aW;
`;

const POINTS_VERT = `${SKIN}
uniform float uTime, uPixel, uOpen, uSpread, uPucker, uLid, uSmile, uBrow, uGlow, uHeat;
attribute vec3 aNormal, aCol, aOpen, aSpread, aPucker, aLid, aSmile, aBrow;
attribute float aSize, aGlow;
attribute vec3 aSeed;
varying vec3 vCol;
varying float vA, vY;
void main() {
  vec3 rest = position + uOpen * aOpen + uSpread * aSpread + uPucker * aPucker + uLid * aLid + uSmile * aSmile + uBrow * aBrow;
  if (aSeed.x > 0.5) rest.y = 0.92 + mod(aSeed.y + uTime * 0.03, 1.0) * 0.6;   // motes rise and wrap
  mat4 skin = uBones[int(aBone.x)] * aW.x + uBones[int(aBone.y)] * aW.y;
  vec4 wp = skin * vec4(rest, 1.0);
  vec3 wn = normalize(mat3(skin) * aNormal);
  vec4 mv = viewMatrix * wp;
  gl_Position = projectionMatrix * mv;
  gl_PointSize = aSize * uPixel / max(-mv.z, 0.1);
  vec3 vd = normalize(cameraPosition - wp.xyz);
  float rim = pow(1.0 - abs(dot(wn, vd)), 1.5);
  float fade = mix(1.0, smoothstep(0.9, 1.02, wp.y), step(abs(wp.x), 0.21));   // the torso dissolves at the waist; arms and hands stay
  float mote = aSeed.x > 0.5 ? 0.45 : 1.0;
  vA = fade * mote * (0.2 + 0.55 * rim + aGlow * uGlow + aSeed.z * uHeat);
  vCol = aCol * (0.6 + 0.45 * rim);
  vY = wp.y;
}`;

const POINTS_FRAG = `
uniform float uTime;
varying vec3 vCol;
varying float vA, vY;
void main() {
  float r = length(gl_PointCoord - 0.5);
  float disc = smoothstep(0.5, 0.0, r);
  float scan = 0.88 + 0.12 * sin(vY * 180.0 - uTime * 6.0);  // moving scanlines
  float a = disc * vA * scan;
  if (a < 0.004) discard;
  gl_FragColor = vec4(vCol, a);
}`;

const LINES_VERT = `${SKIN}
uniform float uTime, uVeins;
attribute vec3 aCol;
attribute float aPhase;
varying vec3 vCol;
varying float vA, vY;
void main() {
  mat4 skin = uBones[int(aBone.x)] * aW.x + uBones[int(aBone.y)] * aW.y;
  vec4 wp = skin * vec4(position, 1.0);
  gl_Position = projectionMatrix * viewMatrix * wp;
  float pulse = 0.5 + 0.5 * sin(aPhase * 9.0 - uTime * 2.4);   // light travels along the vein
  vA = (0.14 + 0.5 * pulse * pulse * pulse) * uVeins * mix(1.0, smoothstep(0.9, 1.02, wp.y), step(abs(wp.x), 0.21));
  vCol = aCol;
  vY = wp.y;
}`;

const LINES_FRAG = `
uniform float uTime;
varying vec3 vCol;
varying float vA, vY;
void main() {
  gl_FragColor = vec4(vCol, vA * (0.85 + 0.15 * sin(vY * 180.0 - uTime * 6.0)));
}`;

/* ------------------------------------------------------------------ states */
/* Target pose for each state. The body eases toward these values, so nothing snaps. */
const POSE = {
  idle:      { jaw: 0, spread: 0, pucker: 0, smile: 0.1, brow: 0, gazeX: 0, gazeY: 0, headPitch: 0.02, headYaw: 0.06, headRoll: 0.05, lean: 0, armUp: 0, armBend: 0.25, curl: 0.15, glow: 0.7 },
  listening: { jaw: 0, spread: 0, pucker: 0, smile: 0.15, brow: 0.35, gazeX: 0, gazeY: 0, headPitch: 0.05, headYaw: 0, headRoll: 0.1, lean: 0.06, armUp: 0, armBend: 0.25, curl: 0.1, glow: 0.9 },
  thinking:  { jaw: 0, spread: 0, pucker: 0, smile: 0, brow: -0.3, gazeX: 0.3, gazeY: 0.25, headPitch: -0.04, headYaw: 0.14, headRoll: -0.08, lean: 0, armUp: 0.1, armBend: 0.9, curl: 0.35, glow: 1.0 },
  speaking:  { jaw: 0, spread: 0, pucker: 0, smile: 0.25, brow: 0.1, gazeX: 0, gazeY: 0, headPitch: 0, headYaw: 0, headRoll: 0.02, lean: 0.03, armUp: 0, armBend: 0.25, curl: 0.1, glow: 1.0 },
  error:     { jaw: 0, spread: 0, pucker: 0, smile: -0.25, brow: -0.6, gazeX: 0, gazeY: 0, headPitch: 0.1, headYaw: 0, headRoll: 0, lean: 0, armUp: 0, armBend: 0.2, curl: 0.2, glow: 0.4 },
};
/* Expressions, added on top of the state. Set with body.setEmotion(name). */
const EMOTION = {
  neutral: {}, happy: { smile: 0.5 }, curious: { brow: 0.45, headRoll: 0.09 }, focused: { brow: -0.4 }, surprised: { brow: 0.9, jaw: 0.3 },
};
const EASE = { jaw: 28, spread: 16, pucker: 16, default: 4 };   // how fast each value follows its target

const clamp01 = x => Math.min(1, Math.max(0, x));
/* Smooth, never-repeating motion: sines with different speeds (no metronome). */
const wob = (t, speed, phase = 0) => Math.sin(t * speed + phase) * 0.6 + Math.sin(t * speed * 2.13 + phase * 1.7 + 1.3) * 0.4;

/* ------------------------------------------------------------------ geometry from the anatomy */
function attr(array, size) { return new THREE.BufferAttribute(new Float32Array(array), size); }
function pointGeometry(P) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', attr(P.pos, 3));
  g.setAttribute('aNormal', attr(P.nrm, 3));
  g.setAttribute('aCol', attr(P.col, 3));
  g.setAttribute('aSize', attr(P.size, 1));
  g.setAttribute('aGlow', attr(P.glow, 1));
  g.setAttribute('aBone', attr(P.bone, 2));
  g.setAttribute('aW', attr(P.w, 2));
  g.setAttribute('aSeed', attr(P.seed, 3));
  g.setAttribute('aOpen', attr(P.open, 3));
  g.setAttribute('aSpread', attr(P.spread, 3));
  g.setAttribute('aPucker', attr(P.pucker, 3));
  g.setAttribute('aLid', attr(P.lid, 3));
  g.setAttribute('aSmile', attr(P.smile, 3));
  g.setAttribute('aBrow', attr(P.brow, 3));
  return g;
}
function lineGeometry(L) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', attr(L.pos, 3));
  g.setAttribute('aCol', attr(L.col, 3));
  g.setAttribute('aBone', attr(L.bone, 2));
  g.setAttribute('aW', attr(L.w, 2));
  g.setAttribute('aPhase', attr(L.phase, 1));
  return g;
}

/* ------------------------------------------------------------------ the body */
export class Body {
  constructor(canvas, viz) {
    this.canvas = canvas;
    this.viz = viz;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'low-power' });
    this.renderer.setClearColor(0x000000, 1);
    this.camera = new THREE.PerspectiveCamera(30, 1, 0.05, 20);
    this.camera.position.set(0, 1.32, 2.7);
    this.camera.lookAt(0, 1.3, 0);
    this.scene = new THREE.Scene();

    const anatomy = buildAnatomy();
    this.rig = new Rig(anatomy.bones);
    this.uniforms = {
      uBones: { value: this.rig.skin }, uTime: { value: 0 }, uPixel: { value: 500 },
      uOpen: { value: 0 }, uSpread: { value: 0 }, uPucker: { value: 0 }, uLid: { value: 0 },
      uSmile: { value: 0 }, uBrow: { value: 0 }, uGlow: { value: 1 }, uVeins: { value: 0.6 }, uHeat: { value: 0 },
    };
    this.points = new THREE.Points(pointGeometry(anatomy.points), new THREE.ShaderMaterial({
      vertexShader: POINTS_VERT, fragmentShader: POINTS_FRAG, uniforms: this.uniforms,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    }));
    this.lines = new THREE.LineSegments(lineGeometry(anatomy.lines), new THREE.ShaderMaterial({
      vertexShader: LINES_VERT, fragmentShader: LINES_FRAG, uniforms: this.uniforms,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    }));
    this.points.frustumCulled = false;
    this.lines.frustumCulled = false;
    this.scene.add(this.points, this.lines);

    this.mode = 'idle';
    this.emotion = EMOTION.neutral;
    this.cur = { ...POSE.idle, jaw: 0, spread: 0, pucker: 0 };   // eased values
    this.t = 0; this.last = 0; this.raf = 0; this.visible = false;
    this.quality = 1; this.bloomOn = true; this.slow = 0; this.fps = 60;
    this.blinkAt = 2 + Math.random() * 2; this.blinkT = -1;
    this.gesture = { at: 3, t0: -10 };

    const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });
    this.composer = new EffectComposer(this.renderer, target);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.38, 0.3, 0.5);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());

    this.resize();
    new ResizeObserver(() => this.resize()).observe(canvas);
    new IntersectionObserver(([entry]) => { this.visible = entry.isIntersecting; this.wake(); }).observe(canvas);
    document.addEventListener('visibilitychange', () => this.wake());
  }

  setMode(mode) { this.mode = POSE[mode] ? mode : 'idle'; }
  setEmotion(name) { this.emotion = EMOTION[name] || EMOTION.neutral; }

  resize() {
    const { width, height } = this.canvas.getBoundingClientRect();
    if (!width || !height) return;
    const pixelRatio = Math.min(2, window.devicePixelRatio || 1) * this.quality;   // capped at 2
    this.renderer.setPixelRatio(pixelRatio);
    this.renderer.setSize(width, height, false);
    this.composer.setPixelRatio(pixelRatio);
    this.composer.setSize(width, height);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    // size of one metre in pixels, so the points keep their real size on screen
    this.uniforms.uPixel.value = this.renderer.domElement.height / (2 * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)));
  }

  running() { return this.visible && !document.hidden; }
  wake() { if (!this.raf && this.running()) { this.last = 0; this.raf = requestAnimationFrame(this.tick); } }
  tick = ts => {
    this.raf = 0;
    if (!this.running()) return;
    this.frame(ts);
    this.raf = requestAnimationFrame(this.tick);
  };

  /* Targets for this moment: the state, the real voice, the gestures and the expression. */
  targets(t, dt) {
    const S = { ...POSE[this.mode] };
    const e = clamp01(this.viz.calm || 0);                      // loudness of the real sound
    const [lo, mi, hi] = this.viz.parts || [0, 0, 0];
    const total = lo + mi + hi + 1e-3;
    if (this.mode === 'speaking') {
      // lip sync: loud = mouth open; high sounds (s, i) spread the lips, low sounds (o, u) round them
      S.jaw = clamp01(e * 2.2);
      S.spread = clamp01((hi / total - 0.25) * 2.5) * S.jaw;
      S.pucker = clamp01((lo / total - 0.42) * 2.5) * S.jaw;
      S.headPitch += 0.035 * Math.sin(t * 2.6) + 0.05 * e;     // small nods on the stressed words
      S.glow += 1.8 * e;
      // open palms now and then while explaining
      if (t > this.gesture.at) { this.gesture.t0 = t; this.gesture.at = t + 9 + Math.random() * 5; }
      const k = (t - this.gesture.t0) / 3.2;
      const g = k >= 0 && k < 1 ? Math.sin(Math.PI * k) : 0;
      S.armUp += 0.4 * g; S.armBend += 0.5 * g;
    }
    if (this.mode === 'listening') { S.glow += 1.8 * e; S.headPitch += 0.04 * e; }   // the core follows your voice
    if (this.mode === 'thinking') S.curl += 0.12 * Math.sin(t * 1.6);                 // fingers move slowly
    for (const [key, value] of Object.entries(this.emotion)) S[key] = (S[key] || 0) + value;
    return S;
  }

  frame(ts) {
    const dt = Math.min(0.05, this.last ? (ts - this.last) / 1000 : 0.016);
    this.last = ts;
    this.t += dt;
    const t = this.t, cur = this.cur, rot = this.rig.rot, b = BONE;
    this.adapt(dt);

    // ease every value toward its target
    const S = this.targets(t, dt);
    for (const key of Object.keys(cur)) {
      if (S[key] === undefined) continue;
      const rate = EASE[key] || EASE.default;
      cur[key] += (S[key] - cur[key]) * (1 - Math.exp(-rate * dt));
    }

    // breathing (about 4.5 s), weight shift, head and eyes
    const breath = wob(t, 1.4);
    rot[b.chest].set(cur.lean + 0.02 * breath, 0, 0.01 * wob(t, 0.2), 'XYZ');
    rot[b.spine].set(0, 0, 0.012 * wob(t, 0.11), 'XYZ');
    rot[b.neck].set(cur.headPitch * 0.4, 0, 0, 'XYZ');
    rot[b.head].set(cur.headPitch + 0.03 * wob(t, 0.19, 3), cur.headYaw + 0.08 * wob(t, 0.13, 7), cur.headRoll + 0.02 * wob(t, 0.17, 1), 'XYZ');
    rot[b.jaw].set(cur.jaw * 0.14, 0, 0, 'XYZ');
    for (const eye of [b.eyeL, b.eyeR]) rot[eye].set(-cur.gazeY * 0.5, cur.gazeX * 0.5 + 0.04 * wob(t, 0.3), 0, 'XYZ');

    // arms hang relaxed; they rise and bend when gesturing
    for (const [side, sign] of [['L', -1], ['R', 1]]) {
      const arm = b['arm' + side], fore = b['fore' + side], hand = b['hand' + side];
      rot[arm].set(0.03 * wob(t, 0.8, sign), 0, sign * (0.13 + cur.armUp), 'XYZ');
      rot[fore].set(-cur.armBend + 0.02 * wob(t, 0.6, sign + 2), 0, 0, 'XYZ');
      rot[hand].set(0.1 + 0.03 * wob(t, 0.9, sign), 0, 0, 'XYZ');
      for (const f of FINGERS) rot[b[f + side]].set(-cur.curl * (f === 'thumb' ? 0.5 : 1), 0, 0, 'XYZ');
    }
    this.rig.update();

    // slow cinematic drift of the camera, framing the whole upper body
    this.camera.position.set(0.06 * Math.sin(t * 0.07), 1.32 + 0.02 * Math.sin(t * 0.05), 2.7 + 0.08 * Math.sin(t * 0.04));
    this.camera.lookAt(0, 1.3, 0);

    // blink every 2 to 6 seconds
    if (this.blinkT < 0 && t > this.blinkAt) this.blinkT = 0;
    let closed = 0;
    if (this.blinkT >= 0) {
      this.blinkT += dt;
      const p = this.blinkT / 0.2;
      if (p >= 1) { this.blinkT = -1; this.blinkAt = t + 2.2 + Math.random() * 3.8; }
      else closed = Math.sin(Math.PI * p);
    }

    const u = this.uniforms;
    u.uTime.value = t;
    u.uOpen.value = cur.jaw;
    u.uSpread.value = cur.spread;
    u.uPucker.value = cur.pucker;
    u.uLid.value = closed;
    u.uSmile.value = cur.smile;
    u.uBrow.value = cur.brow;
    u.uGlow.value = Math.max(0, cur.glow) * (0.85 + 0.15 * breath);
    // heartbeat: a lub and a dub each second, strongest when Marvis speaks
    const beat = t % 1, pulse = Math.exp(-((beat - 0.05) ** 2) / 0.002) + 0.6 * Math.exp(-((beat - 0.28) ** 2) / 0.003);
    u.uHeat.value = 0.3 + (this.mode === 'speaking' ? 0.3 : 0) + 1.1 * pulse;

    this.composer.render();
  }

  /* Keep 30 fps: if frames are slow, turn the bloom off first, then lower the resolution. */
  adapt(dt) {
    this.fps += (1 / Math.max(dt, 1e-3) - this.fps) * 0.1;
    if (dt > 1 / 30 + 0.003) this.slow++; else this.slow = Math.max(0, this.slow - 1);
    if (this.slow > 90 && this.bloomOn) { this.bloomOn = false; this.bloom.enabled = false; this.slow = 0; }
    else if (this.slow > 90 && this.quality > 0.6) { this.quality = 0.75; this.resize(); this.slow = 0; }
  }
}
