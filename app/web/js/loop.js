/* Smart loop panel: how each part of Marvis is doing, how fast it is, and what the loop repaired. */
import { api, el } from './api.js';

const $ = id => document.getElementById(id);
const NAMES = { brain: 'Brain', ears: 'Ears', voice: 'Voice', internet: 'Internet', memory: 'Memory' };
const SPEED = { brain: 'brain_first_ms', ears: 'ears_ms', voice: 'voice_ms' };

function secs(ms) { return ms == null ? '' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`; }

function render(s) {
  const parts = s.parts || {};
  const keys = Object.keys(NAMES).filter(k => parts[k]);
  $('loopParts').replaceChildren(...(keys.length ? keys.map(k => {
    const p = parts[k];
    const chip = el('div', `loop-part ${p.ok ? 'ok' : 'bad'}`);
    const speed = SPEED[k] ? secs(s.speed?.[SPEED[k]]) : '';
    chip.append(el('i'), el('b', '', NAMES[k]), el('span', '', p.say), ...(speed ? [el('em', '', speed)] : []));
    return chip;
  }) : [el('p', 'note', 'First check runs 30 seconds after start…')]));
  const ev = s.events || [];
  $('loopEvents').replaceChildren(...ev.slice(0, 4).map(e => el('li', '', `${e.at} · ${e.text}`)));
  $('loopEvents').hidden = !ev.length;
  $('loopState').textContent = s.all_ok ? 'All good' : (keys.length ? 'Repairing' : '');
  $('loopState').className = `loop-state ${s.all_ok ? 'ok' : 'warn'}`;
}

export async function loadLoop() {
  const s = await api('/api/loop');
  if (s && s.ok !== false) render(s);
}

export function initLoop() {
  $('loopCheck').addEventListener('click', async () => {
    $('loopCheck').disabled = true;
    const s = await api('/api/loop', 'POST', {});
    $('loopCheck').disabled = false;
    if (s.ok) render(s);
  });
}
