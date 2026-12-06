/* Settings → Knowledge library: download packs, add your own files, try a search. */
import { api, el, toast } from './api.js';

const $ = id => document.getElementById(id);
let poll = null, searchTimer = null;

export async function loadLibrary() {
  clearTimeout(poll);
  const s = await api('/api/library');
  if (!s || s.ok === false) return;
  $('libSize').textContent = `${s.chunks} passages · ${s.size_mb} MB`;
  $('libMine').textContent = s.mine ? `${s.mine} of your files` : (s.inbox_files.length ? `${s.inbox_files.length} files waiting` : '');
  const job = s.job || {};
  $('libPacks').replaceChildren(...Object.entries(s.packs).map(([id, p]) => {
    const li = el('li', 'model-row');
    const head = el('div', 'model-head');
    head.append(el('b', '', p.label));
    if (p.docs) head.append(el('span', 'model-badge', `${p.docs} docs`));
    li.append(head);
    const actions = el('div', 'model-actions');
    if (job.running && job.pack === id) {
      const bar = el('div', 'model-bar'); const fill = el('i');
      fill.style.width = `${Math.min(100, Math.round((job.done || 0) * 100 / (job.total || 1)))}%`;
      bar.append(fill); actions.append(bar, el('span', 'note', job.stage || ''));
    } else {
      const get = el('button', p.docs ? 'ghost small' : 'primary small', p.docs ? 'Update' : `Download (~${p.approx_mb} MB)`);
      get.type = 'button';
      get.disabled = Boolean(job.running);
      get.addEventListener('click', async () => {
        const r = await api('/api/library', 'POST', { op: 'download', pack: id });
        if (!r.ok) toast(r.error); loadLibrary();
      });
      actions.append(get);
      if (p.docs) {
        const rm = el('button', 'ghost small danger', 'Remove'); rm.type = 'button';
        rm.addEventListener('click', async () => { await api('/api/library', 'POST', { op: 'remove', pack: id }); loadLibrary(); });
        actions.append(rm);
      }
    }
    li.append(actions);
    return li;
  }));
  if (job.error) toast(job.error, 6000);
  if (job.running) poll = setTimeout(loadLibrary, 2000);
}

export function initLibrary() {
  $('libOpen').addEventListener('click', () => api('/api/library', 'POST', { op: 'open_inbox' }));
  $('libImport').addEventListener('click', async () => {
    const r = await api('/api/library', 'POST', { op: 'import' });
    toast(r.added?.length ? `Added: ${r.added.join(', ')}` : 'No new files in the folder.', 4000);
    loadLibrary();
  });
  $('libSearch').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      const q = $('libSearch').value.trim();
      if (q.length < 3) { $('libHits').replaceChildren(); return; }
      const r = await api('/api/library', 'POST', { op: 'search', q });
      $('libHits').replaceChildren(...(r.hits || []).slice(0, 4).map(h => {
        const li = el('li');
        li.append(el('b', '', h.title), el('span', '', h.text.slice(0, 220) + '…'));
        return li;
      }));
    }, 350);
  });
}
