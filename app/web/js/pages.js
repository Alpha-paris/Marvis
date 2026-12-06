/* Engines, History and Settings pages. */
import { api, el, ms, toast } from './api.js';
import { state } from './state.js';
import { saveExtras } from './teach.js';

const $ = id => document.getElementById(id);

/* ------------------------------------------------------------ engines */
export function renderStatus(h) {
  const rows = [
    [h.ollama_model_available, 'bad',
      `Qwen chat · ${h.ollama_model}`,
      !h.ollama_server_available ? 'Ollama is not running — open the Ollama app.' :
        !h.ollama_model_available ? `Not installed. Run: ollama pull ${h.ollama_model}` :
          (h.loaded_models || []).some(m => m.startsWith(h.ollama_model.split(':')[0])) ? 'Loaded in memory, instant replies' : 'Installed, loads on first question'],
    [h.vision_model_available, 'warn', `Qwen vision · ${h.vision_model}`,
      h.vision_model_available ? 'Ready for camera and photos' : `Optional. Install once: ollama pull ${h.vision_model}`],
    [h.whisper_cli_exists && h.whisper_model_exists, 'bad', 'Whisper speech recognition',
      !(h.whisper_cli_exists && h.whisper_model_exists) ? 'Check the paths below.' : h.whisper_resident ? 'Model resident in memory' : 'Ready, loads on first phrase'],
    [h.argos_available, 'bad', 'Argos offline translation', h.argos_available ? `${h.installed_languages.length} languages installed` : 'No language packs found'],
    [true, 'ok', 'Free storage', `${h.free_disk_gb} GB`],
  ];
  $('statusList').replaceChildren(...rows.map(([ok, failClass, title, detail]) => {
    const li = el('li');
    const text = el('div', '', title);
    text.append(el('small', '', detail));
    li.append(el('span', `dot ${ok ? 'ok' : failClass}`), text, el('span'));
    return li;
  }));
}

export async function loadDiagnostics() {
  const d = await api('/api/diag');
  const tips = $('tips');
  tips.replaceChildren(...(d.tips || []).map(t => el('li', '', t)));
  return d;
}

export async function loadModels() {
  const data = await api('/api/models');
  const models = data.models;
  const chat = $('chatModel'), vision = $('visionModel');
  const c = state.config;
  if (!models) {
    chat.replaceChildren(new Option(c.ollama_model, c.ollama_model));
    vision.replaceChildren(new Option(c.vision_model, c.vision_model));
    $('modelHint').textContent = 'Ollama is not running, so installed models cannot be listed.';
    return;
  }
  const opt = m => new Option(`${m.name}${m.parameters ? ` · ${m.parameters}` : ''}${m.size_gb ? ` · ${m.size_gb} GB` : ''}`, m.name);
  const textModels = models.filter(m => !/embed/i.test(m.name));
  chat.replaceChildren(...textModels.map(opt));
  const visionModels = models.filter(m => m.vision);
  vision.replaceChildren(...visionModels.map(opt));
  if (!textModels.some(m => m.name === c.ollama_model)) chat.prepend(new Option(`${c.ollama_model} (not installed)`, c.ollama_model));
  if (!visionModels.some(m => m.name === c.vision_model)) vision.prepend(new Option(`${c.vision_model} (not installed)`, c.vision_model));
  chat.value = c.ollama_model;
  vision.value = c.vision_model;
  $('modelHint').textContent = 'qwen3.5:4b can talk, see and use tools, so pick it for both and it never has to swap models. On 8 GB, models above 4B are too heavy.';
}

async function runBench() {
  const button = $('benchButton');
  button.disabled = true;
  button.textContent = 'Measuring…';
  $('bench').replaceChildren(el('p', 'note', 'Running each engine once on this Mac. The first run includes loading models.'));
  const r = await api('/api/bench', 'POST', {});
  button.disabled = false;
  button.textContent = 'Run speed test again';
  if (r.ok === false && r.error) { $('bench').replaceChildren(el('p', 'note', r.error)); return; }
  const rows = [];
  const row = (name, value, max, note) => {
    const div = el('div', 'bench-row');
    const bar = el('div', 'bar'); const fill = el('i'); fill.style.width = `${Math.min(100, value / max * 100)}%`; bar.append(fill);
    div.append(el('span', '', name), bar, el('b', '', ms(value)));
    if (note) div.append(el('small', '', note));
    rows.push(div);
  };
  const fail = (name, error) => { const div = el('div', 'bench-row'); div.append(el('span', '', name), el('span'), el('b', '', '—'), el('small', '', error)); rows.push(div); };
  r.whisper?.ms != null ? row('Whisper', r.whisper.ms, 4000, `11 s of speech → text (${(11000 / r.whisper.ms).toFixed(1)}× real time)`) : fail('Whisper', r.whisper?.error || 'Sample clip not found');
  r.argos?.ms != null ? row('Argos', r.argos.ms, 1000, r.argos.text) : fail('Argos', r.argos?.error);
  if (r.qwen?.first_token_ms != null) {
    row('Qwen first word', r.qwen.first_token_ms, 3000, `${r.qwen.model}`);
    row('Qwen reply', r.qwen.total_ms, 8000, `${r.qwen.tokens_per_s} tokens per second`);
  } else fail('Qwen', r.qwen?.error);
  $('bench').replaceChildren(...rows);
  loadDiagnostics();
}

/* ------------------------------------------------------------ history */
let historyKind = '';
export async function loadHistory() {
  const items = await api('/api/history');
  const list = $('historyList');
  const filtered = Array.isArray(items) ? items.filter(i => !historyKind || i.kind === historyKind) : [];
  if (!filtered.length) { list.replaceChildren(el('li', 'empty', 'Nothing here yet.')); return; }
  const names = { assistant: 'Assistant', vision: 'Vision', translation: 'Translation' };
  list.replaceChildren(...filtered.slice(0, 120).map(item => {
    const li = el('li');
    const when = new Date(item.time).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
    const lang = item.source_language ? `  ${item.source_language} → ${item.target_language}` : '';
    li.append(el('span', 'when', `${names[item.kind] || item.kind}   ${when}${lang}`), el('p', 'in', item.input), el('p', '', item.output));
    return li;
  }));
}

/* ------------------------------------------------------------ settings */
export function fillSettings(c) {
  const langs = state.languages.map(l => new Option(l.name, l.code));
  $('sSrc').replaceChildren(...langs.map(o => o.cloneNode(true)));
  $('sDst').replaceChildren(...langs);
  $('sSrc').value = c.source_language; $('sDst').value = c.target_language;
  $('sLength').value = c.reply_length;
  $('sAiName').value = c.assistant_name || ''; $('sUserName').value = c.user_name || '';
  $('sCaptions').checked = c.live_captions; $('sBarge').checked = c.barge_in;
  $('sSfx').checked = c.ui_sounds !== false;
  $('sStudio').checked = c.studio_voice !== false;
  $('sActions').checked = c.allow_actions !== false; $('sLook').checked = Boolean(c.always_look);
  $('sStyle').value = c.translation_style; $('sPolish').checked = c.polish_translations;
  $('sVoice').checked = c.voice_enabled; $('sAdapter').value = c.glasses_adapter;
  $('whisperCli').value = c.whisper_cli; $('whisperModel').value = c.whisper_model;
  $('sAfter').value = c.after_reply || 'listen';
  $('sListenSec').value = c.listen_seconds || 20;
  $('sHome').checked = c.home_enabled !== false;
  $('sShortFolder').value = c.home_shortcuts_folder || 'Marvis';
  $('sHaUrl').value = c.ha_url || '';
  $('sHaToken').value = '';
  $('sHaToken').placeholder = c.ha_token_set ? 'Saved — paste to replace' : 'Long-lived access token';
}

async function save(update, statusNode) {
  const result = await api('/api/config', 'POST', update);
  if (!result.ok) { toast(result.error || 'Could not save.'); return false; }
  state.config = result.config;
  document.dispatchEvent(new CustomEvent('config', { detail: result.config }));
  if (statusNode) { statusNode.textContent = 'Saved.'; setTimeout(() => { statusNode.textContent = ''; }, 2500); }
  return true;
}

function homeUpdate() {
  const update = { home_enabled: $('sHome').checked, home_shortcuts_folder: $('sShortFolder').value.trim() || 'Marvis',
                   ha_url: $('sHaUrl').value.trim() };
  if ($('sHaToken').value.trim()) update.ha_token = $('sHaToken').value.trim();
  return update;
}

export function initPages(refreshHealth) {
  $('sHomeCheck').addEventListener('click', async () => {
    if (!(await save(homeUpdate()))) return;
    fillSettings(state.config);
    $('sHomeResult').textContent = 'Looking…';
    const r = await api('/api/home/refresh', 'POST', {});
    if (!r.ok) { $('sHomeResult').textContent = r.error || 'Could not check.'; return; }
    const parts = [];
    if (r.shortcuts.length) parts.push(`${r.shortcuts.length} shortcut${r.shortcuts.length > 1 ? 's' : ''}`);
    if (r.home_assistant) parts.push(`${r.ha_devices.length} Home Assistant device${r.ha_devices.length === 1 ? '' : 's'}`);
    $('sHomeResult').textContent = parts.length ? `Found ${parts.join(' and ')}.` : `Nothing yet. Add shortcuts to the “${r.shortcuts_folder}” folder, or connect Home Assistant.`;
  });
  $('benchButton').addEventListener('click', runBench);
  $('warmButton').addEventListener('click', async () => { await api('/api/warmup', 'POST', {}); toast('Loading models into memory…'); setTimeout(refreshHealth, 2500); });
  $('saveModels').addEventListener('click', async () => {
    if (await save({ ollama_model: $('chatModel').value, vision_model: $('visionModel').value })) { toast('Models saved. Loading the chat model now.'); refreshHealth(); }
  });
  $('saveWhisper').addEventListener('click', async () => {
    if (await save({ whisper_cli: $('whisperCli').value.trim(), whisper_model: $('whisperModel').value.trim() })) { toast('Whisper paths saved.'); refreshHealth(); }
  });
  $('clearHistory').addEventListener('click', async () => {
    if (!confirm('Delete all saved history on this Mac?')) return;
    await api('/api/history/clear', 'POST', {});
    loadHistory();
  });
  document.querySelectorAll('.filters .chip').forEach(chip => chip.addEventListener('click', () => {
    document.querySelectorAll('.filters .chip').forEach(c => c.classList.toggle('on', c === chip));
    historyKind = chip.dataset.kind;
    loadHistory();
  }));
  $('settingsForm').addEventListener('submit', async event => {
    event.preventDefault();
    const ok = await save({
      reply_length: $('sLength').value,
      assistant_name: $('sAiName').value.trim() || 'Nour', user_name: $('sUserName').value.trim(),
      live_captions: $('sCaptions').checked, barge_in: $('sBarge').checked,
      studio_voice: $('sStudio').checked,
      ui_sounds: $('sSfx').checked, allow_actions: $('sActions').checked, always_look: $('sLook').checked,
      source_language: $('sSrc').value, target_language: $('sDst').value,
      translation_style: $('sStyle').value, polish_translations: $('sPolish').checked,
      voice_enabled: $('sVoice').checked, glasses_adapter: $('sAdapter').value,
      after_reply: $('sAfter').value,
      listen_seconds: Math.max(5, Math.min(120, parseInt($('sListenSec').value, 10) || 20)),
      ...homeUpdate(),
    });
    if (ok && await saveExtras()) {
      fillSettings(state.config);
      $('settingsStatus').textContent = 'Saved.';
      setTimeout(() => { $('settingsStatus').textContent = ''; }, 2500);
    }
  });
}
