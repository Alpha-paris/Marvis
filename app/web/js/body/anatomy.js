/* Anatomy of Marvis's hologram body, built from scratch as points of light.
   No image and no model file: every point is generated here from simple anatomical shapes
   (head, neck, torso with ribs and spine, arms, hands, fingers) plus glowing veins.
   Units: metres, Y up, origin at the pelvis, the body faces +Z (toward the viewer).
   Every point and vein vertex belongs to one or two bones, so the rig moves it smoothly. */

export const FINGERS = ['thumb', 'index', 'middle', 'ring', 'pinky'];
const FINGER_DIR = [[0.6, -0.7, 0.35], [0.14, -1, 0], [0.03, -1, 0], [-0.08, -1, 0], [-0.16, -1, 0]];
const FINGER_LEN = [0.06, 0.085, 0.092, 0.08, 0.065];

const COL = {
  skin: [0.42, 0.72, 1.0],
  cyan: [0.55, 0.93, 1.0],
  white: [0.85, 1.0, 1.0],
  violet: [0.72, 0.62, 1.0],
  copper: [1.0, 0.62, 0.32],
  gold: [1.0, 0.78, 0.42],
  iris: [0.6, 0.92, 1.0],
  lip: [1.0, 0.5, 0.45],
};

/* Seeded random numbers (mulberry32): the same body every time. */
function rand(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const mul = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = a => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
const clamp01 = x => Math.min(1, Math.max(0, x));
const smooth = (a, b, x) => { const t = clamp01((x - a) / (b - a)); return t * t * (3 - 2 * t); };

/* Piecewise-linear profile: value at height y from a [[y, value], ...] table. */
function profile(table, y) {
  if (y <= table[0][0]) return table[0][1];
  for (let i = 0; i < table.length - 1; i++) {
    const [y0, v0] = table[i], [y1, v1] = table[i + 1];
    if (y <= y1) return v0 + (v1 - v0) * ((y - y0) / (y1 - y0));
  }
  return table[table.length - 1][1];
}
const TORSO_WIDTH = [[0.92, 0.12], [1.0, 0.135], [1.08, 0.13], [1.2, 0.165], [1.3, 0.18], [1.38, 0.17], [1.43, 0.095], [1.47, 0.055]];
const TORSO_DEPTH = [[0.92, 0.085], [1.08, 0.095], [1.2, 0.12], [1.3, 0.125], [1.38, 0.1], [1.47, 0.055]];
const width = y => profile(TORSO_WIDTH, y);
const depth = y => profile(TORSO_DEPTH, y);

/* ------------------------------------------------------------------ bones */
/* The skeleton, in bind (rest) pose. parent = -1 for the root. */
export function buildBones() {
  const list = [];
  const bone = (name, parent, bind) => list.push({ name, parent: parent == null ? -1 : list.findIndex(b => b.name === parent), bind });
  bone('pelvis', null, [0, 0.95, 0]);
  bone('spine', 'pelvis', [0, 1.02, 0]);
  bone('chest', 'spine', [0, 1.2, 0]);
  bone('neck', 'chest', [0, 1.44, 0]);
  bone('head', 'neck', [0, 1.56, 0]);
  bone('jaw', 'head', [0, 1.555, -0.02]);
  bone('eyeL', 'head', [-0.035, 1.635, 0.1]);
  bone('eyeR', 'head', [0.035, 1.635, 0.1]);
  for (const side of ['L', 'R']) {
    const x = side === 'L' ? -1 : 1;
    bone('arm' + side, 'chest', [0.2 * x, 1.38, 0]);
    bone('fore' + side, 'arm' + side, [0.27 * x, 1.12, 0.02]);
    bone('hand' + side, 'fore' + side, [0.31 * x, 0.88, 0.05]);
    FINGERS.forEach((f, i) => bone(f + side, 'hand' + side, fingerBase(x, i)));
  }
  return list;
}
function fingerBase(x, i) {
  return i === 0 ? [0.335 * x, 0.86, 0.075] : [(0.3 + 0.016 * (i - 1)) * x, 0.84, 0.05];
}
const BONES = buildBones();
export const BONE = Object.fromEntries(BONES.map((b, i) => [b.name, i]));

/* Which bones move a torso point at height y: returns [bone A, bone B, weight of A]. */
function torsoBones(y) {
  if (y < 1.03) return [BONE.pelvis, BONE.spine, 1 - smooth(0.98, 1.03, y)];
  if (y < 1.17) return [BONE.spine, BONE.chest, 1 - smooth(1.12, 1.17, y)];
  return [BONE.chest, BONE.chest, 1];
}

/* ------------------------------------------------------------------ storage */
const ZERO = [0, 0, 0];
const makePoints = () => ({ pos: [], nrm: [], col: [], size: [], glow: [], bone: [], w: [], seed: [], open: [], spread: [], pucker: [], lid: [], smile: [], brow: [] });
const makeLines = () => ({ pos: [], col: [], bone: [], w: [], phase: [] });

/* One point of light. d = how the expressions move it (open, spread, pucker, lid, smile, brow). */
function point(P, pos, nrm, col, size, glow, b0, b1, w0, d = {}, seed = [0, 0]) {
  P.pos.push(...pos); P.nrm.push(...nrm); P.col.push(...col); P.size.push(size); P.glow.push(glow);
  P.bone.push(b0, b1); P.w.push(w0, 1 - w0); P.seed.push(seed[0], seed[1], 0);
  P.open.push(...(d.open || ZERO)); P.spread.push(...(d.spread || ZERO)); P.pucker.push(...(d.pucker || ZERO));
  P.lid.push(...(d.lid || ZERO)); P.smile.push(...(d.smile || ZERO)); P.brow.push(...(d.brow || ZERO));
}
/* One vertex of a glowing vein (lines are drawn between consecutive vertices). */
function vein(L, pos, col, b0, b1, w0, phase) {
  L.pos.push(...pos); L.col.push(...col); L.bone.push(b0, b1); L.w.push(w0, 1 - w0); L.phase.push(phase);
}

/* A point on a tube from A to B (radius rOf(t)), at position t along it and angle th around it. */
function tubePoint(A, B, t, th, r) {
  const axis = norm(sub(B, A));
  const ref = Math.abs(axis[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0];
  const u = norm(cross(axis, ref)), v = cross(axis, u);
  const dir = add(mul(u, Math.cos(th)), mul(v, Math.sin(th)));
  return { pos: add(add(A, mul(sub(B, A), t)), mul(dir, r)), nrm: dir };
}

/* Points on the skin of a tube. Near its end (joint) they share weight with the next bone. */
function tubeSkin(P, rnd, A, B, rOf, n, o) {
  for (let i = 0; i < n; i++) {
    const t = rnd(), th = rnd() * Math.PI * 2;
    const { pos, nrm } = tubePoint(A, B, t, th, rOf(t));
    const s = o.b1 === o.b0 ? 0 : smooth(o.joint ?? 0.82, 1, t);
    point(P, pos, nrm, o.col, o.size, o.glow || 0, o.b0, o.b1 ?? o.b0, 1 - s);
  }
}

/* A glowing vein along a tube: one line from the start to the end, at angle th. */
function tubeVein(L, A, B, rOf, th, n, o) {
  const verts = [];
  for (let k = 0; k <= n; k++) {
    const t = k / n;
    const { pos } = tubePoint(A, B, t, th, rOf(t) * 1.03);
    const s = o.b1 === o.b0 ? 0 : smooth(o.joint ?? 0.82, 1, t);
    verts.push({ pos, b: [o.b0, o.b1 ?? o.b0, 1 - s], phase: (o.phase || 0) + t });
  }
  for (let k = 0; k < n; k++) {
    for (const v of [verts[k], verts[k + 1]]) vein(L, v.pos, o.col, v.b[0], v.b[1], v.b[2], v.phase);
  }
}

/* ------------------------------------------------------------------ body */
export function buildAnatomy(seed = 11) {
  const rnd = rand(seed);
  const P = makePoints(), L = makeLines();
  const HEAD_C = [0, 1.63, 0], HEAD_R = [0.093, 0.115, 0.1];

  /* Head: a skull of points. The front-lower part is the jaw (it moves when Marvis speaks). */
  for (let i = 0; i < 3200; i++) {
    const u = rnd() * 2 - 1, ph = rnd() * Math.PI * 2, q = Math.sqrt(1 - u * u);
    const dir = [q * Math.cos(ph), u, q * Math.sin(ph)];
    const pos = [HEAD_C[0] + dir[0] * HEAD_R[0], HEAD_C[1] + dir[1] * HEAD_R[1], HEAD_C[2] + dir[2] * HEAD_R[2]];
    const nrm = norm([dir[0] / HEAD_R[0], dir[1] / HEAD_R[1], dir[2] / HEAD_R[2]]);
    const [x, y, z] = pos;
    const wj = z > -0.02 ? 1 - smooth(1.56, 1.6, y) : 0;
    const smile = [0, 0, 0], brow = [0, 0, 0];
    if (z > 0.03 && y > 1.52 && y < 1.62) {                      // cheeks lift when smiling
      const wx = smooth(0.02, 0.07, Math.abs(x)), wy = Math.exp(-((y - 1.57) ** 2) / 0.0008);
      smile[0] = Math.sign(x) * 0.003 * wx * wy; smile[1] = 0.003 * wy * wx;
    }
    if (z > 0.04 && y > 1.655 && y < 1.7 && Math.abs(x) > 0.012) {   // brows raise or frown
      const wb = Math.exp(-((y - 1.675) ** 2) / 0.00025) * smooth(0.012, 0.03, Math.abs(x));
      brow[0] = -Math.sign(x) * 0.002 * wb; brow[1] = 0.003 * wb;
    }
    point(P, pos, nrm, COL.skin, 0.0046, 0, BONE.jaw, BONE.head, wj, { smile, brow });
  }

  /* Lips: a ring around the mouth. Lower lip belongs to the jaw, so it drops when speaking. */
  for (let k = 0; k < 56; k++) {
    const ph = (k / 56) * Math.PI * 2, c = Math.cos(ph), s = Math.sin(ph);
    const pos = [0.022 * c, 1.555 + 0.005 * s - (s < 0 ? 0.0025 : 0), 0.092];   // lower lip a little apart: a faint, ready smile
    const wc = c * c;
    const lower = s < 0;
    point(P, pos, [0, 0, 1], COL.lip, 0.0058, 0.8, lower ? BONE.jaw : BONE.head, lower ? BONE.jaw : BONE.head, 1, {
      open: [0, lower ? -0.0035 : 0.0015, 0],
      spread: [Math.sign(c) * 0.003 * wc, 0, 0],
      pucker: [-pos[0] * 0.35, 0, 0.001],
      smile: [0, 0.002 * wc, 0],
    });
  }

  /* Eyes: glowing ice-blue irises with a dark pupil and a catchlight; almond lids and fine lashes. */
  for (const side of [-1, 1]) {
    const eye = [side * 0.035, 1.635, 0.1], eb = side < 0 ? BONE.eyeL : BONE.eyeR;
    for (let k = 0; k < 70; k++) {
      const dir = norm([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]);
      point(P, add(eye, mul(dir, 0.016)), dir, COL.white, 0.0045, 0.45, eb, eb, 1);
    }
    for (let k = 0; k < 44; k++) {                                  // iris ring
      const ph = (k / 44) * Math.PI * 2;
      point(P, [eye[0] + 0.0088 * Math.cos(ph), eye[1] + 0.0088 * Math.sin(ph), 0.112], [0, 0, 1], COL.iris, 0.0046, 1.2, eb, eb, 1);
    }
    for (let k = 0; k < 26; k++) {                                  // iris fill, the pupil stays dark
      const ph = rnd() * Math.PI * 2, r = 0.0035 + 0.0053 * Math.sqrt(rnd());
      point(P, [eye[0] + r * Math.cos(ph), eye[1] + r * Math.sin(ph), 0.112], [0, 0, 1], COL.iris, 0.0042, 0.6, eb, eb, 1);
    }
    point(P, [eye[0] + side * 0.003, eye[1] + 0.003, 0.116], [0, 0, 1], COL.white, 0.0055, 1.6, eb, eb, 1);   // catchlight
    for (let k = 0; k < 36; k++) {                                  // eyelid rim: closes on a blink
      const ph = (k / 36) * Math.PI * 2, c = Math.cos(ph), s = Math.sin(ph);
      const pos = [eye[0] + 0.026 * c, eye[1] + 0.012 * s, 0.099];
      point(P, pos, [0, 0, 1], COL.cyan, 0.0055, 0.35, BONE.head, BONE.head, 1,
        { lid: s > 0 ? [0, -0.012 * s, 0] : [0, 0.003 * -s, 0] });
    }
    for (let k = 0; k < 12; k++) {                                  // fine lashes on the upper lid
      const ph = (0.12 + 0.76 * (k / 11)) * Math.PI, c = Math.cos(ph), s = Math.sin(ph);
      for (let m = 0; m < 3; m++) {
        const pos = [eye[0] + 0.026 * c * 1.05 + c * 0.004 * m, eye[1] + 0.012 * s * 1.05 + s * 0.004 * m, 0.1];
        point(P, pos, [0, 0, 1], COL.cyan, 0.0034, 0.5, BONE.head, BONE.head, 1, { lid: [0, -0.012 * s * 1.05, 0] });
      }
    }
  }

  /* Ears: a rim and an inner shell on each side of the head. */
  for (const side of [-1, 1]) {
    for (let k = 0; k < 70; k++) {
      const th = (k / 70) * Math.PI * 2, rr = 0.028 + 0.004 * rnd();
      point(P, [side * 0.098, 1.61 + rr * Math.cos(th), -0.008 + rr * 0.6 * Math.sin(th)], [side, 0, 0], COL.skin, 0.0056, 0.25, BONE.head, BONE.head, 1);
    }
    for (let k = 0; k < 24; k++) {
      const th = rnd() * Math.PI * 2, rr = 0.012 * Math.sqrt(rnd());
      point(P, [side * 0.1, 1.61 + rr * Math.cos(th), -0.008 + rr * 0.6 * Math.sin(th)], [side, 0, 0], COL.skin, 0.0046, 0.2, BONE.head, BONE.head, 1);
    }
  }

  /* Warm gold glow on the cheeks (a sign of life). */
  for (const side of [-1, 1]) {
    for (let k = 0; k < 60; k++) {
      const dir = norm([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]);
      point(P, add([side * 0.055, 1.575, 0.07], mul(dir, 0.018)), dir, COL.gold, 0.0046, 0.7, BONE.head, BONE.head, 1);
    }
  }

  /* A faint ripple of light in front of the lips, as if about to speak. */
  for (let k = 0; k < 30; k++) {
    const ph = (k / 30) * Math.PI * 2, r = 0.036 + 0.004 * Math.sin(3 * ph);
    point(P, [r * Math.cos(ph) * 1.3, 1.553 + r * 0.45 * Math.sin(ph), 0.118], [0, 0, 1], COL.cyan, 0.0040, 0.25, BONE.head, BONE.head, 1);
  }

  /* Hair: fine strands of light that fall from the crown past the ears (not over the forehead). */
  for (let k = 0; k < 500; k++) {
    const ph = rnd() * Math.PI * 2, u = 0.25 + rnd() * 0.75, q = Math.sqrt(1 - u * u);
    const dir = [q * Math.cos(ph), u, q * Math.sin(ph)];
    if (dir[2] > 0.55 && dir[1] < 0.75) continue;
    for (let m = 0; m < 5; m++) {
      const t = m / 4, wave = 0.006 * Math.sin(t * 5 + ph * 4);
      const pos = [
        HEAD_C[0] + dir[0] * HEAD_R[0] * (1 + 0.05 * t) + (dir[0] >= 0 ? 0.012 : -0.012) * t + wave,
        HEAD_C[1] + dir[1] * HEAD_R[1] * (1 + 0.05 * t) - 0.12 * t * t,
        HEAD_C[2] + dir[2] * HEAD_R[2] * (1 + 0.05 * t) - 0.03 * t * t,
      ];
      point(P, pos, dir, COL.cyan, 0.0036, 0.3, BONE.head, BONE.head, 1);
    }
  }

  /* Neck: a short tube that meets the head. */
  tubeSkin(P, rnd, [0, 1.42, 0], [0, 1.58, 0], t => 0.05 - 0.005 * t, 500,
    { b0: BONE.neck, b1: BONE.head, joint: 0.75, col: COL.skin, size: 0.0062 });

  /* Torso: the surface of the chest, waist and pelvis (surface points, dissolving at the bottom). */
  for (let i = 0; i < 6500; i++) {
    const y = 0.92 + rnd() * 0.51, th = rnd() * Math.PI * 2;
    const w = width(y), d = depth(y);
    const pos = [w * Math.cos(th), y, d * Math.sin(th)];
    const nrm = norm([Math.cos(th) / w, 0, Math.sin(th) / d]);
    const [b0, b1, w0] = torsoBones(y);
    point(P, pos, nrm, COL.skin, 0.0052, 0, b0, b1, w0);
  }

  /* Spine: a column of glowing vertebrae down the back (seen from behind only). */
  for (let y = 0.98; y <= 1.46; y += 0.03) {
    const [b0, b1, w0] = torsoBones(y);
    const z = -depth(y) * 0.85;
    for (let j = 0; j < 6; j++) {
      const th = (j / 6) * Math.PI * 2;
      point(P, [0.012 * Math.cos(th), y + 0.006 * Math.sin(th), z + 0.012 * Math.sin(th)], [0, 0, -1], COL.violet, 0.0075, 0.7, b0, b1, w0);
    }
  }

  /* The heart of light: a warm gold glow behind the chest. body.js pulses it like a heartbeat (aSeed.z). */
  const heartStart = P.pos.length / 3;
  for (let k = 0; k < 120; k++) {
    const dir = norm([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]);
    point(P, add([0, 1.22, 0.13], mul(dir, 0.032)), dir, COL.gold, 0.0085, 1.0, BONE.chest, BONE.chest, 1);
  }
  for (let i = heartStart; i < P.pos.length / 3; i++) P.seed[i * 3 + 2] = 1;   // seed.z = 1 marks the heart

  /* Arms: upper arm and forearm (tubes), with a shoulder cap, and hands with five fingers each. */
  for (const side of ['L', 'R']) {
    const x = side === 'L' ? -1 : 1;
    const S = [0.2 * x, 1.38, 0], E = [0.27 * x, 1.12, 0.02], W = [0.31 * x, 0.88, 0.05];
    const upper = { A: S, B: E, rOf: t => 0.052 - 0.012 * t }, fore = { A: E, B: W, rOf: t => 0.04 - 0.013 * t };
    const arm = BONE['arm' + side], fa = BONE['fore' + side], hand = BONE['hand' + side];

    tubeSkin(P, rnd, upper.A, upper.B, upper.rOf, 1200, { b0: arm, b1: fa, joint: 0.82, col: COL.skin, size: 0.0052 });
    tubeSkin(P, rnd, fore.A, fore.B, fore.rOf, 1000, { b0: fa, b1: hand, joint: 0.82, col: COL.skin, size: 0.0052 });
    for (let k = 0; k < 60; k++) {                              // shoulder cap
      const dir = norm([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]);
      point(P, add(S, mul(dir, 0.056)), dir, COL.skin, 0.0062, 0, arm, arm, 1);
    }

    // palm: a flattened ball
    const palm = add(W, [0, -0.045, 0.01]);
    for (let k = 0; k < 220; k++) {
      const dir = norm([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]);
      const pos = [palm[0] + dir[0] * 0.03, palm[1] + dir[1] * 0.044, palm[2] + dir[2] * 0.013];
      point(P, pos, dir, COL.skin, 0.006, 0, hand, hand, 1);
    }
    // fingers
    FINGERS.forEach((f, i) => {
      const base = fingerBase(x, i);
      const d = norm([FINGER_DIR[i][0] * x, FINGER_DIR[i][1], FINGER_DIR[i][2]]);
      const end = add(base, mul(d, FINGER_LEN[i]));
      const fb = BONE[f + side];
      tubeSkin(P, rnd, base, end, t => 0.0105 - 0.004 * t, 60, { b0: fb, b1: fb, col: COL.skin, size: 0.006 });
    });

    // glowing veins along the arm, copper and cyan
    for (let j = 0; j < 9; j++) {
      const th = (j / 9) * Math.PI * 2, copper = j % 3 === 0;
      const col = copper ? COL.copper : COL.cyan;
      tubeVein(L, upper.A, upper.B, upper.rOf, th, 12, { b0: arm, b1: fa, joint: 0.82, col, phase: j * 0.13 });
      tubeVein(L, fore.A, fore.B, fore.rOf, th, 12, { b0: fa, b1: hand, joint: 0.82, col, phase: j * 0.13 + 0.5 });
    }
  }

  /* Veins across the torso: longitudinal lines that follow the body. */
  for (let j = 0; j < 12; j++) {
    const th = (j / 12) * Math.PI * 2, col = j % 4 === 0 ? COL.copper : COL.cyan;
    let prev = null;
    for (let k = 0; k <= 16; k++) {
      const y = 0.94 + (k / 16) * 0.48;
      const w = width(y), d = depth(y);
      const pos = [w * Math.cos(th) * 1.012, y, d * Math.sin(th) * 1.012];
      const [b0, b1, w0] = torsoBones(y);
      if (prev) { vein(L, prev.pos, col, prev.b[0], prev.b[1], prev.b[2], prev.phase); vein(L, pos, col, b0, b1, w0, prev.phase + 0.06); }
      prev = { pos, b: [b0, b1, w0], phase: j * 0.1 + k * 0.06 };
    }
  }

  /* Veins over the head: meridians from the jaw to the crown. */
  for (let j = 0; j < 6; j++) {
    const ph = (j / 6) * Math.PI * 2;
    let prev = null;
    for (let k = 0; k <= 14; k++) {
      const u = -0.85 + (k / 14) * 1.75, q = Math.sqrt(1 - u * u);
      const pos = [HEAD_C[0] + HEAD_R[0] * q * Math.cos(ph) * 1.02, HEAD_C[1] + HEAD_R[1] * u * 1.02, HEAD_C[2] + HEAD_R[2] * q * Math.sin(ph) * 1.02];
      if (prev) { vein(L, prev, COL.cyan, BONE.head, BONE.head, 1, j * 0.2); vein(L, pos, COL.cyan, BONE.head, BONE.head, 1, j * 0.2 + 0.1); }
      prev = pos;
    }
  }

  /* Floating motes around the body (they rise slowly; seed.x = 1 marks them). */
  for (let k = 0; k < 500; k++) {
    point(P, [(rnd() - 0.5) * 1.3, 0, (rnd() - 0.5) * 0.6], [0, 0, 1], COL.cyan, 0.0055, 0, BONE.pelvis, BONE.pelvis, 1, {}, [1, rnd()]);
  }

  return { bones: BONES, points: P, lines: L };
}
