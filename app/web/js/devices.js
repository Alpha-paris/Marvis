/* Devices page: Bluetooth (power, connect/disconnect), the glasses button, and home devices as tiles. */
import { api, el, toast } from './api.js';
import { state } from './state.js';
import { runCommand } from './assistant.js';

const $ = id => document.getElementById(id);
const TOGGLABLE = new Set(['light', 'switch', 'fan', 'input_boolean', 'media_player', 'cover', 'humidifier', 'vacuum']);
const ICON = {
  light: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
  switch: '<rect x="6" y="3" width="12" height="18" rx="3"/><circle cx="12" cy="9" r="2"/>',
  fan: '<circle cx="12" cy="12" r="1.6"/><path d="M12 10.4c0-4 1-7 3.5-7 2 0 2.2 3.3-3.5 7zM13.6 12c4 0 7 1 7 3.5 0 2-3.3 2.2-7-3.5zM12 13.6c0 4-1 7-3.5 7-2 0-2.2-3.3 3.5-7zM10.4 12c-4 0-7-1-7-3.5 0-2 3.3-2.2 7 3.5z"/>',
  cover: '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M4 8h16M4 13h16"/>',
  climate: '<path d="M10 14.5V5a2 2 0 1 1 4 0v9.5a4 4 0 1 1-4 0z"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7a4 4 0 0 1 8 0v3.5"/>',
  media_player: '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 20h8"/>',
  shortcut: '<path d="M13 3 5 13h6l-1 8 8-10h-6z"/>',
  bluetooth: '<path d="m7 7 10 10-5 4V3l5 4L7 17"/>',
  other: '<circle cx="12" cy="12" r="7"/>',
};
const svg = kind => `<svg viewBox="0 0 24 24">${ICON[kind] || ICON.other}</svg>`;

function tile({ name, kind, on, state: label, onTap, busy }) {
  const li = el('li');
  const b = el('button', `tile${on ? ' on' : ''}`);
  b.type = 'button';
  b.innerHTML = svg(kind);
  b.append(el('span', 'tile-name', name), el('span', 'tile-state', label || ''));
  if (onTap) b.addEventListener('click', async () => { b.classList.add('busy'); await onTap(); b.classList.remove('busy'); });
  else b.disabled = true;
  if (busy) b.classList.add('busy');
  li.append(b);
  return li;
}

const KIND_LABEL = { audio: 'Speaker / earbuds', glasses: 'Glasses', other: 'Device' };

function renderUse(bt) {
  const current = state.config.audio_out_name || '';
  const audio = (bt.devices || []).filter(d => d.kind !== 'other' || d.name === current);
  $('btUse').replaceChildren(el('option', '', 'This Mac (default)'), ...audio.map(d => {
    const o = el('option', '', `${d.name}${d.connected ? '' : ' (off)'}`); o.value = d.name; return o;
  }));
  $('btUse').firstChild.value = '';
  $('btUse').value = current;
}

function renderFound(found) {
  $('btFound').hidden = false;
  $('btFound').replaceChildren(...(found.length ? found.map(d => {
    const li = el('li');
    const b = el('div', 'tile static');
    b.innerHTML = svg('bluetooth');
    b.append(el('span', 'tile-name', d.name), el('span', 'tile-state', KIND_LABEL[d.kind] || 'Device'));
    const row = el('div', 'tile-actions');
    const pair = el('button', 'yes', 'Pair'); pair.type = 'button';
    pair.addEventListener('click', async () => {
      b.classList.add('busy'); pair.textContent = 'Pairing…';
      const r = await api('/api/bluetooth', 'POST', { op: 'pair', address: d.address });
      b.classList.remove('busy');
      if (!r.ok) { pair.textContent = 'Pair'; toast(r.error || 'Pairing failed. Put it in pairing mode.', 7000); return; }
      toast(`${d.name} connected ✓`, 2500);
      li.remove();
      if (r.bluetooth) renderBluetooth(r.bluetooth);
    });
    row.append(pair); b.append(row); li.append(b);
    return li;
  }) : [el('li', 'empty-row', 'Nothing new nearby. Put the speaker or glasses in pairing mode (hold the Bluetooth button until it blinks), then tap Find new again.')]));
}

function renderBluetooth(bt) {
  renderUse(bt);
  $('btNote').hidden = bt.available;
  $('btPower').disabled = !bt.available;
  $('btPower').checked = Boolean(bt.power);
  if (!bt.available) { $('btList').replaceChildren(); return; }
  if (!bt.devices.length) { $('btList').replaceChildren(el('li', 'empty-row', 'No paired devices yet.')); return; }
  const sorted = [...bt.devices].sort((a, b) => Number(b.connected) - Number(a.connected));
  $('btList').replaceChildren(...sorted.map(d => tile({
    name: d.name, kind: 'bluetooth', on: d.connected,
    state: (d.connected ? 'Connected' : 'Off') + (d.name === state.config.audio_out_name ? ' · Marvis' : ''),
    onTap: bt.power ? async () => {
      const r = await api('/api/bluetooth', 'POST', { op: 'connect', address: d.address, on: !d.connected });
      if (!r.ok) toast(r.error || 'It did not answer.');
      if (r.bluetooth) renderBluetooth(r.bluetooth);
    } : null,
  })));
}

function renderHome(home) {
  const items = [];
  for (const name of home.shortcuts || []) {
    items.push(tile({ name, kind: 'shortcut', state: 'Run', onTap: async () => {
      const r = await api('/api/home/run', 'POST', { name });
      toast(r.ok ? `${name} ✓` : (r.error || 'The shortcut failed.'), 2000);
    } }));
  }
  for (const d of home.ha_devices || []) {
    const on = ['on', 'open', 'playing', 'heat', 'cool', 'auto', 'cleaning'].includes(d.state);
    const label = d.domain === 'climate' && d.state ? d.state : d.state === 'unavailable' ? 'Offline' : on ? 'On' : 'Off';
    const can = TOGGLABLE.has(d.domain) && d.state !== 'unavailable';
    items.push(tile({ name: d.name, kind: ICON[d.domain] ? d.domain : 'other', on, state: d.domain === 'lock' ? d.state : label,
      onTap: can ? async () => {
        const r = await api('/api/home/toggle', 'POST', { id: d.id, on: !on });
        if (!r.ok) toast(r.error || 'That did not work.');
        loadDevices();
      } : null }));
  }
  $('homeSetup').hidden = Boolean(items.length);
  $('homeTiles').replaceChildren(...(items.length ? items : [el('li', 'empty-row', 'Nothing connected yet. Add Apple Home shortcuts or Home Assistant in Settings.')]));
}

function renderNearby(nearby, accepted) {
  const items = [];
  for (const c of nearby) {
    const li = el('li');
    const b = el('div', 'tile static');
    b.innerHTML = svg(c.kind === 'bluetooth' ? 'bluetooth' : c.kind === 'hue' || c.kind === 'wled' ? 'light' : 'switch');
    b.append(el('span', 'tile-name', c.name), el('span', 'tile-state', c.controllable ? c.label : (c.hint || c.label)));
    if (c.controllable) {
      const row = el('div', 'tile-actions');
      const yes = el('button', 'yes', 'Accept'), no = el('button', '', 'Ignore');
      yes.type = no.type = 'button';
      yes.addEventListener('click', async () => {
        b.classList.add('busy');
        const r = await api('/api/discover', 'POST', { op: 'accept', key: c.key });
        b.classList.remove('busy');
        toast(r.ok ? r.message : r.error, r.ok ? 2500 : 7000);
        if (r.ok) loadDevices();
      });
      no.addEventListener('click', async () => { await api('/api/discover', 'POST', { op: 'ignore', key: c.key }); li.remove(); });
      row.append(yes, no);
      b.append(row);
    }
    li.append(b);
    items.push(li);
  }
  for (const d of accepted) {
    const li = el('li');
    const b = el('div', 'tile static on');
    b.innerHTML = svg(d.kind === 'hue' || d.kind === 'wled' ? 'light' : 'switch');
    b.append(el('span', 'tile-name', d.name), el('span', 'tile-state', 'Connected'));
    const row = el('div', 'tile-actions');
    const forget = el('button', '', 'Forget');
    forget.type = 'button';
    forget.addEventListener('click', async () => { await api('/api/discover', 'POST', { op: 'forget', key: d.key }); loadDevices(); });
    row.append(forget); b.append(row); li.append(b);
    items.push(li);
  }
  $('nearTiles').replaceChildren(...(items.length ? items : [el('li', 'empty-row', 'Tap Scan to look for devices on your Wi-Fi and Bluetooth.')]));
}

async function renderMissions() {
  const r = await api('/api/missions');
  const list = r.missions || [];
  $('missionTiles').replaceChildren(...(list.length ? list.map(m => {
    const li = el('li');
    const b = el('div', 'tile static');
    b.innerHTML = svg('shortcut');
    b.append(el('span', 'tile-name', m.name), el('span', 'tile-state', `${m.steps.length} steps`));
    const row = el('div', 'tile-actions');
    const go = el('button', 'yes', 'Start'), del = el('button', '', 'Delete');
    go.type = del.type = 'button';
    go.addEventListener('click', () => { location.hash = '#assistant'; setTimeout(() => runCommand(m.name), 300); });
    del.addEventListener('click', async () => { await api('/api/missions', 'POST', { op: 'delete', name: m.name }); renderMissions(); });
    row.append(go, del); b.append(row); li.append(b);
    return li;
  }) : [el('li', 'empty-row', 'Ask for several things at once (“movie night”, “lights off and connect my speaker”), accept the plan, then say “save it as …”.')]));
}

async function loadSpeaker() {
  const s = await api('/api/speaker');
  if (!s || s.ok === false) return;
  $('smOn').checked = Boolean(s.enabled);
  $('smName').textContent = state.config.assistant_name || 'Marvis';
  for (const [id, list, cur] of [['smIn', s.devices.inputs, state.config.sm_input], ['smOut', s.devices.outputs, state.config.sm_output]]) {
    const opts = [el('option', '', 'Mac default'), ...list.map(n => { const o = el('option', '', n); o.value = n; return o; })];
    opts[0].value = '';
    if (cur && !list.includes(cur)) { const o = el('option', '', `${cur} (not connected)`); o.value = cur; opts.push(o); }
    $(id).replaceChildren(...opts);
    $(id).value = cur || '';
  }
  const line = s.installing ? 'Installing audio support (about a minute)…'
    : s.error ? `Problem: ${s.error}` : s.enabled ? (s.status || '') + (s.heard ? ` · last: “${s.heard}”` : '') : 'Off';
  $('smStatus').textContent = line;
  $('smStatus').className = `sm-status ${s.running ? 'on' : s.error ? 'bad' : ''}`;
  clearTimeout(loadSpeaker.t);
  if (!$('devices').hidden && (s.installing || s.running)) loadSpeaker.t = setTimeout(loadSpeaker, 3000);
}

export async function loadDevices() {
  loadSpeaker();
  $('btButton').checked = state.config.media_button !== false;
  const r = await api('/api/devices');
  if (!r || r.ok === false) { toast(r?.error || 'Could not read devices.'); return; }
  renderBluetooth(r.bluetooth);
  renderHome(r.home);
  renderNearby(r.nearby || [], r.accepted || []);
  renderMissions();
}

export function initDevices() {
  $('devRefresh').addEventListener('click', loadDevices);
  $('scanBtn').addEventListener('click', async () => {
    $('scanBtn').disabled = true; $('scanBtn').textContent = 'Scanning…';
    await api('/api/discover', 'POST', { op: 'scan', bluetooth: true });
    $('scanBtn').disabled = false; $('scanBtn').textContent = 'Scan';
    loadDevices();
  });
  $('btFind').addEventListener('click', async () => {
    $('btFind').disabled = true; $('btFind').textContent = 'Looking…';
    const r = await api('/api/bluetooth', 'POST', { op: 'scan', seconds: 8 });
    $('btFind').disabled = false; $('btFind').textContent = 'Find new';
    if (r.ok) renderFound(r.found || []); else toast(r.error || 'Bluetooth did not respond.');
  });
  $('btUse').addEventListener('change', async () => {
    const name = $('btUse').value;
    const r = await api('/api/bluetooth', 'POST', { op: 'use', name });
    if (!r.ok) { toast(r.error || 'That did not work.'); return; }
    state.config = r.config;
    document.dispatchEvent(new CustomEvent('config', { detail: r.config }));
    toast(name ? `Marvis now uses ${name} ✓` : 'Marvis uses this Mac.', 2500);
    if (r.bluetooth) renderBluetooth(r.bluetooth);
    loadSpeaker();
  });
  const smSave = async op => {
    const r = await api('/api/speaker', 'POST', { op, sm_input: $('smIn').value, sm_output: $('smOut').value });
    if (r.message) toast(r.message, 2500);
    const c = await api('/api/config');
    if (c && c.ok !== false) state.config = c;
    loadSpeaker();
  };
  $('smOn').addEventListener('change', () => smSave($('smOn').checked ? 'on' : 'off'));
  $('smIn').addEventListener('change', () => smSave($('smOn').checked ? 'on' : 'off'));
  $('smOut').addEventListener('change', () => smSave($('smOn').checked ? 'on' : 'off'));
  $('btPower').addEventListener('change', async () => {
    const r = await api('/api/bluetooth', 'POST', { op: 'power', on: $('btPower').checked });
    if (!r.ok) toast(r.error || 'Bluetooth did not respond.');
    if (r.bluetooth) renderBluetooth(r.bluetooth);
  });
  $('btButton').addEventListener('change', async () => {
    const r = await api('/api/config', 'POST', { media_button: $('btButton').checked });
    if (r.ok) { state.config = r.config; document.dispatchEvent(new CustomEvent('config', { detail: r.config })); }
  });
}
