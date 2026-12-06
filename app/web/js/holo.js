/* Marvis "Assembling" hologram — a head and shoulders made of flowing light, built from nothing.
   A glowing orb waits at the bottom. Tap it: a stream of particles sweeps up and assembles the figure
   (contour lines on the head, field lines on the shoulders, an orange core in the face, orange veins in the neck),
   with "ASSEMBLING… n%" while it builds. When Marvis talks, waves run through the head and the core.
   No images, no models: every particle is placed by code. Works offline, one draw call. */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const KIND = { HEAD: 0, OUTLINE: 1, BODY: 2, CORE: 3, VEIN: 4, DUST: 5, ORB: 6, BASE: 7, HALO: 8, HUD: 9 };
const ORB = [0.0, -1.14];
const WAVE_Y = 0.12;                 // the voice ring sits in the middle of the screen
const BUILD_SECONDS = 4.7;            // how long the assembly takes
const SLEEP_AFTER = 180;              // seconds of quiet before he dissolves back into the orb

const clamp01 = v => Math.max(0, Math.min(1, v));
const ease = (c, t, dt, k) => c + (t - c) * Math.min(1, dt * k);

/* ------------------------------------------------------------------ the shape: an anatomical humanoid, in 3D
   Units: the figure is ~2.2 tall, y up, z toward you. Profiles are [y, value] pairs, smoothly interpolated. */
const KIND_EYE = 10, KIND_PANEL = 11;
const EYE = { cx: 0.15, cy: 0.612, hw: 0.08, rb: 0.048, iris: 0.0245, pupil0: 0.009 };
const MOUTH = { w: 0.105, y: 0.305 };
const PIVOT = [0, 0.12, -0.06];      // the head turns around the top of the neck
const HEAD_SCALE = 0.88;             // head size relative to the body
function prof(table, y) {
  if (y >= table[0][0]) return table[0][1];
  for (let i = 1; i < table.length; i++) {
    if (y >= table[i][0]) {
      const [y0, v0] = table[i - 1], [y1, v1] = table[i];
      const t = (y0 - y) / (y0 - y1), k = t * t * (3 - 2 * t);
      return v0 + (v1 - v0) * k;
    }
  }
  return table[table.length - 1][1];
}
const se = (v, n) => Math.sign(v) * Math.pow(Math.abs(v), 2 / n);          // superellipse shaping
const g2 = (x, y, cx, cy, sx, sy) => Math.exp(-((x - cx) ** 2) / (sx * sx) - ((y - cy) ** 2) / (sy * sy));

// head, seen from the front (half-width) and from the side (face depth, back-of-skull depth)
const HEAD_TOP = 1.06, HEAD_BOTTOM = 0.1;
const HEAD_W  = [[1.06, 0.0], [1.0, 0.18], [0.93, 0.28], [0.82, 0.335], [0.72, 0.345], [0.64, 0.35], [0.54, 0.368], [0.46, 0.36], [0.38, 0.335], [0.3, 0.295], [0.22, 0.215], [0.15, 0.135], [0.115, 0.095], [0.1, 0.06]];
const HEAD_ZF = [[1.06, 0.0], [1.0, 0.16], [0.9, 0.33], [0.78, 0.4], [0.68, 0.42], [0.58, 0.39], [0.46, 0.42], [0.34, 0.41], [0.24, 0.38], [0.15, 0.33], [0.1, 0.25]];
const HEAD_ZB = [[1.06, 0.0], [1.0, -0.2], [0.9, -0.37], [0.76, -0.43], [0.62, -0.43], [0.5, -0.38], [0.4, -0.29], [0.3, -0.19], [0.2, -0.12], [0.1, -0.08]];
const HEAD_N = 2.75;
function faceRelief(x, y) {
  const nose = 0.135 * g2(x, y, 0, 0.47, 0.036, 0.1) * (y < 0.56 ? 1 : Math.exp(-(((y - 0.56) / 0.06) ** 2)))
             + 0.025 * g2(x, y, 0, 0.41, 0.05, 0.025);
  const brow = 0.035 * (g2(x, y, -0.15, 0.685, 0.1, 0.025) + g2(x, y, 0.15, 0.685, 0.1, 0.025));
  const eyes = -0.05 * (g2(x, y, -0.15, 0.612, 0.07, 0.04) + g2(x, y, 0.15, 0.612, 0.07, 0.04));
  const lips = 0.026 * g2(x, y, 0, 0.318, 0.095, 0.022) + 0.02 * g2(x, y, 0, 0.278, 0.08, 0.02);
  const chin = 0.04 * g2(x, y, 0, 0.165, 0.065, 0.045);
  const cheek = 0.034 * (g2(x, y, -0.235, 0.5, 0.075, 0.04) + g2(x, y, 0.235, 0.5, 0.075, 0.04))      // high, defined cheekbones
              - 0.022 * (g2(x, y, -0.21, 0.37, 0.06, 0.05) + g2(x, y, 0.21, 0.37, 0.06, 0.05))     // the hollow under them
              - 0.014 * (g2(x, y, -0.32, 0.7, 0.05, 0.07) + g2(x, y, 0.32, 0.7, 0.05, 0.07));      // soft temples
  const jaw = 0.016 * (g2(x, y, -0.25, 0.27, 0.05, 0.07) + g2(x, y, 0.25, 0.27, 0.05, 0.07));      // the jaw angle reads
  return nose + brow + eyes + lips + chin + cheek + jaw;
}
function headFrontZ(x, y) {
  const w = prof(HEAD_W, y), zf = prof(HEAD_ZF, y);
  if (w <= 0) return zf;
  const u = Math.min(1, Math.abs(x) / w);
  return zf * Math.pow(Math.max(0, 1 - Math.pow(u, HEAD_N)), 1 / HEAD_N) + faceRelief(x, y);
}

// neck: an elliptic column a little behind the face
const NECK = { top: 0.26, bottom: -0.12, cz: -0.06, rx: 0.16, rz: 0.145 };
// torso, seen from the front (half-width) and the side (chest depth, back depth)
const TORSO_TOP = -0.08, TORSO_BOTTOM = -1.06;
const TORSO_W  = [[-0.08, 0.17], [-0.14, 0.28], [-0.21, 0.38], [-0.28, 0.45], [-0.38, 0.5], [-0.5, 0.52], [-0.64, 0.5], [-0.8, 0.47], [-1.06, 0.44]];
const TORSO_ZF = [[-0.08, 0.1], [-0.22, 0.18], [-0.4, 0.26], [-0.55, 0.29], [-0.7, 0.28], [-0.85, 0.26], [-1.06, 0.24]];
const TORSO_ZB = [[-0.08, -0.16], [-0.3, -0.24], [-0.5, -0.27], [-1.06, -0.24]];
const TORSO_N = 2.6;
function chestRelief(x, y) {
  const pecs = 0.05 * (g2(x, y, -0.22, -0.56, 0.17, 0.1) + g2(x, y, 0.22, -0.56, 0.17, 0.1));
  const sternum = -0.018 * g2(x, y, 0, -0.6, 0.03, 0.3);
  const notch = -0.03 * g2(x, y, 0, -0.18, 0.05, 0.04);
  return pecs + sternum + notch;
}
function torsoFrontZ(x, y) {
  const w = prof(TORSO_W, y), zf = prof(TORSO_ZF, y);
  const u = Math.min(1, Math.abs(x) / w);
  return zf * Math.pow(Math.max(0, 1 - Math.pow(u, TORSO_N)), 1 / TORSO_N) + chestRelief(x, y);
}
function neckFrontZ(x, y) {
  const u = Math.min(1, Math.abs(x) / NECK.rx);
  return NECK.cz + NECK.rz * Math.sqrt(Math.max(0, 1 - u * u)) + 0.022 * g2(x, y, 0, 0.0, 0.035, 0.04);   // Adam's apple
}
const frontZ = (x, y) => (y > TORSO_TOP ? neckFrontZ(x, y) : torsoFrontZ(x, y));
// arms: deltoid cap and upper arm, along an axis from the shoulder joint downward
const ARM = { j: [0.58, -0.47, -0.03], e: [0.7, -1.32, -0.06], r: 0.19 };

const EYE_Z = [-1, 1].map(sx => headFrontZ(sx * EYE.cx, EYE.cy) + 0.008 - EYE.rb);
function rng(seed) { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
const norm3 = (x, y, z) => { const l = Math.hypot(x, y, z) || 1; return [x / l, y / l, z / l]; };

function buildFigure() {
  const R = rng(7);
  const P = [];   // [x, y, z, nx, ny, nz, kind, line, rnd, size, r, g, b, head]
  const blue = [0.35, 0.75, 1.0], ice = [0.5, 0.88, 1.0], white = [0.8, 0.95, 1.0], orange = [1.0, 0.55, 0.15], gold = [1.0, 0.78, 0.4];
  const push = (x, y, z, n, kind, line, size, c, head, param = 0) => P.push([x, y, z, n[0], n[1], n[2], kind, line, R(), size, ...c, head, param]);
  const path = (pts, count, fn) => {                    // even points along a polyline
    const segs = []; let total = 0;
    for (let i = 1; i < pts.length; i++) { const l = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]); segs.push(l); total += l; }
    for (let k = 0; k < count; k++) {
      let d = (k + R() * 0.5) / count * total, i = 0;
      while (i < segs.length - 1 && d > segs[i]) { d -= segs[i]; i++; }
      const t = segs[i] ? d / segs[i] : 0;
      fn(pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t);
    }
  };

  // ---------------- head: contour rings all the way round, superellipse cross-sections, face relief on the front
  let line = 0;
  for (let y = HEAD_TOP - 0.012; y > HEAD_BOTTOM; y -= 0.0215, line++) {
    const w = prof(HEAD_W, y), zf = prof(HEAD_ZF, y), zb = prof(HEAD_ZB, y);
    if (w <= 0.01) continue;
    const n = Math.floor((2 * w + zf - zb) * 640);
    for (let i = 0; i < n; i++) {
      const phi = ((i + R()) / n * 2 - 1) * Math.PI, c = Math.cos(phi), sn = Math.sin(phi);
      if (c < -0.2 && R() < 0.55) continue;                         // thinner at the back
      const x = w * se(sn, HEAD_N);
      let z = (c >= 0 ? zf : -zb) * se(c, HEAD_N);
      if (c > 0) z += faceRelief(x, y) * Math.pow(c, 1.5);
      const d = c >= 0 ? zf : -zb;
      push(x, y, z, norm3(x / (w * w), (y - 0.6) * 1.2, z / (d * d)), KIND.HEAD, line, 0.85 + 0.3 * R(), blue, 1);
    }
  }
  // ---------------- the face, drawn like a human: eyes, brows, nose, lips, ears (all on the head surface)
  const onFace = (x, y, lift = 0.008) => headFrontZ(x, y) + lift;
  const curve = (fn, count, cb) => { for (let k = 0; k < count; k++) { const t = (k + R() * 0.6) / count; const [x, y] = fn(t); cb(x, y, t); } };
  const rose = [0.95, 0.72, 0.68], soft = [0.55, 0.85, 1.0];
  for (const sx of [-1, 1]) {
    const cx = sx * 0.15, cy = 0.612;
    // ================= EYE =================
    // lid shape: almond, inner corner (t=0, by the nose) lower and rounder, outer corner (t=1) a little higher
    const lid = (t, up) => {
      const x = cx + sx * (-EYE.hw + 2 * EYE.hw * t);
      const bump = Math.pow(Math.sin(Math.PI * t), up ? 0.85 : 1.1);
      const skew = up ? 0.006 * (t - 0.35) : 0.004 * t;
      return [x, cy + (up ? 0.03 : -0.019) * bump + skew];
    };
    const E = [cx, cy, headFrontZ(cx, cy) + 0.008 - EYE.rb];          // centre of the eyeball, inside the socket
    const sphereZ = (x, y) => E[2] + Math.sqrt(Math.max(0, EYE.rb * EYE.rb - (x - E[0]) ** 2 - (y - E[1]) ** 2));
    // upper lid margin (two rows, it is thicker), lower lid margin, the wet line just inside the lower lid
    for (const row of [0, 1]) curve(t => { const [x, y] = lid(t, true); return [x, y + row * 0.0022]; }, 190,
      (x, y) => push(x, y, onFace(x, y, 0.012), [0, 0, 1], KIND_EYE, 0, 0.8 - row * 0.15, soft, 1));
    curve(t => lid(t, false), 140, (x, y) => push(x, y, onFace(x, y, 0.01), [0, 0, 1], KIND_EYE, 1, 0.7, soft, 1));
    curve(t => { const [x, y] = lid(t, false); return [x, y + 0.0028 * Math.sin(Math.PI * t)]; }, 90,
      (x, y) => push(x, y, onFace(x, y, 0.011), [0, 0, 1], KIND_EYE, 28, 0.55, [0.75, 0.9, 1.0], 1));
    // the fold of the upper lid
    curve(t => { const [x, y] = lid(t, true); return [x, y + 0.016 + 0.004 * Math.sin(Math.PI * t)]; }, 120,
      (x, y) => push(x, y, onFace(x, y, 0.008), [0, 0, 1], KIND_EYE, 3, 0.6, blue, 1));
    // eyelashes: curved strokes, longer and curling up toward the outer corner; short ones on the lower lid
    for (let k = 0; k < 46; k++) {
      const t = 0.06 + 0.92 * (k + R() * 0.5) / 46;
      const [bx, by] = lid(t, true);
      const len = 0.007 + 0.011 * Math.pow(t, 1.3) + R() * 0.003;
      const out = sx * (0.25 + 0.75 * t);                               // lashes fan outward
      for (let j = 1; j <= 6; j++) {
        const u = j / 6;
        const x = bx + out * len * u * 0.55, y = by + 0.002 + len * (u * 0.85 + 0.25 * u * u);   // curl upward
        push(x, y, onFace(bx, by, 0.016 + 0.006 * u), [0, 0, 1], KIND_EYE, 25, 0.5 + 0.25 * (1 - u), soft, 1);
      }
    }
    for (let k = 0; k < 26; k++) {
      const t = 0.15 + 0.8 * (k + R() * 0.5) / 26;
      const [bx, by] = lid(t, false);
      const len = 0.004 + 0.004 * t;
      for (let j = 1; j <= 3; j++) {
        const u = j / 3;
        push(bx + sx * len * u * 0.4, by - len * u, onFace(bx, by, 0.012), [0, 0, 1], KIND_EYE, 26, 0.45, blue, 1);
      }
    }
    // the small pink corner by the nose (caruncle)
    for (let i = 0; i < 45; i++) {
      const a = R() * Math.PI * 2, r = Math.sqrt(R()) * 0.006;
      const x = cx - sx * (EYE.hw - 0.008) + Math.cos(a) * r, y = cy - 0.002 + Math.sin(a) * r * 0.7;
      push(x, y, onFace(x, y, 0.009), [0, 0, 1], KIND_EYE, 27, 0.6, [1.0, 0.68, 0.7], 1);
    }
    // the eyeball: white of the eye (only seen between the lids), on a real sphere
    for (let i = 0; i < 520; i++) {
      const x = cx + (R() * 2 - 1) * EYE.hw * 1.05, y = cy + (R() * 2 - 1) * 0.03;
      if (Math.hypot(x - cx, y - cy) < EYE.iris + 0.002) continue;
      push(x, y, sphereZ(x, y), [0, 0, 1], KIND_EYE, 20, 0.6, [0.78, 0.88, 1.0], 1);
    }
    // iris: radial fibres from the pupil to the edge; a bright inner ring with gold flecks, a dark outer ring
    const irisZ = E[2] + Math.sqrt(EYE.rb * EYE.rb - EYE.iris * EYE.iris) + 0.0015;
    for (let f = 0; f < 110; f++) {
      const a = (f + R() * 0.6) / 110 * Math.PI * 2, wav = (R() - 0.5) * 0.25;
      for (let j = 0; j < 12; j++) {
        const u = (j + R() * 0.6) / 12;
        const r = EYE.pupil0 + (EYE.iris - EYE.pupil0) * u;
        const aa = a + wav * Math.sin(u * Math.PI * 2);
        const gold = u < 0.35 && R() < 0.45;
        const c = gold ? [1.0, 0.8, 0.45] : (u > 0.8 ? [0.3, 0.6, 0.95] : [0.45, 0.85, 1.0]);
        push(cx + Math.cos(aa) * r, cy + Math.sin(aa) * r, irisZ + 0.0015 * (1 - u), [0, 0, 1], KIND_EYE, 21, 0.5 + 0.3 * (u < 0.35 ? 1 : 0), c, 1);
      }
    }
    for (let i = 0; i < 160; i++) {                                     // collarette: the bright ring around the pupil
      const a = R() * Math.PI * 2, r = EYE.pupil0 + (EYE.iris - EYE.pupil0) * (0.32 + (R() - 0.5) * 0.06);
      push(cx + Math.cos(a) * r, cy + Math.sin(a) * r, irisZ + 0.001, [0, 0, 1], KIND_EYE, 21, 0.65, [0.8, 0.95, 1.0], 1);
    }
    for (let i = 0; i < 180; i++) {                                     // limbus: the defined dark-blue edge of the iris
      const a = R() * Math.PI * 2, r = EYE.iris + (R() - 0.5) * 0.0018;
      push(cx + Math.cos(a) * r, cy + Math.sin(a) * r, irisZ - 0.0005, [0, 0, 1], KIND_EYE, 23, 0.65, [0.25, 0.5, 0.95], 1);
    }
    for (let i = 0; i < 90; i++) {                                      // pupil edge: a crisp ring (the pupil itself stays dark)
      const a = (i + R() * 0.5) / 90 * Math.PI * 2;
      push(cx + Math.cos(a) * EYE.pupil0, cy + Math.sin(a) * EYE.pupil0, irisZ + 0.002, [0, 0, 1], KIND_EYE, 22, 0.55, [0.6, 0.85, 1.0], 1);
    }
    // catchlight: the reflection of a window on the cornea (it stays put while the eye moves)
    for (let i = 0; i < 30; i++) {
      const x = cx - 0.008 + (R() - 0.5) * 0.006, y = cy + 0.009 + (R() - 0.5) * 0.004;
      push(x, y, E[2] + EYE.rb + 0.004, [0, 0, 1], KIND_EYE, 24, 0.9, white, 1);
    }
    for (let i = 0; i < 6; i++) push(cx + 0.009 + (R() - 0.5) * 0.002, cy - 0.006, E[2] + EYE.rb + 0.004, [0, 0, 1], KIND_EYE, 24, 0.6, white, 1);
    // eyebrow: thicker at the inner end, arching over the outer third (it moves with expressions)
    for (let row = 0; row < 4; row++) curve(t => {
      const x = cx + sx * (-0.095 + 0.19 * t);
      const y = cy + 0.07 + 0.022 * Math.sin(Math.PI * Math.min(1, t * 1.35)) - 0.012 * t * t + (row - 1.5) * 0.0045 * (1.1 - t);
      return [x, y];
    }, 70, (x, y, t) => { if (row === 3 && t > 0.7) return; push(x, y, onFace(x, y, 0.01), [0, 0, 1], KIND_PANEL, 9, 0.6, soft, 1); });
    // nose: the side of the bridge, the wing around the nostril, the nostril
    curve(t => [sx * (0.03 + 0.014 * t), 0.6 - 0.15 * t], 90, (x, y) => push(x, y, onFace(x, y, 0.006), [sx * 0.4, 0, 1], KIND_PANEL, 6, 0.55, blue, 1));
    curve(t => { const a = Math.PI * (0.15 + 1.0 * t); return [sx * (0.034 + 0.03 * Math.sin(a)), 0.425 + 0.024 * Math.cos(a)]; }, 90,
      (x, y) => push(x, y, onFace(x, y, 0.008), [sx * 0.6, 0, 1], KIND_PANEL, 6, 0.65, soft, 1));
    curve(t => { const a = Math.PI * t; return [sx * (0.022 + 0.01 * Math.cos(a)), 0.406 + 0.005 * Math.sin(a)]; }, 30,
      (x, y) => push(x, y, onFace(x, y, 0.006), [0, -0.4, 1], KIND_PANEL, 6, 0.6, blue, 1));
    // philtrum: two soft lines from the nose to the lip
    curve(t => [sx * (0.011 + 0.004 * t), 0.392 - 0.06 * t], 30, (x, y) => push(x, y, onFace(x, y, 0.006), [0, 0, 1], KIND_PANEL, 6, 0.5, blue, 1));
    // ear: helix (the outer C), antihelix, lobe — on the side of the head
    const ex = sx * (prof(HEAD_W, 0.55) + 0.006), ey = 0.545, ez = -0.05;
    curve(t => { const a = -1.1 + 4.3 * t; return [ey + 0.088 * Math.cos(a * 0.9) , ez + 0.05 * Math.sin(a)]; }, 220,
      (y, z) => push(ex + sx * 0.012 * Math.max(0, Math.sin(y * 40)), y, z, [sx, 0, 0], KIND_PANEL, 6, 0.75, soft, 1));
    curve(t => { const a = -0.6 + 3.2 * t; return [ey + 0.05 * Math.cos(a), ez - 0.005 + 0.028 * Math.sin(a)]; }, 110,
      (y, z) => push(ex - sx * 0.004, y, z, [sx, 0, 0], KIND_PANEL, 6, 0.6, blue, 1));
  }
  // jawline and cheekbones: fine lines that make the face read sharp
  for (const sx of [-1, 1]) {
    curve(t => { const y = 0.44 - 0.33 * t; const w = prof(HEAD_W, y); return [sx * w * (0.93 - 0.08 * t), y]; }, 260,
      (x, y) => push(x, y, headFrontZ(x * 0.97, y) + 0.004, norm3(sx * 0.7, -0.3, 0.6), KIND_PANEL, 6, 0.6, soft, 1));
    curve(t => [sx * (0.17 + 0.16 * t), 0.505 + 0.03 * Math.sin(Math.PI * t * 0.8)], 110,
      (x, y) => push(x, y, onFace(x, y, 0.006), [sx * 0.4, 0, 1], KIND_PANEL, 6, 0.5, blue, 1));
  }
  // nose tip and the curve under it
  curve(t => { const a = Math.PI * (0.1 + 0.8 * t); return [0.03 * Math.cos(a), 0.445 + 0.018 * Math.sin(a)]; }, 60,
    (x, y) => push(x, y, onFace(x, y, 0.008), [0, 0, 1], KIND_PANEL, 6, 0.65, soft, 1));
  // ================= MOUTH: outer and inner lip contours, lip fill, teeth, tongue =================
  // Each part has its own id so the shader can shape the mouth for every sound (visemes).
  // aParam carries, for fill points, how far they sit from the inner edge (0) to the outer edge (1).
  const W = MOUTH.w, MY = MOUTH.y;
  const upperTop = t => { const x = (t * 2 - 1) * W, u = Math.abs(x) / W; return [x, MY + 0.027 * Math.pow(1 - u, 0.7) - 0.006 * Math.exp(-((x / 0.012) ** 2)) + 0.004 * Math.exp(-(((u - 0.3) / 0.15) ** 2))]; };
  const lipLine = t => { const x = (t * 2 - 1) * W; return [x, MY - 0.003 * (1 - (x / W) ** 2) + 0.004 * Math.exp(-((x / 0.015) ** 2))]; };
  const lowerBot = t => { const x = (t * 2 - 1) * W * 0.94, u = Math.abs(x) / W; return [x, MY - 0.036 * Math.pow(1 - u * u, 0.8)]; };
  const mpush = (x, y, lift, id, size, c, param = 0) => push(x, y, onFace(x, y, lift), [0, 0, 1], KIND_PANEL, id, size, c, 1, param);
  curve(upperTop, 170, (x, y) => mpush(x, y, 0.01, 30, 0.75, rose, 1));                     // upper lip, outer edge
  curve(lipLine, 150, (x, y) => mpush(x, y + 0.001, 0.012, 31, 0.85, white, 0));            // upper lip, inner edge
  curve(lipLine, 150, (x, y) => mpush(x, y - 0.001, 0.012, 32, 0.85, white, 0));            // lower lip, inner edge
  curve(lowerBot, 160, (x, y) => mpush(x, y, 0.01, 33, 0.7, rose, 1));                      // lower lip, outer edge
  for (let i = 0; i < 360; i++) {                                     // a soft fill inside each lip
    const t = R(), upper = R() < 0.45;
    const [x, y0] = lipLine(t), [, y1] = upper ? upperTop(t) : lowerBot(t);
    const f = 0.15 + 0.75 * R();
    mpush(x, y0 + (y1 - y0) * f, 0.009, upper ? 34 : 35, 0.55, rose, f);
  }
  for (const sx of [-1, 1]) for (let i = 0; i < 26; i++) {           // the corners of the mouth
    const a = R() * Math.PI * 2, r = Math.sqrt(R()) * 0.005;
    mpush(sx * (W - 0.002) + Math.cos(a) * r, MY + 0.001 + Math.sin(a) * r * 0.7, 0.008, 39, 0.6, rose, 0);
  }
  // teeth: an upper and a lower row just behind the lips (seen only when the mouth opens)
  for (const [id, y0] of [[36, MY + 0.003], [37, MY - 0.004]]) for (let k = 0; k < 14; k++) {
    const tx = (k - 6.5) / 6.5 * W * 0.62, tw = W * 0.62 / 6.5 * 0.42;
    const curveY = -0.004 * (tx / (W * 0.62)) ** 2 * (id === 36 ? 1 : -1);
    for (let i = 0; i < 26; i++) {
      const x = tx + (R() - 0.5) * 2 * tw, h = (id === 36 ? -1 : 1) * R() * 0.009;
      const edge = Math.abs(h) > 0.0075 ? 1.3 : 1;                     // brighter biting edge
      push(x, y0 + curveY + h, onFace(tx, MY, -0.012) - 0.004 * (tx / W) ** 2, [0, 0, 1], KIND_PANEL, id, 0.6 * edge, [0.85, 0.95, 1.0], 1, 0);
    }
  }
  // tongue: a soft oval inside the mouth (its tip can rise or come forward)
  for (let i = 0; i < 220; i++) {
    const a = R() * Math.PI * 2, r = Math.sqrt(R());
    const x = Math.cos(a) * r * W * 0.5, y = MY - 0.012 + Math.sin(a) * r * 0.008;
    push(x, y, onFace(0, MY, -0.022) + (1 - r) * 0.008, [0, 0, 1], KIND_PANEL, 38, 0.6, [1.0, 0.62, 0.62], 1, Math.max(0, Math.sin(a)) * r);
  }
  // ---------------- neck: segmented rings, tendons from behind the ears to the collarbones
  line = 0;
  for (let y = NECK.top; y > NECK.bottom; y -= 0.028, line++) {
    const n = 360, hw = Math.max(0, Math.min(1, (y - NECK.bottom) / (NECK.top - NECK.bottom)));
    for (let i = 0; i < n; i++) {
      const a = (i + R()) / n * Math.PI * 2, c = Math.cos(a);
      if (c < -0.2 && R() < 0.5) continue;
      const x = NECK.rx * Math.sin(a);
      const z = NECK.cz + NECK.rz * c + (c > 0 ? 0.022 * g2(x, y, 0, 0.0, 0.035, 0.04) : 0);
      push(x, y, z, norm3(Math.sin(a), 0, c), KIND.BODY, line, 0.85, blue, hw * hw);
    }
  }
  for (const sx of [-1, 1]) path([[0.14, 0.22], [0.1, 0.06], [0.06, -0.08], [0.035, -0.17]].map(([x, y]) => [sx * x, y]), 260, (x, y) => {
    const z = y > -0.12 ? neckFrontZ(x * 0.9, y) - 0.01 : torsoFrontZ(x, y);
    push(x, y, z + 0.006, norm3(sx * 0.5, 0, 1), KIND_PANEL, 2, 0.7, blue, Math.max(0, (y + 0.16) / 0.42));
  });
  // ---------------- torso: straight lines from the neck down, following the 3D surface (front, and a lighter back)
  const torsoTop = ax => {                                            // where a vertical line at |x| meets the top of the torso
    if (ax < prof(TORSO_W, TORSO_TOP)) return TORSO_TOP;
    let lo = TORSO_BOTTOM, hi = TORSO_TOP;
    for (let k = 0; k < 22; k++) { const m = (lo + hi) / 2; if (prof(TORSO_W, m) > ax) lo = m; else hi = m; }
    return lo;
  };
  line = 200;
  for (let x = -0.55; x <= 0.5501; x += 0.022, line++) {
    const yTop = torsoTop(Math.abs(x));
    for (let y = yTop; y > TORSO_BOTTOM; y -= 0.0042) {
      const w = prof(TORSO_W, y), u = x / w;
      if (Math.abs(u) > 0.995) continue;
      const k = Math.pow(Math.max(0, 1 - Math.pow(Math.abs(u), TORSO_N)), 1 / TORSO_N);
      const nn = norm3(Math.sign(u) * Math.pow(Math.abs(u), TORSO_N - 1) / w, 0.1, k / Math.max(0.05, prof(TORSO_ZF, y)));
      const param = yTop - y;
      push(x + (R() - 0.5) * 0.0015, y, torsoFrontZ(x, y), nn, KIND.BODY, line, 0.78 + 0.2 * R(), blue, 0, param);
      if (R() < 0.3) push(x, y, prof(TORSO_ZB, y) * k, [nn[0], nn[1], -nn[2]], KIND.BODY, line + 100, 0.7, blue, 0, param);
    }
  }
  // ---------------- arms: straight lines down the arm (meridians), gathering over the round shoulder cap
  for (const sx of [-1, 1]) {
    const J = [sx * ARM.j[0], ARM.j[1], ARM.j[2]], E = [sx * ARM.e[0], ARM.e[1], ARM.e[2]];
    const L = Math.hypot(E[0] - J[0], E[1] - J[1], E[2] - J[2]);
    const dir = [(E[0] - J[0]) / L, (E[1] - J[1]) / L, (E[2] - J[2]) / L];
    let e1 = norm3(-dir[1], dir[0], 0); if (e1[0] * sx < 0) e1 = e1.map(v => -v);
    const e2 = [dir[1] * e1[2] - dir[2] * e1[1], dir[2] * e1[0] - dir[0] * e1[2], dir[0] * e1[1] - dir[1] * e1[0]];
    const radAt = sAx => sAx < 0 ? ARM.r * Math.sqrt(Math.max(0, 1 - (sAx / ARM.r) ** 2))
      : ARM.r * (1 - 0.12 * Math.sin(Math.min(1, sAx / 0.2) * Math.PI / 2)) - 0.05 * Math.min(1, Math.max(0, (sAx - 0.2) / 0.5))
        + 0.014 * Math.exp(-(((sAx - 0.55) / 0.12) ** 2)) - 0.02 * Math.min(1, Math.max(0, (sAx - 0.7) / 0.3));
    const M = 34;
    for (let m = 0; m < M; m++) {
      const a = (m + 0.5) / M * Math.PI * 2, ca = Math.cos(a), sa = Math.sin(a);
      const nn = [e1[0] * ca + e2[0] * sa, e1[1] * ca + e2[1] * sa, e1[2] * ca + e2[2] * sa];
      const back = nn[2] < -0.25;
      for (let sAx = -ARM.r * 0.86; sAx < L; sAx += 0.0045) {
        if (back && R() < 0.65) continue;
        const rad = radAt(sAx);
        const C = [J[0] + dir[0] * sAx, J[1] + dir[1] * sAx, J[2] + dir[2] * sAx];
        // on the cap the normal tilts toward the top of the shoulder
        const capT = sAx < 0 ? -sAx / ARM.r : 0;
        const n2 = norm3(nn[0] * (1 - capT) - dir[0] * capT, nn[1] * (1 - capT) - dir[1] * capT, nn[2] * (1 - capT) - dir[2] * capT);
        push(C[0] + nn[0] * rad, C[1] + nn[1] * rad, C[2] + nn[2] * rad * 0.92, n2, KIND.BODY, 400 + (sx > 0 ? 50 : 0) + m, 0.75, blue, 0, sAx + ARM.r);
      }
    }
  }
  // ---------------- chest seams: collarbones, sternum, chest plates
  for (const sx of [-1, 1]) {
    path([[0.05, -0.2], [0.2, -0.235], [0.33, -0.27], [0.44, -0.31]].map(([x, y]) => [sx * x, y]), 320,
      (x, y) => push(x, y, torsoFrontZ(x, y) + 0.018, norm3(0, 0.5, 1), KIND_PANEL, 3, 0.85, ice, 0));
  }
  path([[0, -0.23], [0, -0.95]], 260, (x, y) => push(x, y, torsoFrontZ(x, y) + 0.008, [0, 0, 1], KIND_PANEL, 5, 0.75, ice, 0));
  // ---------------- orange core inside the face: wave lines on a disc facing you
  line = 0;
  for (let y = -0.2; y <= 0.2; y += 0.017, line++) {
    const w = Math.sqrt(Math.max(0, 0.04 - y * y)), n = Math.floor(w * 1000);
    for (let i = 0; i < n; i++) {
      const u = (i + R()) / n * 2 - 1, c = 1 - Math.min(1, Math.hypot(u * w, y) / 0.2);
      push(u * w, 0.52 + y, 0.16 + 0.06 * c, [0, 0, 1], KIND.CORE, line, 0.9 + 0.5 * c, c > 0.55 ? gold : orange, 1);
    }
  }
  // ---------------- orange veins: from the heart up the front of the neck
  const vein = (x, y, dx, len, id, depth) => {
    for (let k = 0; k < len && y < 0.12; k++) {
      x += dx + (R() - 0.5) * 0.007; y += 0.004;
      const lim = (y > TORSO_TOP ? NECK.rx : prof(TORSO_W, y)) * 0.55;
      if (Math.abs(x) > lim) { dx = -dx; x = Math.sign(x) * lim; }
      push(x, y, frontZ(x, y) - 0.012, [0, 0, 1], KIND.VEIN, id, 0.75, k % 3 ? orange : gold, y > -0.16 ? Math.max(0, (y + 0.16) / 0.42) ** 2 : 0);
      if (depth < 2 && R() < 0.025) vein(x, y, -dx * (0.6 + R()), Math.floor(len * 0.35), id, depth + 1);
    }
  };
  for (let v = 0; v < 6; v++) vein((R() - 0.5) * 0.05, -0.74 - R() * 0.06, (v % 2 ? 1 : -1) * (0.0008 + R() * 0.0018), 230, v, 0);
  // heart light
  for (let i = 0; i < 500; i++) {
    const a = R() * Math.PI * 2, r = Math.pow(R(), 2) * 0.05;
    push(Math.cos(a) * r, -0.8 + Math.sin(a) * r, torsoFrontZ(0, -0.8) + 0.02, [0, 0, 1], KIND.CORE, 99, 1.4, ice, 0);
  }
  // ---------------- dust: a 3D spray above the head, and along the shoulders and arms
  for (let i = 0; i < 6000; i++) {
    if (R() < 0.6) {
      const a = Math.PI * (0.1 + 0.8 * R()), b = (R() * 2 - 1) * Math.PI, r = 1.03 + Math.pow(R(), 2.2) * 0.65;
      const x = Math.cos(a) * 0.4 * r, y = 0.6 + Math.sin(a) * 0.46 * r, z = Math.sin(b) * 0.3 * r;
      push(x, y, z, norm3(x, y - 0.6, z), KIND.DUST, 0, 0.6 + R() * 0.9, R() < 0.85 ? blue : ice, 1);
    } else {
      const y = TORSO_TOP - R() * 1.0, sx = R() < 0.5 ? -1 : 1;
      const edge = Math.max(prof(TORSO_W, y), y < -0.3 ? 0.75 + (y + 0.3) * 0.05 + 0.15 : 0);
      push(sx * (edge + Math.pow(R(), 2) * 0.18), y, (R() - 0.5) * 0.3, [sx, 0, 0], KIND.DUST, 0, 0.6 + R() * 0.9, blue, 0);
    }
  }
  // ---------------- holo-projector base rings (stored as angle, radius; turned into points in the shader)
  [[0.42, 0], [0.62, 1], [0.86, 2]].forEach(([rx, k]) => {
    const n = Math.floor(rx * 2600);
    for (let i = 0; i < n; i++) push((i + R()) / n * Math.PI * 2, rx, 0, [0, 0, 1], KIND.BASE, k, k === 0 ? 1.1 : 0.85, k === 1 ? ice : blue, 0);
  });
  return P;
}

/* ------------------------------------------------------------------ shaders */
const VERT = `
attribute vec3 aPos; attribute vec3 aNormal;
attribute vec4 aInfo;        // kind, line index, random, head weight (0 body .. 1 head)
attribute float aSize;
attribute vec3 aColor;
attribute float aParam;
uniform float uTime, uBuild, uDissolve, uVoice, uMic, uThink, uBreath, uPx, uSpeak;
uniform vec4 uMouthA, uMouthB;
uniform float uYaw, uPitch, uRoll, uBodyYaw, uOffY, uOffX, uBlink, uEyeYaw, uEyePitch, uPupil, uLidUp, uLidLow, uBrow, uZoom, uFocusY;
uniform vec2 uOrb, uAspect;
varying vec3 vColor; varying float vA;

vec3 bez(vec3 a, vec3 b, vec3 c, vec3 d, float t){ float u = 1.0 - t;
  return u*u*u*a + 3.0*u*u*t*b + 3.0*u*t*t*c + t*t*t*d; }
float easeIO(float t){ return t < 0.5 ? 4.0*t*t*t : 1.0 - pow(-2.0*t + 2.0, 3.0) / 2.0; }
float upperRest(float t){ return ${EYE.cy.toFixed(3)} + 0.03 * pow(sin(3.14159 * t), 0.85) + 0.006 * (t - 0.35); }
float lowerRest(float t){ return ${EYE.cy.toFixed(3)} - 0.019 * pow(sin(3.14159 * t), 1.1) + 0.004 * t; }
float eyeAlpha(float l){
  return l == 0.0 ? 0.42 : l == 1.0 ? 0.3 : l == 3.0 ? 0.22 : l == 20.0 ? 0.07 : l == 21.0 ? 0.26 : l == 22.0 ? 0.4 : l == 23.0 ? 0.34
       : l == 24.0 ? 0.65 : l == 25.0 ? 0.36 : l == 26.0 ? 0.22 : l == 27.0 ? 0.35 : l == 28.0 ? 0.18 : 0.3; }
float eyeZ(float s){ return s < 0.0 ? ${EYE_Z[0].toFixed(4)} : ${EYE_Z[1].toFixed(4)}; }
mat3 rotY(float a){ float c = cos(a), s = sin(a); return mat3(c, 0.0, -s, 0.0, 1.0, 0.0, s, 0.0, c); }
mat3 rotX(float a){ float c = cos(a), s = sin(a); return mat3(1.0, 0.0, 0.0, 0.0, c, s, 0.0, -s, c); }
mat3 rotZ(float a){ float c = cos(a), s = sin(a); return mat3(c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0); }
const float CAMZ = 4.2;

void main(){
  float kind = aInfo.x, line = aInfo.y, r = aInfo.z, hw = aInfo.w;
  vec3 P = aPos, N = aNormal;

  // rings of the projector base: (angle, radius) -> a spinning flat ellipse under him
  if (kind == 7.0) {
    float sp = (line == 1.0 ? -0.25 : 0.18) * (1.0 + uThink * 2.0 + uVoice);
    float a = P.x + uTime * sp;
    P = vec3(cos(a) * P.y, -1.08, sin(a) * P.y * 0.5);
  }

  // ---------- alive, in the figure's own space: breathing, waves, flow
  P.y += uBreath * 0.006 * (P.y < 0.1 ? 1.0 : 0.7);
  P.x *= 1.0 + uBreath * 0.002 * step(P.y, 0.1);
  if (kind == 0.0) {                                             // waves run across the head while speaking
    float wv = sin(P.x * 12.0 - uTime * 8.0 + line * 0.18);
    P.y += uVoice * 0.007 * wv * smoothstep(0.0, 0.3, abs(P.y - 0.47));
  }
  if (kind == 3.0 && line < 90.0) {
    P.y += (0.0025 + uVoice * 0.011) * sin(P.x * 24.0 - uTime * (2.5 + 9.0 * uSpeak) + line * 0.25) * (0.6 + 0.4 * sin(uTime * 3.1 + line * 0.5));
    P.x += uThink * 0.02 * sin(uTime * 1.5 + line);
  }
  // ================= EYES: lids, eyeball rotation, pupil, what is visible between the lids
  float eyeVis = 1.0;
  if (kind == 10.0) {
    float s = sign(P.x);
    float t = clamp((s * (P.x - s * ${EYE.cx.toFixed(3)}) + ${EYE.hw.toFixed(3)}) / ${(2 * EYE.hw).toFixed(3)}, 0.0, 1.0);
    float up0 = upperRest(t), lo0 = lowerRest(t);
    float sinT = sin(3.14159 * t);
    float closedY = lo0 + (up0 - lo0) * 0.22;
    float upN = mix(up0 + uLidUp * 0.011 * sinT, closedY, uBlink);
    float loN = lo0 + (uLidLow * 0.007 + uBlink * 0.003) * sinT;
    if (line == 0.0 || line == 25.0) P.y += upN - up0;                              // upper lid and its lashes
    if (line == 3.0) P.y += (upN - up0) * 0.35 + uLidUp * 0.004;                   // the fold follows a little
    if (line == 1.0 || line == 26.0 || line == 28.0) P.y += loN - lo0;             // lower lid, lashes, wet line
    if (line >= 20.0 && line <= 23.0) {                                            // the eyeball turns
      vec3 E = vec3(s * ${EYE.cx.toFixed(3)}, ${EYE.cy.toFixed(3)}, eyeZ(s));
      vec3 l = P - E;
      if (line == 21.0 || line == 22.0) {                                          // the pupil opens and closes
        float rr = length(l.xy);
        float nr = line == 22.0 ? uPupil : mix(uPupil, ${EYE.iris.toFixed(4)}, clamp((rr - ${EYE.pupil0.toFixed(4)}) / ${(EYE.iris - EYE.pupil0).toFixed(4)}, 0.0, 1.0));
        l.xy *= nr / max(rr, 1e-4);
      }
      l = rotY(uEyeYaw + s * 0.02) * rotX(uEyePitch) * l;                          // a touch of convergence
      P = E + l;
    }
    if ((line >= 20.0 && line <= 24.0) || line == 28.0) {                          // only seen between the lids
      float tt = clamp((s * (P.x - s * ${EYE.cx.toFixed(3)}) + ${EYE.hw.toFixed(3)}) / ${(2 * EYE.hw).toFixed(3)}, 0.0, 1.0);
      float u2 = mix(upperRest(tt) + uLidUp * 0.011 * sin(3.14159 * tt), lowerRest(tt) + (upperRest(tt) - lowerRest(tt)) * 0.22, uBlink);
      float l2 = lowerRest(tt) + (uLidLow * 0.007 + uBlink * 0.003) * sin(3.14159 * tt);
      float inX = smoothstep(0.0, 0.04, tt) * smoothstep(1.0, 0.96, tt);
      eyeVis = inX * smoothstep(0.0, 0.0025, u2 - P.y - 0.001) * smoothstep(0.0, 0.0025, P.y - l2 - 0.001);
    }
  }
  // eyebrows: raise (listening, surprise) or draw the inner ends down (thinking)
  if (kind == 11.0 && line == 9.0) {
    float inner = 1.0 - smoothstep(0.07, 0.24, abs(P.x));
    P.y += max(uBrow, 0.0) * 0.011 * (0.7 + 0.3 * inner) + min(uBrow, 0.0) * 0.012 * inner;
    P.x -= sign(P.x) * min(uBrow, 0.0) * -0.006 * inner;
  }
  // ================= MOUTH: shaped for every sound (open, wide, round, upper lip, closed, F-tuck, tongue)
  float mouthA = 1.0;
  float o = uMouthA.x, wide = uMouthA.y, rnd = uMouthA.z, upl = uMouthA.w;
  float cls = uMouthB.x, tuck = uMouthB.y, tFwd = uMouthB.z, tUp = uMouthB.w;
  if (kind == 11.0 && line >= 30.0 && line <= 39.0) {
    float u = clamp(P.x / ${MOUTH.w.toFixed(3)}, -1.0, 1.0);
    float shp = pow(max(0.0, 1.0 - u * u), mix(0.55, 1.25, rnd));           // the opening: wide oval, or round
    float upIn = o * 0.007 * shp + upl * 0.005 * shp - cls * 0.0012;        // upper inner edge
    float loIn = -o * 0.046 * shp + tuck * 0.009 * shp + cls * 0.0012;      // lower inner edge (follows the jaw)
    float upOut = o * 0.004 * shp + upl * 0.007 * shp;
    float loOut = -o * 0.048 * pow(max(0.0, 1.0 - u * u), 0.45) + tuck * 0.004;
    float dy = 0.0;
    if (line == 30.0) dy = upOut;
    if (line == 31.0) dy = upIn;
    if (line == 32.0) dy = loIn;
    if (line == 33.0) dy = loOut;
    if (line == 34.0) dy = mix(upIn, upOut, aParam);
    if (line == 35.0) dy = mix(loIn, loOut, aParam);
    if (line == 39.0) dy = wide * 0.006 - rnd * 0.002 - o * 0.004;          // corners lift in a smile shape
    if (line == 36.0) dy = upIn * 0.6;
    if (line == 37.0) dy = -o * 0.042 * shp + tuck * 0.002;
    if (line == 38.0) { dy = -o * 0.03 + tUp * 0.014 * aParam + tFwd * 0.004; P.z += tFwd * 0.016 * aParam; }
    P.y += dy;
    // width: wider for E/I, narrower and pushed forward for O/U/SH
    float wk = 1.0 + wide * 0.17 - rnd * 0.3;
    P.x *= line == 36.0 || line == 37.0 || line == 38.0 ? mix(1.0, wk, 0.4) : wk;
    if (line != 36.0 && line != 37.0 && line != 38.0) P.z += rnd * 0.02 * (1.0 - u * u) + cls * 0.004 * (1.0 - u * u) - tuck * 0.005 * step(32.0, line) * step(line, 35.0) * step(abs(line - 34.0), 0.5 + 0.0) * 0.0;
    if (line == 32.0 || line == 35.0) P.z -= tuck * 0.006;
    // teeth and tongue are only seen through the opening
    float gap = (upIn - loIn) + 0.0015;
    if (line == 36.0) mouthA = smoothstep(0.004, 0.01, gap) * (0.8 + 0.4 * wide) + tuck * 0.9;
    if (line == 37.0) mouthA = smoothstep(0.01, 0.022, gap) * 0.8;
    if (line == 38.0) mouthA = smoothstep(0.012, 0.026, gap) * 0.7 + tFwd * 0.8 + tUp * smoothstep(0.006, 0.014, gap) * 0.6;
    mouthA *= 1.0 - step(abs(u), 1.0) * 0.0;
  }
  // the jaw: chin and lower face move down with the mouth
  if ((kind == 0.0 || (kind == 11.0 && line == 6.0)) && P.y < 0.29) P.y -= o * 0.042 * smoothstep(0.29, 0.2, P.y) * (1.0 - smoothstep(0.16, 0.36, abs(P.x)));
  float rise = 0.0;
  if (kind == 5.0) { rise = fract(uTime * (0.03 + 0.05 * r) + r * 9.0); P.y += rise * 0.18; P.x += sin(uTime * 0.6 + r * 40.0) * 0.02 * rise; }
  P += vec3(sin(uTime * (1.0 + r * 2.0) + r * 60.0), cos(uTime * (0.8 + r * 1.7) + r * 20.0), 0.0) * 0.0012;
  // head size in proportion to the body: the whole head is scaled around the top of the neck
  if (hw > 0.999 && kind != 7.0) P = vec3(${PIVOT[0].toFixed(2)}, ${PIVOT[1].toFixed(2)}, ${PIVOT[2].toFixed(2)}) + (P - vec3(${PIVOT[0].toFixed(2)}, ${PIVOT[1].toFixed(2)}, ${PIVOT[2].toFixed(2)})) * ${HEAD_SCALE.toFixed(3)};

  // ---------- turn: the body a little, the head (and top of the neck) toward the mouse
  if (kind != 7.0) {
    mat3 B = rotY(uBodyYaw);
    P = B * P; N = B * N;
    vec3 piv = vec3(${PIVOT[0].toFixed(2)}, ${PIVOT[1].toFixed(2)}, ${PIVOT[2].toFixed(2)});
    mat3 H = rotY(uYaw - uBodyYaw) * rotX(uPitch) * rotZ(uRoll);
    float k = smoothstep(0.0, 1.0, hw);
    P = mix(P, piv + H * (P - piv), k);
    N = normalize(mix(N, H * N, k));
  }
  // listening: the silhouette swells with your voice
  if (kind == 1.0) P += N * uMic * 0.012;

  // ---------- the voice wave: where every particle waits before (and after) being him
  float strand = floor(fract(r * 7.31) * 4.0);
  // a ring of light: each strand ripples around the circle with its own number of waves, bigger with the voice
  float ang = fract(r * 13.7 + line * 0.0131 + aPos.y * 3.1) * 6.28318;
  float env = 1.0;
  float loud = clamp(uVoice + uMic, 0.0, 1.2);
  float amp = (0.018 + 0.13 * loud + 0.008 * sin(uTime * 1.3)) * (0.6 + 0.25 * strand);
  float rad = 0.4 + 0.012 * sin(uTime * 1.1) + 0.05 * loud
            + amp * sin((3.0 + strand) * ang - uTime * (1.1 + 0.4 * strand) + strand * 1.7)
            + amp * 0.3 * sin((7.0 + 2.0 * strand) * ang + uTime * (1.8 + 0.3 * strand))
            + (fract(r * 91.7) - 0.5) * 0.01;
  vec3 W = vec3(cos(ang) * rad, ${WAVE_Y.toFixed(3)} + sin(ang) * rad, (fract(r * 53.3) - 0.5) * 0.04);

  // ---------- building him, from left to right: each particle leaves the wave, swoops up and lands on its place
  vec3 T = P;
  float across = clamp((aPos.x + 1.0) / 2.0, 0.0, 1.0);
  float delay = 0.15 + across * 2.8 + r * 0.55 + (kind == 5.0 ? 0.4 : 0.0);
  float t = clamp((uBuild - delay) / 1.1, 0.0, 1.0);
  float te = easeIO(t);
  vec3 b1 = W + vec3(0.06 + r * 0.08, 0.1 + r * 0.12, 0.1);
  vec3 c1 = T + vec3(-0.16 - r * 0.08, 0.04 + r * 0.06, 0.12);
  vec3 q = bez(W, b1, c1, T, te);
  float sw = te * (1.0 - te);
  q.xy += vec2(cos(te * 6.2832 + r * 20.0), sin(te * 6.2832 + r * 20.0)) * 0.025 * sw;     // a little spiral in flight
  q = t <= 0.0 ? W : q;
  if (kind == 7.0) q = T;
  // going back to the wave (right side first)
  float dd = clamp((uDissolve - (1.0 - across) * 1.6 - r * 0.5) / 1.2, 0.0, 1.0);
  q = mix(q, W, easeIO(dd) * step(0.0001, uDissolve));
  float inWave = uDissolve > 0.0 ? smoothstep(0.6, 1.0, dd) : (t <= 0.0 ? 1.0 : 0.0);

  // ---------- zoom toward the face (scroll)
  q.xy = vec2(0.0, uFocusY) + (q.xy - vec2(0.0, uFocusY)) * uZoom;
  q.z *= uZoom;
  // ---------- perspective
  float persp = CAMZ / (CAMZ - q.z / uZoom) ;
  vec2 clip = q.xy * persp * uAspect;
  gl_Position = vec4(clip + vec2(uOffX, uOffY), 0.0, 1.0);

  // ---------- light: edges glow (fresnel), the back side is dimmer
  float facing = N.z;
  float rim = 1.0 - abs(facing);
  // electrons: bright points with a short trail, flowing up the straight body lines toward the head
  float elec = 0.0;
  if (kind == 2.0 && line >= 200.0 && inWave < 0.5) {
    float seed = fract(line * 0.6180339);
    float speed = (0.18 + 0.1 * seed) * (1.0 + 2.2 * uSpeak * (0.4 + uVoice) + 1.4 * uThink + 1.5 * uMic);
    float ph = fract(aParam * 0.9 + uTime * speed + seed * 7.0);       // the head is where ph = 0; it moves up the line
    float ph2 = fract(aParam * 0.9 + uTime * speed * 0.73 + seed * 3.1 + 0.5);
    elec = exp(-ph * 34.0) + 0.7 * exp(-ph2 * 28.0);                   // bright head, a fading trail below it
    elec *= step(0.55, fract(seed * 13.7 + floor(uTime * speed + seed * 7.0) * 0.37)) * 0.6 + 0.4;   // not every line at once
  }
  float glowK = kind == 1.0 ? 1.0 + uMic * 1.5 : 1.0;
  gl_PointSize = (1.0 + 1.3 * elec) * uPx * aSize * persp * mix(1.0, uZoom, kind == 10.0 ? 0.22 : 0.4) * mix(1.0, 0.75, inWave * step(kind, 6.5) + step(6.5, kind) * step(kind, 7.5) * 0.0) * glowK * (1.0 + 0.35 * rim * step(kind, 2.5));

  float a1 = kind == 5.0 ? 0.18 * (1.0 - rise) : (kind == 1.0 ? 0.75 : (kind == 3.0 ? 0.34 : (kind == 10.0 ? eyeAlpha(line) * eyeVis * mix((line == 0.0 || line == 1.0 || line == 25.0 ? 0.6 : 0.16), 1.0, clamp((uZoom - 1.0) / 1.5, 0.0, 1.0)) : (kind == 11.0 ? (line >= 30.0 ? (line >= 36.0 && line <= 38.0 ? 0.55 * mouthA : 0.62) : 0.5) : 0.5))));
  if (kind == 0.0 || kind == 2.0) a1 *= (kind == 0.0 ? 0.62 / mix(1.0, uZoom, 0.35) : 1.0) * (0.38 + 1.15 * pow(rim, 2.4)) * (facing < 0.0 ? 0.35 : 1.0);
  if (kind == 4.0) {
    float flow = fract(aPos.y * 1.6 - uTime * (0.6 + 1.4 * max(uSpeak, uThink)));
    a1 = 0.35 + 0.65 * smoothstep(0.85, 1.0, flow) + 0.3 * uVoice;
  }
  if (kind == 3.0) a1 *= 0.6 + 0.7 * uVoice + 0.3 * uThink;
  float waveA = (0.03 + 0.014 * strand) * (0.8 + 0.7 * loud);
  if (kind != 7.0) a1 = mix(a1 * (0.4 + 0.6 * te) * (1.0 + sw * 2.5), waveA, inWave);
  float scanY = 1.25 - fract(uTime / 7.0) * 2.6;
  float scan = exp(-pow((aPos.y - scanY) * 16.0, 2.0)) * (kind <= 4.5 || kind >= 10.0 ? 1.0 : 0.0) * (1.0 - inWave);
  a1 *= 1.0 + scan * 1.8;
  if (kind <= 2.0) a1 *= mix(smoothstep(-1.02, -0.62, aPos.y), 1.0, inWave);
  if (kind == 7.0) a1 = (0.35 + 0.25 * sin(aPos.x * 3.0 + uTime)) * (line == 0.0 ? 0.9 : 0.55) * (0.6 + 0.6 * uVoice + 0.4 * uThink) * smoothstep(3.2, 4.6, uBuild) * (1.0 - smoothstep(0.0, 1.2, uDissolve));
  vec3 tone = mix(vec3(0.75, 0.55, 1.15), vec3(0.9, 1.05, 1.1), smoothstep(-0.9, 0.6, aPos.y));
  a1 *= 1.0 + 3.5 * elec;
  vColor = mix(aColor, vec3(0.85, 0.97, 1.0), clamp(elec, 0.0, 1.0)) * (kind == 3.0 || kind == 4.0 || kind == 10.0 ? vec3(1.0) : tone) * (1.0 + (1.0 - te) * 0.6 + scan * 0.6 + rim * 0.25);
  vec3 sc = strand < 0.5 ? vec3(0.4, 0.8, 1.0) : strand < 1.5 ? vec3(0.6, 0.5, 1.0) : strand < 2.5 ? vec3(0.3, 0.95, 0.9) : vec3(0.85, 0.95, 1.0);
  vColor = mix(vColor, sc * 1.25, inWave);
  vA = a1;
}`;

const FRAG = `
varying vec3 vColor; varying float vA;
void main(){
  float d = length(gl_PointCoord - 0.5);
  float a = smoothstep(0.5, 0.28, d) * 0.85 + smoothstep(0.5, 0.0, d) * 0.15;
  gl_FragColor = vec4(vColor * a * vA, 1.0);
}`;

const BG_FRAG = `
uniform vec2 uRes; uniform float uTime, uCore, uOrbGlow, uVoice, uThink, uBuild, uFrontA; uniform vec2 uCoreS, uOrbS, uBaseS, uHeadS; uniform vec3 uFront;
varying vec2 vUv;
float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
  return mix(mix(h(i), h(i+vec2(1,0)), f.x), mix(h(i+vec2(0,1)), h(i+vec2(1,1)), f.x), f.y); }
float fbm(vec2 p){ float s = 0.0, a = 0.5; for (int i = 0; i < 5; i++){ s += a*n(p); p = p * 2.03 + 1.7; a *= 0.5; } return s; }
vec3 stars(vec2 p, float scale, float d, float drift, float bright){
  p = p * scale + vec2(uTime * drift, 0.0);
  vec2 g = floor(p), f = fract(p) - 0.5;
  float r = h(g);
  if (r > d) return vec3(0.0);
  vec2 o = vec2(h(g + 1.3), h(g + 7.1)) - 0.5;
  float dist = length(f - o * 0.7);
  float tw = 0.5 + 0.5 * sin(uTime * (0.5 + 2.5 * h(g + 3.3)) + r * 60.0);
  float core = exp(-dist * dist * 1200.0 / (0.4 + bright));
  vec3 tint = mix(vec3(0.7, 0.85, 1.0), vec3(1.0, 0.9, 0.8), step(0.8, h(g + 5.0)));
  return tint * core * tw * bright;
}
/* tiny far-away galaxies, like a deep-field photo: soft ellipses in different colours and angles */
vec3 galaxies(vec2 p, float scale){
  p *= scale;
  vec2 g = floor(p), f = fract(p) - 0.5;
  if (h(g + 41.0) > 0.12) return vec3(0.0);
  vec2 o = (vec2(h(g + 2.0), h(g + 8.0)) - 0.5) * 0.6;
  float an = h(g + 5.0) * 3.1416;
  vec2 d = mat2(cos(an), -sin(an), sin(an), cos(an)) * (f - o);
  d.y *= 2.0 + 3.0 * h(g + 9.0);
  float sz = 0.04 + 0.05 * h(g + 13.0);
  float glow = exp(-dot(d, d) / (sz * sz));
  vec3 c = mix(vec3(1.0, 0.75, 0.5), mix(vec3(0.85, 0.9, 1.0), vec3(0.6, 0.75, 1.0), h(g + 17.0)), step(0.45, h(g + 19.0)));
  return c * glow * 0.12;
}
void main(){
  vec2 asp = vec2(uRes.x / uRes.y, 1.0);
  vec2 p = vUv * asp;
  vec2 ctr = uHeadS * asp;
  vec3 col = mix(vec3(0.002, 0.003, 0.008), vec3(0.004, 0.006, 0.014), vUv.y);

  // the Milky Way: a faint dusty band across the sky with dark lanes
  vec2 mw = p - vec2(0.5 * asp.x, 0.55);
  float band = mw.y * 0.9 + mw.x * 0.42;
  float milk = exp(-band * band * 14.0);
  float dust = fbm(p * 3.5 + vec2(uTime * 0.002, 0.0));
  float lanes = smoothstep(0.42, 0.62, fbm(p * 7.0 + 4.0));
  col += vec3(0.11, 0.1, 0.13) * milk * dust * (0.55 + 0.45 * lanes) * 0.9;
  col += stars(p * 1.7, 260.0, 0.55 * milk, 0.0, 0.25);          // the band is full of faint stars

  // expanding universe: two star layers that slowly flow outward from behind him, fading in and out
  for (int i = 0; i < 2; i++) {
    float z = fract(uTime * 0.012 + float(i) * 0.5);
    vec2 q = ctr + (p - ctr) / (1.0 + z * 1.6);
    float fade = sin(3.1416 * z);
    col += stars(q + float(i) * 13.7, 80.0, 0.14, 0.0, 0.8) * fade;
    col += galaxies(q + float(i) * 5.1, 9.0) * fade;
  }
  col += stars(p, 190.0, 0.3, 0.002, 0.3);                        // far stars that stay put
  col += stars(p, 30.0, 0.05, 0.006, 1.2);                        // a few bright near stars

  // the build line: a soft vertical light sweeping left to right while he is being built
  float fx = (vUv.x - uFront.x) * asp.x;
  float fband = smoothstep(uFront.y - 0.04, uFront.y + 0.04, vUv.y) * smoothstep(uFront.z + 0.04, uFront.z - 0.04, vUv.y);
  col += vec3(0.35, 0.78, 1.0) * (exp(-fx * fx * 9000.0) * 0.5 + exp(-fx * fx * 60.0) * 0.07) * fband * uFrontA;

  vec2 v = vUv - 0.5; col *= 1.0 - dot(v, v) * 0.7;
  gl_FragColor = vec4(col, 1.0);
}`;


/* ================================================================== LIP SYNC
   Mouth shapes (visemes): open, wide, round, upper-lip raise | closed, F-tuck, tongue forward, tongue up. */
const VIS = {
  sil: [0.02, 0.05, 0.0, 0.0,  0.2, 0, 0, 0],
  PP:  [0.0, 0.05, 0.05, 0.0,  1.0, 0, 0, 0],      // p b m: lips pressed
  FF:  [0.12, 0.15, 0.0, 0.25, 0.0, 1, 0, 0],      // f v: lower lip under the top teeth
  TH:  [0.24, 0.2, 0.0, 0.1,   0.0, 0, 1, 0],      // th: tongue between the teeth
  DD:  [0.22, 0.25, 0.0, 0.1,  0.0, 0, 0, 1],      // t d: tongue tip up
  kk:  [0.34, 0.2, 0.05, 0.05, 0.0, 0, 0, 0],      // k g
  CH:  [0.22, 0.0, 0.7, 0.3,   0.0, 0, 0, 0],      // sh ch j: lips pushed forward
  SS:  [0.08, 0.55, 0.0, 0.15, 0.0, 0, 0, 0],      // s z: teeth together, lips spread
  nn:  [0.2, 0.2, 0.0, 0.05,   0.0, 0, 0, 1],      // n l: tongue up
  RR:  [0.2, 0.0, 0.5, 0.1,    0.0, 0, 0, 0],      // r
  aa:  [1.0, 0.3, 0.0, 0.15,   0.0, 0, 0, 0],      // a: open jaw
  E:   [0.55, 0.65, 0.0, 0.15,  0.0, 0, 0, 0],     // e: open and wide
  ih:  [0.28, 0.9, 0.0, 0.1,    0.0, 0, 0, 0],     // i, ee: smile shape
  oh:  [0.68, 0.0, 0.8, 0.05,   0.0, 0, 0, 0],     // o: round
  ou:  [0.24, 0.0, 1.0, 0.0,    0.0, 0, 0, 0],     // oo u w: small pucker
};
const DUR = { sil: 0.5, PP: 0.6, FF: 0.65, TH: 0.6, DD: 0.5, kk: 0.55, CH: 0.7, SS: 0.7, nn: 0.55, RR: 0.6, aa: 1.15, E: 1.0, ih: 0.95, oh: 1.1, ou: 1.0 };

/* Letters to visemes (English and French spellings). */
function wordVisemes(word) {
  const w = word.toLowerCase().normalize('NFC').replace(/[^a-zàâäçéèêëîïôöùûüœæ']/g, '');
  const out = [];
  const add = v => { if (out[out.length - 1] !== v) out.push(v); };
  const rules = [
    ['eau', ['oh']], ['tion', ['SS', 'ih', 'oh', 'nn']], ['sch', ['CH']], ['ough', ['oh']],
    ['th', ['TH']], ['sh', ['CH']], ['ch', ['CH']], ['ph', ['FF']], ['wh', ['ou']], ['ck', ['kk']], ['ng', ['kk']],
    ['qu', ['kk', 'ou']], ['gn', ['nn']], ['oo', ['ou']], ['ou', ['ou']], ['ow', ['oh', 'ou']], ['oi', ['ou', 'aa']],
    ['oa', ['oh']], ['au', ['oh']], ['ee', ['ih']], ['ea', ['ih']], ['ie', ['ih']], ['ei', ['E']], ['ai', ['E']],
    ['ay', ['E', 'ih']], ['ey', ['E']], ['oy', ['oh', 'ih']], ['er', ['E', 'RR']], ['an', ['aa', 'nn']], ['en', ['aa', 'nn']],
  ];
  const single = { a: 'aa', à: 'aa', â: 'aa', ä: 'aa', e: 'E', é: 'E', è: 'E', ê: 'E', ë: 'E', i: 'ih', î: 'ih', ï: 'ih', y: 'ih',
    o: 'oh', ô: 'oh', ö: 'oh', u: 'ou', ù: 'ou', û: 'ou', ü: 'ou', w: 'ou', œ: 'E', æ: 'E',
    b: 'PP', m: 'PP', p: 'PP', f: 'FF', v: 'FF', t: 'DD', d: 'DD', n: 'nn', l: 'nn', s: 'SS', z: 'SS', ç: 'SS', x: 'SS',
    k: 'kk', g: 'kk', q: 'kk', c: 'kk', j: 'CH', r: 'RR', h: null, "'": null };
  for (let i = 0; i < w.length;) {
    const rule = rules.find(([k]) => w.startsWith(k, i));
    if (rule) { rule[1].forEach(add); i += rule[0].length; continue; }
    const ch = w[i];
    if (ch === 'e' && i === w.length - 1 && w.length > 3) { i++; continue; }           // silent final e
    if (ch === 'c' && /[eiy]/.test(w[i + 1] || '')) { add('SS'); i++; continue; }      // soft c
    if (ch === 'x') { add('kk'); add('SS'); i++; continue; }
    const v = single[ch];
    if (v) add(v);
    i++;
  }
  return out;
}

/* Where his voice actually is: a loudness envelope (10 ms frames) and the voiced stretches. */
function voiceEnvelope(buffer) {
  const data = buffer.getChannelData(0), sr = buffer.sampleRate, hop = Math.round(sr * 0.01);
  const env = [];
  for (let i = 0; i < data.length; i += hop) {
    let sum = 0; const end = Math.min(data.length, i + hop);
    for (let j = i; j < end; j++) sum += data[j] * data[j];
    env.push(Math.sqrt(sum / Math.max(1, end - i)));
  }
  const sorted = [...env].sort((a, b) => a - b);
  const floor = sorted[Math.floor(sorted.length * 0.1)] || 0, peak = sorted[Math.floor(sorted.length * 0.98)] || 1e-3;
  const thr = floor + 0.1 * (peak - floor);
  let segs = [], on = -1;
  env.forEach((v, k) => { if (v > thr && on < 0) on = k; if ((v <= thr || k === env.length - 1) && on >= 0) { segs.push([on, k]); on = -1; } });
  const merged = [];                                                     // close tiny gaps, drop blips
  for (const sg of segs) { const last = merged[merged.length - 1]; if (last && sg[0] - last[1] < 8) last[1] = sg[1]; else merged.push([...sg]); }
  return { env, peak, segs: merged.filter(([a, b]) => b - a >= 4).map(([a, b]) => [a * 0.01, b * 0.01]) };
}

/* A timeline of visemes laid on the voiced parts of the audio, in order. */
function buildTimeline(text, buffer) {
  const words = (text || '').split(/\s+/).filter(Boolean);
  const phones = [];
  words.forEach(wd => wordVisemes(wd).forEach(v => phones.push(v)));
  const { env, peak, segs } = voiceEnvelope(buffer);
  const latin = (text.match(/[a-zàâäçéèêëîïôöùûüœæ]/gi) || []).length / Math.max(1, text.replace(/\s/g, '').length);
  if (!phones.length || !segs.length || latin < 0.5) return { env, peak, items: [], segs };
  const voicedTotal = segs.reduce((s, [a, b]) => s + b - a, 0);
  const weights = phones.map(v => DUR[v] || 0.7), total = weights.reduce((a, b) => a + b, 0);
  const toReal = vt => {                                                 // voiced time -> real audio time
    for (const [a, b] of segs) { if (vt <= b - a) return a + vt; vt -= b - a; }
    return segs[segs.length - 1][1];
  };
  let acc = 0;
  const items = phones.map((v, k) => {
    const t0 = toReal(acc / total * voicedTotal); acc += weights[k];
    return { v, t0, t1: toReal(acc / total * voicedTotal) };
  });
  return { env, peak, items, segs };
}

/* ------------------------------------------------------------------ the hologram */
export class Hologram {
  constructor(canvas, viz, labelEl, opts = {}) {
    this.canvas = canvas; this.viz = viz; this.label = labelEl;
    this.waveOnly = Boolean(opts.waveOnly);     // keep the voice wave, never build the body
    this.mode = 'idle'; this.t = 0; this.last = 0; this.raf = 0; this.visible = false;
    this.state = 'wave';              // wave -> building -> alive -> dissolving -> wave
    this.build = 0; this.dissolve = 0; this.quietFor = 0;
    this.c = { voice: 0, mic: 0, think: 0, speak: 0, core: 0.6 };
    this.quality = 1; this.slow = 0; this.bloomOn = true;

    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'high-performance' });
    this.renderer.setClearColor(0x000000, 1);
    this.camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.scene = new THREE.Scene();

    const P = buildFigure();
    this.count = P.length;
    const pos = new Float32Array(P.length * 3), nor = new Float32Array(P.length * 3), info = new Float32Array(P.length * 4),
      size = new Float32Array(P.length), col = new Float32Array(P.length * 3), prm = new Float32Array(P.length);
    P.forEach((q, i) => {
      pos.set([q[0], q[1], q[2]], i * 3); nor.set([q[3], q[4], q[5]], i * 3);
      info.set([q[6], q[7], q[8], q[13]], i * 4); size[i] = q[9]; col.set([q[10], q[11], q[12]], i * 3); prm[i] = q[14] || 0;
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(P.length * 3), 3));
    geo.setAttribute('aPos', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('aNormal', new THREE.BufferAttribute(nor, 3));
    geo.setAttribute('aInfo', new THREE.BufferAttribute(info, 4));
    geo.setAttribute('aSize', new THREE.BufferAttribute(size, 1));
    geo.setAttribute('aColor', new THREE.BufferAttribute(col, 3));
    geo.setAttribute('aParam', new THREE.BufferAttribute(prm, 1));

    const U = this.U = {
      uTime: { value: 0 }, uBuild: { value: 0 }, uDissolve: { value: 0 }, uVoice: { value: 0 }, uMic: { value: 0 },
      uThink: { value: 0 }, uSpeak: { value: 0 }, uBreath: { value: 0 }, uPx: { value: 2 },
      uOrb: { value: new THREE.Vector2(...ORB) }, uAspect: { value: new THREE.Vector2(1, 1) }, uOffY: { value: -0.07 }, uOffX: { value: 0 },
      uBaseS: { value: new THREE.Vector2(0.5, 0.1) }, uHeadS: { value: new THREE.Vector2(0.5, 0.6) }, uScan: { value: 0 },
      uRes: { value: new THREE.Vector2(1, 1) }, uCore: { value: 0 }, uOrbGlow: { value: 1 },
      uCoreS: { value: new THREE.Vector2(0.5, 0.6) }, uOrbS: { value: new THREE.Vector2(0.5, 0.1) },
      uFront: { value: new THREE.Vector3(0, 0, 1) }, uFrontA: { value: 0 },
      uYaw: { value: 0 }, uPitch: { value: 0 }, uRoll: { value: 0 }, uBodyYaw: { value: 0 }, uBlink: { value: 0 },
      uEyeYaw: { value: 0 }, uEyePitch: { value: 0 }, uPupil: { value: EYE.pupil0 }, uLidUp: { value: 0 }, uLidLow: { value: 0 }, uBrow: { value: 0 },
      uZoom: { value: 1 }, uFocusY: { value: 0.5 },
      uMouthA: { value: new THREE.Vector4() }, uMouthB: { value: new THREE.Vector4() },
    };
    // the figure is scaled to the stage: one figure unit = SCALE of the half-height
    this.points = new THREE.Points(geo, new THREE.ShaderMaterial({
      vertexShader: VERT,
      fragmentShader: FRAG, uniforms: U, transparent: true, depthTest: false, depthWrite: false, blending: THREE.AdditiveBlending,
    }));
    this.points.frustumCulled = false;
    const bg = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
      vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
      fragmentShader: BG_FRAG, uniforms: U, depthTest: false,
    }));
    bg.frustumCulled = false; bg.renderOrder = -1;
    this.scene.add(bg, this.points);

    const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType });
    this.composer = new EffectComposer(this.renderer, target);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.22, 0.28, 0.55);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());

    this.resize();
    new ResizeObserver(() => this.resize()).observe(canvas);
    new MutationObserver(() => this.resize()).observe(document.body, { attributes: true, attributeFilter: ['class'] });
    new IntersectionObserver(([e]) => { this.visible = e.isIntersecting; this.wake(); }).observe(canvas);
    document.addEventListener('visibilitychange', () => this.wake());
    // the head follows the mouse (pointer position relative to his head on screen)
    this.mouse = [0, 0]; this.mouseAt = -99;
    this.look = { yaw: 0, pitch: 0, vy: 0, vp: 0 };
    window.addEventListener('pointermove', e => {
      const rect = this.canvas.getBoundingClientRect();
      if (!rect.width) return;
      const hx = rect.left + this.U.uHeadS.value.x * rect.width, hy = rect.top + (1 - this.U.uHeadS.value.y) * rect.height;
      this.mouse = [(e.clientX - hx) / (rect.width * 0.5), (e.clientY - hy) / (rect.height * 0.5)];
      this.mouseAt = this.t;
    }, { passive: true });
    // scroll over him to zoom toward his face (and back)
    canvas.addEventListener('wheel', e => {
      e.preventDefault();
      this.zoomT = Math.max(1, Math.min(3.6, (this.zoomT || 1) * Math.exp(-e.deltaY * 0.0018)));
    }, { passive: false });
    this.ready = Promise.resolve(this);
    this.showLabel(this.waveOnly ? '' : 'TAP TO CREATE');
  }

  get assembled() { return this.state === 'alive' || this.state === 'building'; }

  /* Tap: build him if he isn't there. Returns true if this tap started the assembly. */
  create() {
    if (this.waveOnly || this.state === 'building' || this.state === 'alive') return false;
    this.state = 'building'; this.build = 0; this.dissolve = 0; this.quietFor = 0;
    return true;
  }
  sleep() { if (this.state === 'alive') { this.state = 'dissolving'; this.dissolve = 0.0001; } }

  /* Marvis is about to say a sentence: build the mouth timeline from its text and audio. */
  speak(u) {
    try {
      if (u.buffer && u.ctx) this.talk = { ...buildTimeline(u.text || '', u.buffer), ctx: u.ctx, start: u.startAt, dur: u.buffer.duration };
      else if (u.audio) this.talk = { items: [], env: null, audio: u.audio, text: u.text || '' };
    } catch (e) { this.talk = null; }
  }

  setMode(mode) {
    this.mode = mode;
    if (mode !== 'idle') { this.quietFor = 0; if (!this.waveOnly && (this.state === 'wave' || this.state === 'dissolving')) this.create(); }
  }

  showLabel(text) { if (this.label) { this.label.textContent = text; this.label.style.opacity = text ? '1' : '0'; } }

  resize() {
    const { width, height } = this.canvas.getBoundingClientRect();
    if (!width || !height) return;
    const pr = Math.min(2, window.devicePixelRatio || 1) * this.quality;
    this.renderer.setPixelRatio(pr); this.renderer.setSize(width, height, false);
    this.composer.setPixelRatio(pr); this.composer.setSize(width, height);
    // the figure (about 2.2 units tall) fills ~88% of the height; centred
    const s = 0.68, off = this.U.uOffY.value;
    // keep him centred in the space left of the floating chat panel
    const panel = document.querySelector('.chat-col');
    const floating = panel && getComputedStyle(panel).position === 'absolute' && !document.body.classList.contains('chat-closed');
    const offPx = floating ? -(panel.getBoundingClientRect().width + 24) / 2 : 0;
    this.U.uOffX.value = offPx / width * 2;
    this.scale = s;
    this.U.uAspect.value.set(s * height / width, s);
    this.U.uRes.value.set(width, height);
    this.U.uPx.value = Math.max(1.2, 1.6 * pr * Math.sqrt(height / 800));
    const toS = this.toS = ([x, y]) => [0.5 + (x * s * height / width + this.U.uOffX.value) / 2, 0.5 + (y * s + off) / 2];
    this.U.uCoreS.value.set(...toS([0, PIVOT[1] + (0.52 - PIVOT[1]) * HEAD_SCALE]));
    this.U.uOrbS.value.set(...toS(ORB));
    this.U.uBaseS.value.set(...toS([0, -1.08]));
    this.U.uHeadS.value.set(...toS([0, PIVOT[1] + (0.6 - PIVOT[1]) * HEAD_SCALE]));
    this.U.uFocusY.value = PIVOT[1] + (0.6 - PIVOT[1]) * HEAD_SCALE;
  }

  running() { return this.visible && !document.hidden; }
  wake() { if (!this.raf && this.running()) { this.last = 0; this.raf = requestAnimationFrame(this.tick); } }
  tick = ts => { this.raf = 0; if (!this.running()) return; this.frame(ts); this.raf = requestAnimationFrame(this.tick); };

  frame(ts) {
    const dt = Math.min(0.05, this.last ? (ts - this.last) / 1000 : 0.016);
    this.last = ts; this.t += dt;
    const U = this.U, c = this.c, t = this.t;
    this.adapt(dt);

    // life cycle
    if (this.state === 'building') {
      this.build += dt;
      const pct = Math.min(100, Math.round(this.build / BUILD_SECONDS * 100));
      this.showLabel(`ASSEMBLING... ${pct}%`);
      if (this.build >= BUILD_SECONDS + 0.6) { this.state = 'alive'; this.showLabel('ONLINE'); setTimeout(() => this.state === 'alive' && this.showLabel(''), 1800); }
    } else if (this.state === 'dissolving') {
      this.dissolve += dt;
      if (this.dissolve > 3.4) { this.state = 'wave'; this.build = 0; this.dissolve = 0; this.showLabel('TAP TO CREATE'); }
    } else if (this.state === 'alive') {
      this.quietFor = this.mode === 'idle' ? this.quietFor + dt : 0;
      if (this.quietFor > SLEEP_AFTER) this.sleep();
    }
    U.uBuild.value = this.state === 'wave' ? 0 : (this.state === 'building' ? this.build : 99);
    U.uDissolve.value = this.state === 'dissolving' ? this.dissolve : 0;

    // sound: your voice while listening, his voice while speaking
    const loud = clamp01(this.viz?.calm || 0);
    c.voice = ease(c.voice, this.mode === 'speaking' ? clamp01(loud * 1.6) : 0, dt, 14);
    c.mic = ease(c.mic, this.mode === 'listening' ? clamp01(loud * 1.4) : 0, dt, 10);
    c.think = ease(c.think, this.mode === 'thinking' ? 1 : 0, dt, 3);
    c.speak = ease(c.speak, this.mode === 'speaking' ? 1 : 0, dt, 4);
    const alive = this.state === 'alive' || this.state === 'building' ? 1 : 0;
    c.core = ease(c.core, alive * (0.6 + c.voice * 0.9 + c.think * 0.3 + 0.08 * Math.sin(t * 2.1)), dt, 4);

    // where he looks: at your mouse; when it rests, back to you with a slow natural drift
    const L = this.look, clampN = v => Math.max(-1, Math.min(1, v));
    const following = false;   // no longer follows the mouse: he looks around calmly on his own
    let ty, tp;
    if (following) { ty = clampN(this.mouse[0]) * 0.62; tp = clampN(this.mouse[1]) * 0.34; }
    else if (this.mode === 'thinking') { ty = 0.28 + 0.05 * Math.sin(t * 0.7); tp = -0.2; }
    else { ty = 0.12 * Math.sin(t * 0.23) + 0.05 * Math.sin(t * 0.61); tp = 0.04 * Math.sin(t * 0.31); }
    // a spring, slightly under-damped, so the head eases in and settles like a real neck
    const k = 38, damp = 10.5;
    L.vy += ((ty - L.yaw) * k - L.vy * damp) * dt; L.yaw += L.vy * dt;
    L.vp += ((tp - L.pitch) * k - L.vp * damp) * dt; L.pitch += L.vp * dt;
    U.uYaw.value = L.yaw;
    U.uPitch.value = L.pitch;
    U.uRoll.value = -L.yaw * 0.12 + (this.mode === 'listening' ? 0.06 : 0) * c.mic;
    U.uBodyYaw.value = L.yaw * 0.22;

    // ================= EYES: gaze, saccades, blinks, pupils, lids, brows =================
    const Y = this.eye ||= { yaw: 0, pitch: 0, ty: 0, tp: 0, next: 0, micro: [0, 0], microAt: 0,
      pupil: EYE.pupil0, lidUp: 0, lidLow: 0, brow: 0, blinkT: -1, blinkAt: 2, twin: 0, lastBig: 0 };
    // where the eyes want to look (as a total direction: head + eyes)
    let gy, gp;
    if (following) { gy = clampN(this.mouse[0]) * 0.75; gp = clampN(this.mouse[1]) * 0.45; }
    else if (this.mode === 'thinking') { gy = 0.38; gp = -0.32; }
    else {
      if (t > Y.next) {                                                  // a new fixation every 1–3.5 s
        const atYou = this.mode === 'listening' || this.mode === 'speaking' ? 0.75 : 0.45;
        if (Math.random() < atYou) { Y.ty = 0; Y.tp = 0; } else { Y.ty = (Math.random() - 0.5) * 0.7; Y.tp = (Math.random() - 0.5) * 0.35; }
        Y.next = t + 1 + Math.random() * 2.5;
      }
      gy = Y.ty; gp = Y.tp;
    }
    // while looking at you, the eyes switch between your two eyes now and then
    if (this.mode === 'listening' || this.mode === 'speaking') gy += (Math.floor(t * 0.7) % 2 ? 0.018 : -0.018);
    // micro-saccades: tiny jumps every half second or so, even when staring
    if (t > Y.microAt) { Y.micro = [(Math.random() - 0.5) * 0.022, (Math.random() - 0.5) * 0.016]; Y.microAt = t + 0.35 + Math.random() * 0.9; }
    // the eyes lead, the head follows: the eye-in-head angle is what the head has not covered yet
    const ey = Math.max(-0.42, Math.min(0.42, gy - L.yaw)) + Y.micro[0];
    const ep = Math.max(-0.3, Math.min(0.3, gp - L.pitch)) + Y.micro[1];
    const jump = Math.hypot(ey - Y.yaw, ep - Y.pitch);
    const k2 = jump > 0.015 ? 34 : 12;                                    // saccades are fast, drift is slow
    Y.yaw += (ey - Y.yaw) * Math.min(1, dt * k2);
    Y.pitch += (ep - Y.pitch) * Math.min(1, dt * k2);
    // blinks: every 2.5–5.5 s, more often while speaking, less while thinking; often with a big glance; sometimes double
    if (jump > 0.22 && t - Y.lastBig > 1.2 && Y.blinkT < 0 && Math.random() < 0.45) { Y.blinkT = 0; Y.lastBig = t; }
    if (Y.blinkT < 0 && t > Y.blinkAt) Y.blinkT = 0;
    let closed = 0;
    if (Y.blinkT >= 0) {
      Y.blinkT += dt;
      const bt = Y.blinkT;
      if (bt < 0.075) closed = Math.pow(bt / 0.075, 2);                  // fast close
      else if (bt < 0.105) closed = 1;                                    // a moment shut
      else if (bt < 0.26) closed = 1 - Math.pow((bt - 0.105) / 0.155, 0.6);   // slower open
      else {
        Y.blinkT = -1;
        const gap = this.mode === 'thinking' ? 4 + Math.random() * 4 : this.mode === 'speaking' ? 1.8 + Math.random() * 2.5 : 2.5 + Math.random() * 3;
        Y.blinkAt = t + (Y.twin < 1 && Math.random() < 0.12 ? (Y.twin++, 0.12) : (Y.twin = 0, gap));
      }
    }
    U.uBlink.value = closed;
    // pupils: wider when interested (listening), narrower while talking, a slow natural pulse
    const pT = (this.mode === 'listening' ? 0.0102 : this.mode === 'thinking' ? 0.0095 : this.mode === 'speaking' ? 0.0078 : 0.0088)
             - c.voice * 0.0008 + 0.00035 * Math.sin(t * 1.3) + 0.00015 * Math.sin(t * 3.7);
    Y.pupil = ease(Y.pupil, pT, dt, 1.5);
    // lids: follow the gaze (they drop when looking down), widen when listening, narrow when thinking;
    // the lower lids lift in a soft "eye smile" while speaking
    const totalPitch = Y.pitch + L.pitch;
    const lidUpT = -totalPitch * 1.1 + (this.mode === 'listening' ? 0.3 + c.mic * 0.4 : 0) + (this.mode === 'thinking' ? -0.35 : 0);
    const lidLowT = (this.mode === 'speaking' ? 0.5 + c.voice * 0.4 : 0) + (this.mode === 'thinking' ? 0.35 : 0) + (this.mode === 'listening' ? 0.1 : 0);
    Y.lidUp = ease(Y.lidUp, lidUpT, dt, 8); Y.lidLow = ease(Y.lidLow, lidLowT, dt, 4);
    // brows: up when listening, a little frown while thinking, small lifts on stressed words while speaking
    const accentBrow = this.mode === 'speaking' && (this.viz?.parts?.[0] || 0) > 0.55 ? 0.35 : 0;
    const browT = (this.mode === 'listening' ? 0.35 : this.mode === 'thinking' ? -0.45 : this.mode === 'speaking' ? 0.12 : 0) + accentBrow
                + (this.state === 'building' && this.build > BUILD_SECONDS - 0.5 ? 0.8 : 0);   // a little "hello" when he appears
    Y.brow = ease(Y.brow, browT, dt, accentBrow ? 10 : 3);
    U.uEyeYaw.value = Y.yaw; U.uEyePitch.value = Y.pitch; U.uPupil.value = Y.pupil;
    U.uLidUp.value = Y.lidUp; U.uLidLow.value = Y.lidLow; U.uBrow.value = Y.brow;
    // ================= MOUTH: the current sound's shape, blended into the next one, scaled by the real loudness
    const M = this.mouth ||= { a: [0, 0, 0, 0], b: [0, 0, 0, 0] };
    let target = VIS.sil, gain = 1;
    const T = this.talk;
    if (this.mode === 'speaking' && T) {
      const now = T.ctx ? T.ctx.currentTime - T.start - (T.ctx.outputLatency || 0) + 0.045 : (T.audio ? T.audio.currentTime + 0.045 : 0);
      if (T.env) {
        const k = Math.max(0, Math.min(T.env.length - 1, Math.floor(now / 0.01)));
        gain = Math.max(0.3, Math.min(1.2, (T.env[k] / (T.peak || 1)) * 1.5));
      }
      const it = T.items.find(x => now >= x.t0 && now < x.t1);
      if (it) {
        const idx = T.items.indexOf(it), nx = T.items[idx + 1];
        const f = (now - it.t0) / Math.max(0.01, it.t1 - it.t0);
        const cur = VIS[it.v] || VIS.sil;
        const nextV = nx && nx.t0 - it.t1 < 0.05 ? VIS[nx.v] : VIS.sil;
        const blend = it.v === 'PP' ? Math.max(0, (f - 0.7) / 0.3) : Math.max(0, (f - 0.55) / 0.45);   // lips stay pressed for P/B/M
        const b2 = blend * blend * (3 - 2 * blend);
        target = cur.map((v, i) => v + (nextV[i] - v) * b2);
      } else if (!T.items.length) {                                        // no text timing: read the sound itself
        const p = this.viz?.parts || [0, 0, 0], L2 = clamp01((this.viz?.calm || 0) * 2.2);
        target = [L2, clamp01(p[2] * 1.4), clamp01(p[0] - p[2]) * 0.8, 0.1, L2 < 0.06 ? 0.6 : 0, 0, 0, 0];
        gain = 1;
      }
    }
    const tgt = target.map((v, i) => (i === 0 ? v * gain : v));
    const rate = this.mode === 'speaking' ? 26 : 8;
    for (let i = 0; i < 4; i++) { M.a[i] = ease(M.a[i], tgt[i], dt, rate); M.b[i] = ease(M.b[i], tgt[i + 4], dt, rate * 1.2); }
    U.uMouthA.value.set(M.a[0], M.a[1], M.a[2], M.a[3]);
    U.uMouthB.value.set(M.b[0], M.b[1], M.b[2], M.b[3]);

    // zoom toward the face (scroll over him)
    this.zoom = ease(this.zoom || 1, this.zoomT || 1, dt, 5);
    U.uZoom.value = this.zoom;

    U.uTime.value = t;
    U.uBreath.value = Math.sin(t * 1.35) * 0.6 + Math.sin(t * 2.9 + 1.3) * 0.4;
    U.uVoice.value = c.voice; U.uMic.value = c.mic; U.uThink.value = c.think; U.uSpeak.value = c.speak;
    U.uCore.value = c.core;
    U.uOrbGlow.value = 0;
    // the build line follows where particles are landing
    const fu = (this.build - 0.15 - 1.0) / 2.8;
    U.uFrontA.value = this.state === 'building' ? Math.max(0, Math.min(1, fu * 8, (1.08 - fu) * 8)) : 0;
    if (this.toS) { const [fxS] = this.toS([-1.0 + Math.max(0, Math.min(1, fu)) * 2.0, 0]); U.uFront.value.set(fxS, this.toS([0, -1.0])[1], this.toS([0, 1.0])[1]); }

    this.composer.render();
  }

  adapt(dt) {
    if (dt > 1 / 40) this.slow++; else this.slow = Math.max(0, this.slow - 1);
    if (this.slow > 90 && this.bloomOn) { this.bloomOn = false; this.bloom.enabled = false; this.slow = 0; }
    else if (this.slow > 90 && this.quality > 0.7) { this.quality = 0.75; this.resize(); this.slow = 0; }
  }
}
