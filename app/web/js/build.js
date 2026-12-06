/* Build page: projects Marvis wrote, their files, the last run, and Run / Improve / Open / Delete. */
import { api, el, toast } from './api.js';

const $ = id => document.getElementById(id);
let current = null, poll = null, fileIndex = 0;

function status(p) {
  if (p.building) return ['building', p.stage || 'Building…'];
  if (p.ok === true) return ['ok', 'Runs'];
  if (p.ok === false) return ['bad', 'Fails'];
  return ['', ''];
}

async function list() {
  const r = await api('/api/builds');
  const items = r.projects || [];
  $('projList').replaceChildren(...(items.length ? items.map(p => {
    const li = el('li');
    const b = el('button', `proj${p.name === current ? ' on' : ''}`);
    b.type = 'button';
    const [cls, text] = status(p);
    b.append(el('b', '', p.name), el('span', `pd-status ${cls}`, text), el('span', 'note', p.request.slice(0, 90)));
    b.addEventListener('click', () => open(p.name));
    li.append(b);
    return li;
  }) : [el('li', 'empty-row', 'Nothing built yet. Ask for a program above or by voice.')]));
  clearTimeout(poll);
  if (items.some(p => p.building)) poll = setTimeout(() => { list(); if (current) open(current, true); }, 2500);
}

async function open(name, quiet = false) {
  current = name;
  const d = await api('/api/build', 'POST', { op: 'detail', name });
  if (!d.ok) { $('projDetail').hidden = true; return; }
  $('projDetail').hidden = false;
  $('pdName').textContent = d.name;
  const building = d.job?.running;
  const [cls, text] = building ? ['building', d.job.stage] : d.ok === true ? ['ok', 'Runs'] : d.ok === false ? ['bad', 'Fails'] : ['', ''];
  $('pdStatus').className = `pd-status ${cls}`; $('pdStatus').textContent = text;
  $('pdRequest').textContent = d.request || '';
  const files = d.files || [];
  if (!quiet) fileIndex = Math.max(0, files.findIndex(f => f.path === 'main.py'));
  $('pdTabs').replaceChildren(...files.map((f, i) => {
    const t = el('button', `chip${i === fileIndex ? ' on' : ''}`, f.path);
    t.type = 'button';
    t.addEventListener('click', () => { fileIndex = i; open(name, true); });
    return t;
  }));
  $('pdCode').textContent = files[fileIndex]?.body || (building ? 'Writing…' : '');
  const run = d.last_run || {};
  const log = building ? (d.job.log || []).join('\n') : [run.stdout, run.stderr].filter(Boolean).join('\n');
  $('pdOut').textContent = log || '(no output yet)';
  $('pdOut').classList.toggle('bad', !building && run.ok === false);
  document.querySelectorAll('.proj').forEach(b => b.classList.toggle('on', b.querySelector('b')?.textContent === name));
}

export async function loadBuilds() { await list(); if (current) open(current, true); }

export function initBuild() {
  $('buildForm').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('buildText').value.trim();
    if (!text) return;
    const r = await api('/api/build', 'POST', { op: 'new', text });
    if (!r.ok) { toast(r.error); return; }
    $('buildText').value = '';
    current = r.name;
    toast(r.message, 3000);
    list(); setTimeout(() => open(r.name), 400);
  });
  $('pdImproveForm').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('pdImprove').value.trim();
    if (!text || !current) return;
    const r = await api('/api/build', 'POST', { op: 'improve', name: current, text });
    if (!r.ok) { toast(r.error); return; }
    $('pdImprove').value = '';
    toast(r.message, 3000); list();
  });
  $('pdRun').addEventListener('click', async () => {
    $('pdOut').textContent = 'Running…';
    const r = await api('/api/build', 'POST', { op: 'run', name: current });
    open(current, true); list();
    toast(r.result?.ok ? 'It runs.' : 'It failed — see the output.', 2500);
  });
  $('pdOpen').addEventListener('click', () => api('/api/build', 'POST', { op: 'open', name: current }));
  $('pdDelete').addEventListener('click', async () => {
    if (!confirm(`Delete the project ${current} and all its files?`)) return;
    await api('/api/build', 'POST', { op: 'delete', name: current });
    current = null; $('projDetail').hidden = true; list();
  });
}
