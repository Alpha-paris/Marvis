/* Engines → AI models: download, choose, compare and delete local models (through Ollama on this Mac). */
import { api, el, toast } from './api.js';
import { state } from './state.js';

const $ = id => document.getElementById(id);
const sec = ms => `${(ms / 1000).toFixed(1)} s`;
let pollTimer = null, onChange = () => {};

function row(name, info, installed, hub) {
  const li = el('li', 'model-row');
  const inUse = hub.chat === name, sees = hub.vision === name;
  const head = el('div', 'model-head');
  head.append(el('b', '', info.label || name), el('span', 'model-tag', name));
  if (inUse) head.append(el('span', 'model-badge', 'conversation'));
  if (sees) head.append(el('span', 'model-badge', 'camera'));
  li.append(head, el('span', 'note', `${(installed?.size_gb || info.size_gb || 0).toFixed(1)} GB · ${info.note || ''}`));
  const actions = el('div', 'model-actions');
  const pulling = hub.pull?.running && hub.pull.name === name;
  if (pulling) {
    const bar = el('div', 'model-bar'); const fill = el('i'); fill.style.width = `${hub.pull.percent || 0}%`; bar.append(fill);
    actions.append(bar, el('span', 'note', `${hub.pull.percent ?? 0}%`));
  } else if (!installed) {
    const get = el('button', 'ghost small', 'Download'); get.type = 'button';
    get.addEventListener('click', async () => {
      const r = await api('/api/models/pull', 'POST', { name });
      if (!r.ok) toast(r.error); else loadHub();
    });
    actions.append(get);
  } else {
    if (!inUse) {
      const use = el('button', 'primary small', 'Use for conversation'); use.type = 'button';
      use.addEventListener('click', async () => {
        const update = { ollama_model: name };
        if (info.vision === false && !hub.installed.find(m => m.name === hub.vision)) update.vision_model = hub.chat;
        const r = await api('/api/config', 'POST', update);
        if (!r.ok) { toast(r.error); return; }
        state.config = r.config; document.dispatchEvent(new CustomEvent('config', { detail: r.config }));
        toast(`${info.label || name} now answers. ${info.vision === false ? 'The camera keeps using ' + r.config.vision_model + '.' : ''}`, 5000);
        loadHub(); onChange();
      });
      actions.append(use);
    }
    if (!inUse && !sees) {
      const del = el('button', 'ghost small danger', 'Delete'); del.type = 'button';
      del.addEventListener('click', async () => {
        if (!confirm(`Delete ${name} from this Mac? You can download it again later.`)) return;
        const r = await api('/api/models/delete', 'POST', { name });
        toast(r.ok ? r.message : r.error); loadHub(); onChange();
      });
      actions.append(del);
    }
  }
  li.append(actions);
  return li;
}

function renderCompare(st) {
  $('cmpBtn').disabled = Boolean(st.running);
  $('cmpStage').textContent = st.running ? `Testing… ${st.stage || ''}` : st.finished ? `Finished at ${st.finished}.` : '';
  const results = st.results || {};
  const names = Object.keys(results);
  if (!names.length) { $('cmpResult').replaceChildren(); return; }
  const table = el('div', 'cmp-grid');
  table.style.gridTemplateColumns = `150px repeat(${names.length}, minmax(0, 1fr))`;
  const cell = (text, cls = '') => table.append(el('div', `cmp-cell ${cls}`, text));
  cell('', 'h'); names.forEach(n => cell(n, 'h'));
  cell('First word'); names.forEach(n => cell(results[n].avg_first_ms != null ? sec(results[n].avg_first_ms) : '…', 'num'));
  cell('Full answer'); names.forEach(n => cell(results[n].avg_total_ms != null ? sec(results[n].avg_total_ms) : '…', 'num'));
  cell('Right answers'); names.forEach(n => cell(results[n].checked ? `${results[n].correct} / ${results[n].checked}` : '…', 'num'));
  const rows = results[names[0]].rows || [];
  rows.forEach((r, i) => {
    cell(r.question, 'q');
    names.forEach(n => {
      const x = (results[n].rows || [])[i];
      const c = el('div', 'cmp-cell ans');
      if (!x) c.textContent = '…';
      else if (x.error) c.textContent = x.error;
      else {
        c.append(el('span', `t${x.correct === false ? ' bad' : x.correct ? ' good' : ''}`, sec(x.total_ms)));
        c.append(el('span', '', x.answer || '(empty)'));
      }
      table.append(c);
    });
  });
  if (results[names[0]].error) cell(results[names[0]].error);
  $('cmpResult').replaceChildren(table);
}

export async function loadHub() {
  clearTimeout(pollTimer);
  const [hub, st] = await Promise.all([api('/api/models/hub'), api('/api/models/compare')]);
  if (!hub || hub.ok === false) return;
  $('hubFree').textContent = `${hub.free_gb} GB free`;
  const installed = new Map((hub.installed || []).map(m => [m.name, m]));
  const names = [...new Set([...Object.keys(hub.catalog), ...installed.keys()])];
  $('hubList').replaceChildren(...names.map(n => row(n, hub.catalog[n] || { label: n, vision: installed.get(n)?.vision }, installed.get(n), hub)));
  renderCompare(st || {});
  if (hub.pull?.running || st?.running) pollTimer = setTimeout(loadHub, 1500);
  else if (hub.pull?.error) toast(hub.pull.error, 7000);
}

export function initHub(refresh) {
  onChange = refresh || (() => {});
  $('cmpBtn').addEventListener('click', async () => {
    const hub = await api('/api/models/hub');
    const names = (hub.installed || []).map(m => m.name).filter(n => !/embed/i.test(n));
    const r = await api('/api/models/compare', 'POST', { names });
    if (!r.ok) { toast(r.error); return; }
    loadHub();
  });
}
