/* Home dashboard: glasses-view preview, quick actions, engine gauges, speed, activity, memory. */
import { api, el, ms } from './api.js';
import { isTalking, runCommand, startTalking } from './assistant.js';
import { state } from './state.js';

const $ = id => document.getElementById(id);
const LANG = code => (state.languages.find(l => l.code === code)?.name || code || '').toUpperCase().slice(0, 3);
let timer = null;

/* ------------------------------------------------------------ clock + battery */
function tick() {
  const now = new Date();
  const time = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  $('dClock').textContent = time;
  $('hTime').textContent = time;
  $('dDate').textContent = now.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' });
}

async function battery() {
  try {
    const b = await navigator.getBattery();
    const show = () => { $('hBattery').textContent = `${b.charging ? '⚡' : '◐'} ${Math.round(b.level * 100)}%`; };
    show();
    b.addEventListener('levelchange', show);
    b.addEventListener('chargingchange', show);
  } catch { $('hBattery').textContent = ''; }
}

/* ------------------------------------------------------------ glasses view */
function onHud({ detail }) {
  if (detail.kind === 'translation') {
    $('hHeard').textContent = detail.heard || '';
    $('hLine').textContent = detail.text;
    $('hLine').className = 'hud-line translation';
    $('hMode').textContent = `Translate ${LANG(detail.from)} → ${LANG(detail.to)}`;
    return;
  }
  if (detail.kind === 'user') { $('hHeard').textContent = detail.text; return; }
  if (detail.kind === 'soft') return;
  $('hLine').textContent = detail.text;
  $('hLine').className = 'hud-line';
  $('hMode').textContent = 'Assistant';
}

function onCamera({ detail }) {
  const video = $('dCam');
  if (detail.on && detail.stream) { video.srcObject = detail.stream; video.play().catch(() => {}); }
  else video.srcObject = null;
  document.querySelector('.dash-view').classList.toggle('cam', Boolean(detail.on));
  document.querySelector('[data-run="open the camera"]').classList.toggle('on', Boolean(detail.on));
}

/* ------------------------------------------------------------ gauges */
function gauge(label, value, max, text, level = 'ok') {
  const r = 26, c = 2 * Math.PI * r, frac = Math.max(0, Math.min(1, value / max));
  const wrap = el('div', `gauge ${level}`);
  wrap.innerHTML = `<svg viewBox="0 0 64 64" aria-hidden="true"><circle class="track" cx="32" cy="32" r="${r}" fill="none" stroke-width="5"/>
    <circle class="val" cx="32" cy="32" r="${r}" fill="none" stroke-width="5" stroke-linecap="round" transform="rotate(-90 32 32)"
      stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${(c * (1 - frac)).toFixed(1)}"/></svg>`;
  wrap.append(el('b', '', text), el('small', '', label));
  return wrap;
}

async function engines() {
  const [h, d] = await Promise.all([api('/api/health'), api('/api/diag')]);
  if (!h || h.ok === false) return;
  const loaded = (d.running || [])[0];
  const mem = d.memory_free_percent;
  $('dGauges').replaceChildren(
    gauge(loaded ? `${loaded.name} in memory` : `${h.ollama_model} not loaded`, loaded ? loaded.gpu_percent : 0, 100,
      loaded ? `${loaded.gpu_percent}% GPU` : 'off', loaded ? (loaded.gpu_percent < 100 ? 'warn' : 'ok') : 'bad'),
    gauge('Memory free', mem ?? 0, 100, mem == null ? '—' : `${mem}%`, mem == null ? 'ok' : mem < 12 ? 'bad' : mem < 25 ? 'warn' : 'ok'),
    gauge('Disk free', Math.min(50, d.free_disk_gb || 0), 50, `${Math.round(d.free_disk_gb || 0)} GB`, d.free_disk_gb < 5 ? 'bad' : d.free_disk_gb < 10 ? 'warn' : 'ok'),
    gauge(h.whisper_resident ? 'Whisper loaded' : 'Whisper ready', h.whisper_cli_exists ? 100 : 0, 100, h.whisper_cli_exists ? 'ready' : 'missing',
      h.whisper_cli_exists ? 'ok' : 'bad'),
  );
  $('dTip').textContent = (d.tips || [])[0] || 'Everything runs on this Mac. No internet is used.';
  const model = $('dModel');
  model.className = `badge ${h.ollama_model_available ? 'ok' : 'bad'}`;
  model.lastChild.textContent = h.ollama_model_available ? h.ollama_model : 'Qwen offline';
  const off = $('dOffline');
  off.className = 'badge ok';
  off.lastChild.textContent = navigator.onLine ? 'Local · internet not needed' : 'Offline · running locally';
}

/* ------------------------------------------------------------ speed chart */
function speed(items) {
  const turns = items.filter(i => i.timing && i.timing.total_ms != null && i.model !== 'instant command').slice(0, 20).reverse();
  const instant = items.slice(0, 50).filter(i => i.model === 'instant command').length;
  const svg = $('dSpark');
  const W = 320, H = 110, pad = 14, right = 34;
  const max = Math.max(3000, ...turns.map(t => t.timing.total_ms));
  const x = i => pad + (turns.length < 2 ? 0 : i * (W - pad - right) / (turns.length - 1));
  const y = v => H - pad - (v / max) * (H - pad * 2);
  const line = key => turns.map((t, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(t.timing[key] || 0).toFixed(1)}`).join(' ');
  const grid = [0, .5, 1].map(f => `<line class="grid" x1="${pad}" x2="${W - right}" y1="${y(max * f)}" y2="${y(max * f)}"/>
    <text x="${W - right + 6}" y="${y(max * f) + 3}">${f ? (max * f / 1000).toFixed(1) + 's' : '0'}</text>`).join('');
  svg.innerHTML = turns.length
    ? `${grid}<path class="area" d="${line('first_token_ms')} L${x(turns.length - 1)} ${y(0)} L${x(0)} ${y(0)} Z"/>
       <path class="total" d="${line('total_ms')}"/><path class="first" d="${line('first_token_ms')}"/>`
    : `<text x="${W / 2}" y="${H / 2}" text-anchor="middle">Ask a question to see response times</text>`;
  const avg = key => turns.length ? Math.round(turns.reduce((s, t) => s + (t.timing[key] || 0), 0) / turns.length) : null;
  const stats = [[ms(avg('first_token_ms')), 'avg first word'], [ms(avg('total_ms')), 'avg full reply'], [String(instant), 'instant commands']];
  $('dSpeedStats').replaceChildren(...stats.map(([v, l]) => { const d = el('div'); d.append(el('b', '', v), el('span', '', l)); return d; }));
}

/* ------------------------------------------------------------ feed + memory */
function feed(items) {
  const list = $('dFeed');
  const recent = items.slice(0, 8);
  if (!recent.length) { list.replaceChildren(el('li', '', 'Nothing yet. Tap Talk and say hello.')); return; }
  list.replaceChildren(...recent.map(item => {
    const li = el('li');
    const t = el('time', '', new Date(item.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
    const body = el('div');
    const q = el('p', 'q');
    for (const a of item.actions || []) q.append(el('span', 'chip-act', a.name.replace(/_/g, ' ')));
    q.append(item.input || '');
    body.append(q, el('p', '', item.output || ''));
    li.append(t, body);
    return li;
  }));
}

async function memory() {
  const data = await api('/api/memory');
  const facts = Array.isArray(data.facts) ? data.facts.slice(-12).reverse() : [];
  $('dFacts').replaceChildren(...(facts.length ? facts.map(f => el('li', '', f.fact)) : [el('li', 'none', 'Nothing saved yet. Try "remember my car is on level 2".')]));
}

export async function refreshHome() {
  const items = await api('/api/history');
  if (Array.isArray(items)) { speed(items); feed(items); }
  engines();
  memory();
}

export function homeVisible(visible) {
  clearInterval(timer);
  if (visible) { refreshHome(); timer = setInterval(refreshHome, 10000); }
}

export function initHome(go) {
  tick();
  setInterval(tick, 1000);
  battery();
  document.addEventListener('hud', onHud);
  document.addEventListener('camera', onCamera);
  document.addEventListener('rec', e => { $('hRec').hidden = !e.detail.on; });
  document.querySelectorAll('[data-go]').forEach(b => b.addEventListener('click', () => go(b.dataset.go)));
  document.querySelectorAll('[data-run]').forEach(button => button.addEventListener('click', async () => {
    const run = button.dataset.run;
    if (run === 'talk') {
      startTalking();
      button.querySelector('span').textContent = 'Listening';
      setTimeout(() => { button.querySelector('span').textContent = isTalking() ? 'Listening' : 'Talk'; }, 1500);
      return;
    }
    if (run === 'start translation') { go('translate'); return; }
    button.classList.add('busy');
    try { await runCommand(run); } finally { button.classList.remove('busy'); setTimeout(refreshHome, 800); }
  }));
}
