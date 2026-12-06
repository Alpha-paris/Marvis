/* Marvis's avatar: the glowing cybernetic woman from assets/marvis_reference.png, brought to life in a shader.
   The picture is the body. The shader moves parts of it (breathing, head sway, blinks, gaze, mouth) and adds
   the hologram finish (scanlines, flicker, bloom). Positions are in image UV (0..1, origin bottom-left),
   measured on the 1672 x 941 reference. */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const IMAGE_URL = '/assets/marvis_reference.png';
const IMAGE_ASPECT = 1672 / 941;
const EYE_L = [0.4665, 0.8087], EYE_R = [0.5323, 0.8087];
const MOUTH = [0.4993, 0.6918];
const CHEST = [0.502, 0.389], FOREHEAD = [0.4993, 0.894];
const HEAD = [0.5, 0.82], NECK = [0.5, 0.63];

const VERT = `
varying vec2 vUv;
void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

const FRAG = `
uniform sampler2D uTex;
uniform vec2 uVis;
uniform vec3 uTint;
uniform float uTime, uBreath, uSway, uBlink, uMouth, uPulse, uFlicker, uGazeX, uGazeY;
varying vec2 vUv;

float blob(vec2 p, vec2 c, vec2 r) { return 1.0 - smoothstep(0.0, 1.0, length((p - c) / r)); }

void main() {
  vec2 p = 0.5 + (vUv - 0.5) * uVis;                          // which part of the picture is on screen

  // breathing: chest and shoulders rise and widen a little
  float chest = smoothstep(0.66, 0.1, p.y);
  p.y += uBreath * 0.0035 * chest;
  p.x = 0.5 + (p.x - 0.5) * (1.0 - uBreath * 0.0025 * chest);

  // head sway: the head turns a little around the neck
  float head = blob(p, vec2(${HEAD[0]}, ${HEAD[1]}), vec2(0.16, 0.2));
  float a = uSway * 0.012 * head;
  vec2 q = p - vec2(${NECK[0]}, ${NECK[1]});
  q = vec2(cos(a) * q.x - sin(a) * q.y, sin(a) * q.x + cos(a) * q.y);
  p = mix(p, vec2(${NECK[0]}, ${NECK[1]}) + q, head);

  // eyes: the irises glance, and the lids close (blink)
  float eyes = max(blob(p, vec2(${EYE_L[0]}, ${EYE_L[1]}), vec2(0.036, 0.03)),
                   blob(p, vec2(${EYE_R[0]}, ${EYE_R[1]}), vec2(0.036, 0.03)));
  p.x += uGazeX * 0.004 * eyes;
  p.y += uGazeY * 0.003 * eyes;
  p.y = mix(p.y, ${EYE_L[1]}, uBlink * eyes);

  // mouth: the jaw drops when Marvis speaks
  float lips = blob(p, vec2(${MOUTH[0]}, ${MOUTH[1]}), vec2(0.04, 0.03));
  p.y -= uMouth * 0.02 * lips * step(p.y, ${MOUTH[1]});

  vec3 col = texture2D(uTex, p).rgb;
  float open = blob(p, vec2(${MOUTH[0]}, ${MOUTH[1]} - 0.004), vec2(0.03, 0.016));
  col = mix(col, vec3(0.03, 0.02, 0.04), uMouth * open);     // dark mouth when open

  // hologram finish: slight blue grade, moving scanlines, rare flicker, glowing cores
  float scan = 0.93 + 0.07 * sin(gl_FragCoord.y * 1.1 - uTime * 7.0);
  float flick = 1.0 - uFlicker * 0.12 * step(0.5, fract(sin(floor(uTime * 24.0)) * 43758.5));
  col *= uTint * scan * flick;
  vec2 dc = p - vec2(${CHEST[0]}, ${CHEST[1]});
  vec2 df = p - vec2(${FOREHEAD[0]}, ${FOREHEAD[1]});
  col += vec3(0.35, 0.85, 1.0) * exp(-dot(dc, dc) / 0.0006) * (0.7 + uPulse);
  col += vec3(0.35, 0.85, 1.0) * exp(-dot(df, df) / 0.0004) * (0.5 + uPulse * 0.6);
  gl_FragColor = vec4(col, 1.0);
}`;

/* Hologram colour per state (the picture is tinted, not repainted). */
const TINT = {
  idle: [0.85, 0.95, 1.10], listening: [0.90, 1.00, 1.15], thinking: [1.00, 0.92, 1.15],
  speaking: [1.00, 0.97, 1.10], error: [1.10, 0.80, 0.90],
};

/* Smooth, never-repeating motion: sines with different speeds (no metronome). */
const wob = (t, speed, phase = 0) => Math.sin(t * speed + phase) * 0.6 + Math.sin(t * speed * 2.13 + phase * 1.7 + 1.3) * 0.4;

export class Avatar {
  constructor(canvas) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'low-power' });
    this.renderer.setClearColor(0x000000, 1);
    this.mode = 'idle';
    this.t = 0; this.last = 0; this.raf = 0;
    this.quality = 1; this.bloomOn = true; this.slow = 0; this.fps = 60;
    this.visible = false; this.mouth = 0; this.blinkAt = 2 + Math.random() * 2; this.blinkT = -1;
    this.gaze = [0, 0]; this.gazeTarget = [0, 0]; this.nextGlance = 1.5;

    this.uniforms = {
      uTex: { value: null }, uVis: { value: new THREE.Vector2(1, 1) },
      uTint: { value: new THREE.Vector3(...TINT.idle) },
      uTime: { value: 0 }, uBreath: { value: 0 }, uSway: { value: 0 }, uBlink: { value: 0 },
      uMouth: { value: 0 }, uPulse: { value: 0 }, uFlicker: { value: 0 },
      uGazeX: { value: 0 }, uGazeY: { value: 0 },
    };
    this.material = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: this.uniforms });

    // the picture is drawn full-window with an orthographic camera
    this.camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.scene = new THREE.Scene();
    this.scene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.material));
    this.buildMotes();

    // loads the picture; the avatar only starts when it is ready
    this.ready = new Promise((resolve, reject) => {
      new THREE.TextureLoader().load(IMAGE_URL, texture => {
        texture.colorSpace = THREE.SRGBColorSpace;
        this.uniforms.uTex.value = texture;
        resolve(this);
      }, undefined, () => reject(new Error('avatar picture did not load')));
    });

    // bloom makes the bright lines and cores glow
    const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });
    this.composer = new EffectComposer(this.renderer, target);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.3, 0.25, 0.75);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());

    this.resize();
    new ResizeObserver(() => this.resize()).observe(canvas);
    // Stop completely when the avatar is off screen or the window is hidden.
    new IntersectionObserver(([entry]) => { this.visible = entry.isIntersecting; this.wake(); }).observe(canvas);
    document.addEventListener('visibilitychange', () => this.wake());
  }

  /* Floating motes in front of the picture, drifting slowly upward. */
  buildMotes() {
    const count = 60;
    this.moteSeed = Array.from({ length: count }, () => ({ x: Math.random() * 2 - 1, y: Math.random() * 2 - 1, s: Math.random() }));
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(count * 3), 3));
    this.motePoints = new THREE.Points(geo, new THREE.PointsMaterial({
      color: 0x9ff0ff, size: 2.5, sizeAttenuation: false, transparent: true, opacity: 0.6,
      blending: THREE.AdditiveBlending, depthWrite: false,
    }));
    this.scene.add(this.motePoints);
  }

  setMode(mode) { this.mode = TINT[mode] ? mode : 'idle'; }

  /* The picture fills the window without stretching: the sides or top are cropped to fit. */
  resize() {
    const { width, height } = this.canvas.getBoundingClientRect();
    if (!width || !height) return;
    const pixelRatio = Math.min(2, window.devicePixelRatio || 1) * this.quality;   // capped at 2
    this.renderer.setPixelRatio(pixelRatio);
    this.renderer.setSize(width, height, false);
    this.composer.setPixelRatio(pixelRatio);
    this.composer.setSize(width, height);
    const aspect = width / height;
    this.uniforms.uVis.value.set(Math.min(1, aspect / IMAGE_ASPECT), Math.min(1, IMAGE_ASPECT / aspect));
  }

  running() { return this.visible && !document.hidden && Boolean(this.uniforms.uTex.value); }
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
    const t = this.t, u = this.uniforms;
    this.adapt(dt);

    // breathing (about 4.5 s), with a slower sway layered on top
    const b = wob(t, 1.4);
    u.uBreath.value = b;
    u.uPulse.value = 0.5 + 0.5 * b;                             // the cores brighten with the breath
    u.uSway.value = wob(t, 0.19, 3);                            // head turns slowly

    // eyes glance to a new spot every few seconds
    if (t > this.nextGlance) {
      this.gazeTarget = [(Math.random() - 0.5) * 1.2, (Math.random() - 0.5) * 0.6];
      this.nextGlance = t + 2 + Math.random() * 3.5;
    }
    this.gaze = this.gaze.map((g, i) => g + (this.gazeTarget[i] - g) * Math.min(1, dt * 3));
    u.uGazeX.value = this.gaze[0];
    u.uGazeY.value = this.gaze[1];

    // blink every 2 to 6 seconds
    if (this.blinkT < 0 && t > this.blinkAt) this.blinkT = 0;
    let closed = 0;
    if (this.blinkT >= 0) {
      this.blinkT += dt;
      const p = this.blinkT / 0.2;
      if (p >= 1) { this.blinkT = -1; this.blinkAt = t + 2.2 + Math.random() * 3.8; }
      else closed = Math.sin(Math.PI * p);
    }
    u.uBlink.value = closed;

    // mouth: 0 for now; step 3 drives it from the voice
    u.uMouth.value += (this.mouth - u.uMouth.value) * Math.min(1, dt * 25);

    // colour blends smoothly to the state (no snapping)
    const tint = TINT[this.mode], k = Math.min(1, dt * 2.5);
    u.uTint.value.lerp(this.tintVec(tint), k);
    u.uFlicker.value = this.mode === 'idle' ? 0.2 : 0.6;

    // motes drift upward
    const pos = this.motePoints.geometry.attributes.position;
    this.moteSeed.forEach((m, i) => {
      m.y += dt * (0.01 + m.s * 0.02);
      if (m.y > 1) { m.y = -1; m.x = Math.random() * 2 - 1; }
      pos.setXYZ(i, m.x + 0.01 * Math.sin(t + m.s * 9), m.y, 0);
    });
    pos.needsUpdate = true;

    this.composer.render();
  }

  tintVec(rgb) {
    this.tmp ||= new THREE.Vector3();
    return this.tmp.set(rgb[0], rgb[1], rgb[2]);
  }

  /* Keep 30 fps: if frames are slow, turn the bloom off first, then lower the resolution. */
  adapt(dt) {
    this.fps += (1 / Math.max(dt, 1e-3) - this.fps) * 0.1;
    if (dt > 1 / 30 + 0.003) this.slow++; else this.slow = Math.max(0, this.slow - 1);
    if (this.slow > 90 && this.bloomOn) { this.bloomOn = false; this.bloom.enabled = false; this.slow = 0; }
    else if (this.slow > 90 && this.quality > 0.6) { this.quality = 0.75; this.resize(); this.slow = 0; }
  }
}
