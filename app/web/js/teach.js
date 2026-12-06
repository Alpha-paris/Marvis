/* Teach page: voice and timing, style rules, example answers, word fixes. */
import { api, el, toast } from './api.js';
import { Speaker } from './voice.js';
import { state } from './state.js';

const $ = id => document.getElementById(id);
const preview = new Speaker();

function list(node, items, kind, render) {
  if (!items.length) { node.replaceChildren(el('li', 'empty-row', kind === 'examples' ? 'No examples yet.' : 'No fixes yet.')); return; }
  node.replaceChildren(...items.slice().reverse().map(item => {
    const li = el('li');
    const body = el('div');
    render(body, item);
    const del = el('button', '', '×');
    del.type = 'button';
    del.title = 'Remove';
    del.setAttribute('aria-label', 'Remove');
    del.addEventListener('click', async () => { const r = await api('/api/teach', 'POST', { op: 'delete', kind, id: item.id }); if (r.ok) render_all(r.teach); });
    li.append(body, del);
    return li;
  }));
}

function render_all(t) {
  $('tStyle').value = t.style || '';
  list($('tExamples'), t.examples || [], 'examples', (body, e) => {
    const said = el('span', 'said', `“${e.said}”`);
    if (e.source && e.source !== 'teach') said.append(el('span', 'tag-src', e.source === 'liked' ? 'liked reply' : 'from 👎'));
    body.append(said, el('span', 'ans', e.answer));
  });
  list($('tFixes'), t.fixes || [], 'fixes', (body, f) => body.append(el('span', 'said', f.heard), el('span', 'ans', `→ ${f.meant}`)));
}

function showVoice(c) {
  $('tSpeed').value = c.voice_speed ?? 1;
  $('tPause').value = c.sentence_pause_ms ?? 250;
  labels();
}

function labels() {
  $('tSpeedVal').textContent = `${Number($('tSpeed').value).toFixed(2)}×`;
  $('tPauseVal').textContent = `${$('tPause').value} ms`;
}

async function saveVoice(quiet = false) {
  const r = await api('/api/config', 'POST', {
    voice_speed: Number($('tSpeed').value), sentence_pause_ms: Number($('tPause').value),
  });
  if (!r.ok) { toast(r.error || 'Could not save.'); return false; }
  state.config = r.config;
  document.dispatchEvent(new CustomEvent('config', { detail: r.config }));
  if (!quiet) toast('Voice saved.');
  return true;
}

const KIND = { wiki: 'Wikipedia', search: 'Web', weather: 'Weather', news: 'News', learn: 'Wikipedia' };

async function loadKnowledge() {
  const k = await api('/api/knowledge');
  if (!k || k.ok === false) return;
  const pill = $('kNet');
  pill.textContent = !k.online_mode ? 'offline mode' : k.online ? 'online' : 'no internet';
  pill.classList.toggle('on', Boolean(k.online_mode && k.online));
  $('kCount').textContent = `${k.count} thing${k.count === 1 ? '' : 's'} learned and kept on this Mac.`;
  const items = (k.items || []).filter(i => i.kind !== 'weather' && i.kind !== 'news');
  if (!items.length) { $('kList').replaceChildren(el('li', 'empty-row', 'Nothing learned yet. Ask “who is…”, “latest…”, or “learn about…”.')); return; }
  $('kList').replaceChildren(...items.slice(0, 40).map(item => {
    const li = el('li');
    const body = el('div');
    const said = el('span', 'said', item.query);
    said.append(el('span', 'tag-src', `${KIND[item.kind] || item.kind} · ${item.learned || ''}`));
    body.append(said, el('span', 'ans', item.text.slice(0, 220) + (item.text.length > 220 ? '…' : '')));
    const del = el('button', '', '×');
    del.type = 'button'; del.title = 'Forget'; del.setAttribute('aria-label', 'Forget');
    del.addEventListener('click', async () => { await api('/api/knowledge/delete', 'POST', { id: item.id }); loadKnowledge(); });
    li.append(body, del);
    return li;
  }));
}

let presets = {};

function showBrain(c) {
  $('bOn').checked = Boolean(c.cloud_enabled);
  $('bMode').value = c.cloud_mode || 'smart';
  if (presets[c.cloud_provider]) $('bProvider').value = c.cloud_provider;
  $('bModel').value = c.cloud_model || '';
  $('bEngine').value = c.engine_mode || 'cloud_first';
  $('bVision').value = c.cloud_vision_model || '';
  $('bUrl').value = c.cloud_base_url || '';
  $('bKey').value = '';
  $('bKey').placeholder = c.cloud_key_set ? `Saved ${c.cloud_key_hint || ''} — paste to replace` : 'Paste your key';
  brainProvider();
  const on = c.cloud_enabled && (c.cloud_key_set || c.cloud_provider === 'lan');
  $('bState').textContent = on ? 'on' : 'off';
  $('bState').classList.toggle('on', Boolean(on));
}

function brainProvider() {
  const p = presets[$('bProvider').value] || {};
  $('bModel').placeholder = p.model || 'model name';
  $('bVision').placeholder = p.vision || 'not available: the Mac looks';
  $('bUrl').placeholder = p.base_url || 'https://…/v1';
  $('bUrlRow').hidden = !['lan', 'custom'].includes($('bProvider').value);
  $('bKeyLink').hidden = !p.keys;
  if (p.keys) $('bKeyLink').href = p.keys;
}

async function saveBrain(quiet = false) {
  const update = { cloud_enabled: $('bOn').checked, cloud_provider: $('bProvider').value, cloud_mode: $('bMode').value,
                   cloud_model: $('bModel').value.trim(), cloud_base_url: $('bUrlRow').hidden ? '' : $('bUrl').value.trim(),
                   engine_mode: $('bEngine').value, cloud_vision_model: $('bVision').value.trim(),
                   cloud_fallback: $('bFallback').checked };
  if ($('bKey').value.trim()) update.cloud_api_key = $('bKey').value.trim();
  const r = await api('/api/config', 'POST', update);
  if (!r.ok) { toast(r.error || 'Could not save.'); return false; }
  state.config = r.config;
  showBrain(r.config);
  loadKeys();
  if (!quiet) toast(r.config.cloud_enabled ? 'Big brain saved.' : 'Saved. The big brain is off.');
  return true;
}

/* My API keys: one row per service — paste, save, test, remove, use. The key itself never comes back. */
async function loadKeys(results = {}) {
  const r = await api('/api/cloud/keys');
  if (!r || !r.ok) return;
  $('bKeys').replaceChildren(...r.keys.map(k => keyRow(k, results[k.provider])));
}

function keyRow(k, result) {
  const li = el('li', 'key-row' + (k.active ? ' active' : ''));
  const name = el('div', 'key-name');
  name.append(el('strong', '', k.label), el('small', '', k.set ? `Key saved ${k.hint}${k.active ? ' · in use' : ''}` : 'No key yet'));
  if (k.keys_url) { const a = el('a', '', 'get a free key ↗'); a.href = k.keys_url; a.target = '_blank'; a.rel = 'noopener'; name.append(a); }
  const input = el('input');
  input.type = 'password'; input.autocomplete = 'off';
  input.placeholder = k.set ? 'Paste to replace' : 'Paste your key';
  const status = el('div', 'key-status');
  const say = (text, kind = '') => { status.textContent = text; status.className = 'key-status ' + kind; };
  const btn = (label, cls, fn) => { const b = el('button', cls, label); b.type = 'button'; b.addEventListener('click', fn); return b; };
  const actions = el('div', 'key-actions');
  actions.append(btn('Save', 'ghost small', async () => {
    const key = input.value.trim();
    if (!key) { say('Paste a key first.', 'bad'); return; }
    const s = await api('/api/cloud/keys', 'POST', { provider: k.provider, key });
    if (!s.ok) { say(s.error || 'Could not save.', 'bad'); return; }
    input.value = '';
    state.config = s.config; showBrain(s.config);
    await loadKeys({ [k.provider]: { saved: true } });
    toast(`${k.label}: key saved. Press Test to check it.`);
  }));
  if (k.set) {
    actions.append(btn('Test', 'ghost small', async () => {
      say('Testing…');
      const t = await api('/api/cloud/test', 'POST', { provider: k.provider });
      say(t.ok ? `Works · first word in ${(t.first_token_ms / 1000).toFixed(1)} s · ${t.model}` : `Not working: ${t.error}`, t.ok ? 'good' : 'bad');
    }));
    if (!k.active) actions.append(btn('Use this', 'ghost small', async () => {
      $('bProvider').value = k.provider; $('bModel').value = ''; brainProvider();
      if (await saveBrain(true)) { toast(`${k.label} is now the big brain.`); loadKeys(); }
    }));
    actions.append(btn('Remove', 'ghost small', async () => {
      const s = await api('/api/cloud/keys', 'POST', { provider: k.provider, key: '' });
      if (s.ok) { state.config = s.config; showBrain(s.config); loadKeys(); toast(`${k.label}: key removed.`); }
    }));
  }
  li.append(name, input, actions, status);
  if (result && result.saved) say('Saved.', 'good');
  else if (result) say(result.ok ? `Works · first word in ${(result.first_token_ms / 1000).toFixed(1)} s · ${result.model}` : `Not working: ${result.error}`, result.ok ? 'good' : 'bad');
  return li;
}

/* Teach the offline brain: lessons from the big brain. */
let tchTimer = null;
async function showTeacher(r) {
  r = r || await api('/api/teacher');
  if (!r || !r.ok) return;
  $('tchState').textContent = r.running ? 'learning' : (r.done >= (r.target || 1500) ? 'ready' : (r.done ? 'paused' : 'idle'));
  $('tchState').classList.toggle('on', Boolean(r.running));
  $('tchCount').textContent = `${r.done} / ${r.target || 1500} lessons`;
  const ex = r.exam || {};
  $('tchInfo').textContent = r.error ? r.error : (r.running ? `${r.phase}${r.last ? ' · ' + r.last : ''}` :
    ex.running ? `Exam: ${ex.phase || ''}` :
    ex.n ? `Exam result: new brain won ${ex.new_wins} of ${ex.n}. ${ex.switched ? `Marvis now uses ${ex.new} offline.` : `Kept ${ex.old}: the new brain was not better.`}` :
    ex.error ? ex.error :
    (r.done >= 300 ? 'Enough lessons to train. Close Marvis and double-click distill.command in the self_evolving_agent folder.' : ''));
  try {
    const [vb, ms] = await Promise.all([api('/api/voicebank'), api('/api/mystyle')]);
    const voice = vb && vb.ok ? `Your voice: ${vb.seconds} s saved${vb.learned_weight ? ` · ${vb.learned_weight}% of it in Marvis's voice` : ' (learning starts at 20 s)'}` : '';
    const style = ms && ms.ok && ms.rules ? ` · Your style: ${ms.rules.length} rules learned (${ms.updated})` : ' · Your style: learning (needs 15 of your sentences)';
    $('tchLearn').textContent = voice + style;
  } catch {}
  clearTimeout(tchTimer);
  if ((r.running || ex.running) && !document.getElementById('settings')?.hidden) tchTimer = setTimeout(() => showTeacher(), 5000);
}

/* My voice: record a 15-second reference and let Marvis speak with the user's own cloned voice. */
async function showMyVoice(r) {
  r = r || await api('/api/myvoice');
  if (!r || !r.ok) return;
  $('mvText').textContent = `“${r.read_text}”`;
  $('mvUse').checked = r.engine === 'my_voice';
  $('mvState').textContent = r.active ? 'on' : 'off';
  $('mvState').classList.toggle('on', Boolean(r.active));
  $('mvInfo').textContent = !r.installed ? 'Voice cloning is still installing (scripts/setup_voice_clone.command).'
    : !r.reference ? 'Record your voice to start.' : r.error ? r.error
    : `Your voice is recorded (${r.reference_seconds} s).${r.active ? ' Marvis speaks with it.' : ' Switch it on above.'}`;
}

export async function loadTeach() {
  if (!Object.keys(presets).length) {
    const p = await api('/api/cloud/presets');
    presets = (p && p.presets) || {};
    $('bProvider').replaceChildren(...Object.entries(presets).map(([id, v]) => new Option(v.label, id)));
  }
  showBrain(state.config);
  $('bFallback').checked = state.config.cloud_fallback !== false;
  loadKeys();
  showTeacher();
  showMyVoice();
  $('kOnline').checked = state.config.online_mode !== false;
  $('kLearn').checked = state.config.learn_online !== false;
  $('kCity').value = state.config.home_city || '';
  loadKnowledge();
  showVoice(state.config);
}

/* Called by the single Save button on the Settings page. */
export async function saveExtras() {
  if (!(await saveVoice(true))) return false;
  const r = await api('/api/config', 'POST', { online_mode: $('kOnline').checked, learn_online: $('kLearn').checked,
                                               home_city: $('kCity').value.trim() || 'Paris' });
  if (!r.ok) { toast(r.error || 'Could not save.'); return false; }
  return saveBrain(true);
}

export function initTeach() {
  $('bProvider').addEventListener('change', () => { $('bModel').value = ''; brainProvider(); });
  $('bList').addEventListener('click', async () => {
    if (!(await saveBrain(true))) return;
    $('bResult').textContent = 'Asking the service for its models…';
    const r = await api('/api/cloud/models', 'POST', {});
    if (!r.ok) { $('bResult').textContent = r.error; return; }
    $('bModels').replaceChildren(...r.models.map(m => new Option(m, m)));
    $('bResult').textContent = `${r.models.length} models available. Click the Model box to pick one.`;
  });
  $('bTest').addEventListener('click', async () => {
    if (!(await saveBrain(true))) return;
    $('bResult').textContent = 'Testing…';
    const r = await api('/api/cloud/test', 'POST', {});
    $('bResult').textContent = r.ok ? `It works: “${r.reply}” · first word in ${(r.first_token_ms / 1000).toFixed(1)} s · ${r.model}` : `Not working: ${r.error}`;
  });
  $('bFallback').addEventListener('change', () => saveBrain(true));
  $('mvRecord').addEventListener('click', async () => {
    $('mvRecord').disabled = true;
    let left = 15;
    $('mvCount').textContent = `Read now… ${left}`;
    const tick = setInterval(() => { left -= 1; $('mvCount').textContent = left > 0 ? `Read now… ${left}` : 'Saving…'; }, 1000);
    const r = await api('/api/myvoice', 'POST', { op: 'record', seconds: 15 });
    clearInterval(tick);
    $('mvRecord').disabled = false;
    $('mvCount').textContent = r.ok ? `Recorded ${r.seconds} s ✓` : '';
    if (!r.ok) toast(r.error || 'Could not record.');
    showMyVoice();
  });
  $('mvUse').addEventListener('change', async () => {
    const r = await api('/api/myvoice', 'POST', { op: 'use', on: $('mvUse').checked });
    if (!r.ok) { toast(r.error); $('mvUse').checked = false; }
    showMyVoice(r.ok ? r : null);
  });
  $('tchStart').addEventListener('click', async () => showTeacher(await api('/api/teacher', 'POST', { op: 'start', target: 1500 })));
  $('tchStop').addEventListener('click', async () => showTeacher(await api('/api/teacher', 'POST', { op: 'stop' })));
  $('bTestAll').addEventListener('click', async () => {
    $('bTestAll').disabled = true;
    $('bAllResult').textContent = 'Testing every saved key at the same time…';
    const r = await api('/api/cloud/test_all', 'POST', {});
    $('bTestAll').disabled = false;
    const results = Object.fromEntries(((r && r.results) || []).map(x => [x.provider, x]));
    const n = Object.keys(results).length, good = Object.values(results).filter(x => x.ok).length;
    $('bAllResult').textContent = n ? `${good} of ${n} keys work.` : 'No keys saved yet.';
    loadKeys(results);
  });
  $('kLearnBtn').addEventListener('click', async () => {
    const topic = $('kTopic').value.trim();
    if (!topic) return;
    $('kLearnBtn').disabled = true;
    const r = await api('/api/learn', 'POST', { topic });
    $('kLearnBtn').disabled = false;
    if (!r.ok) { toast(r.error || 'Could not learn that.'); return; }
    $('kTopic').value = '';
    toast(`Learned: ${r.entry.query}`);
    loadKnowledge();
  });
  $('tSpeed').addEventListener('input', labels);
  $('tPause').addEventListener('input', labels);
  $('tPreview').addEventListener('click', async () => {
    preview.unlock();
    if (!(await saveVoice(true))) return;
    preview.engine = 'kokoro';
    preview.rate = state.config.voice_speed || 1;
    preview.pauseMs = state.config.sentence_pause_ms ?? 250;
    preview.stop();
    preview.say('Hi Ayoub, this is how I sound now.', 'en');
    preview.say('Tell me if you want me faster, slower, or with longer pauses.', 'en');
  });
}

/* 👍 / 👎 under each reply in the assistant. */
export function feedbackRow(question, answer) {
  const row = el('div', 'fb');
  const up = el('button', '', '👍'); up.type = 'button'; up.title = 'Good answer: remember this style';
  const down = el('button', '', '👎'); down.type = 'button'; down.title = 'Teach a better answer';
  up.addEventListener('click', async () => {
    const r = await api('/api/teach', 'POST', { op: 'example', said: question, answer, source: 'liked' });
    if (r.ok) { up.classList.add('done'); toast('Thanks. Marvis will answer like this.'); }
  });
  down.addEventListener('click', () => {
    if (row.querySelector('.fb-form')) return;
    const form = el('form', 'fb-form');
    const input = el('input'); input.placeholder = 'How should Marvis have answered?'; input.setAttribute('aria-label', 'Better answer');
    const save = el('button', '', 'Teach'); save.type = 'submit';
    form.append(input, save);
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const r = await api('/api/teach', 'POST', { op: 'example', said: question, answer: input.value, source: 'corrected' });
      if (!r.ok) { toast(r.error); return; }
      form.remove(); down.classList.add('done');
      toast('Learned. Next time Marvis answers like that.');
    });
    row.after(form);
    input.focus();
  });
  row.append(up, down);
  return row;
}
