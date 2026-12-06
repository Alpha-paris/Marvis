/* Two-way conversation translator: Whisper detects the language, Argos drafts instantly,
   Qwen can polish, and the result is spoken in the other person's language. */
import { api, el, ms, stream, toast } from './api.js';
import { Mic, wavBytes } from './audio.js';
import { Speaker } from './voice.js';
import { state } from './state.js';

const $ = id => document.getElementById(id);
const speaker = new Speaker();
let mic = null;
let queue = Promise.resolve();

function label(code) {
  const lang = state.languages.find(l => l.code === code);
  return lang ? lang.name : code;
}

function fill(select, items, value) {
  select.replaceChildren(...items.map(l => new Option(l.name, l.code)));
  select.value = items.some(l => l.code === value) ? value : (items[0]?.code || '');
}

function fillB(preferred) {
  const a = state.languages.find(l => l.code === $('langA').value);
  const allowed = new Set(a?.bidirectional_targets || []);
  fill($('langB'), state.languages.filter(l => allowed.has(l.code)), preferred);
}

export function initTranslatorLanguages(catalog, config) {
  fill($('langA'), state.languages, config.source_language);
  fillB(config.target_language);
  $('trCoverage').textContent = `${catalog.languages.length} languages and ${catalog.bidirectional_pairs} two-way pairs work offline on this Mac.`;
  $('trSpeak').checked = config.voice_enabled !== false;
  $('trPolish').checked = Boolean(config.polish_translations);
}

function setStatus(text) { $('trState').textContent = text; }

function turnCard(side) {
  $('dialogue').querySelector('.empty')?.remove();
  const li = el('li', `turn ${side}`);
  $('dialogue').append(li);
  li.scrollIntoView({ block: 'end', behavior: 'smooth' });
  return li;
}

function sendPhrase(samples) {
  const a = $('langA').value, b = $('langB').value;
  const query = new URLSearchParams({ source: a, target: b, bidirectional: '1', polish: $('trPolish').checked ? '1' : '0' });
  queue = queue.then(async () => {
    setStatus('Translating…');
    let card = null, said = null;
    await stream(`/api/live-translate?${query}`, wavBytes(samples), event => {
      if (event.type === 'transcript') {
        card = turnCard(event.source_language === a ? 'a' : 'b');
        card.append(el('p', 'heard', event.text));
        said = el('p', 'said draft', '…');
        card.append(said);
      } else if (event.type === 'draft' && said) {
        said.textContent = event.text;
        said.classList.toggle('draft', $('trPolish').checked);
      } else if (event.type === 'final') {
        if (!said) { card = turnCard('a'); said = el('p', 'said'); card.append(said); }
        said.textContent = event.text;
        said.classList.remove('draft');
        const t = event.timing || {};
        card.append(el('span', 'meta', `${label(event.source_language)} → ${label(event.target_language)}   heard ${ms(t.stt_ms)}   translated ${ms(t.translate_ms)}${t.polish_ms ? `   polished ${ms(t.polish_ms)}` : ''}`));
        document.dispatchEvent(new CustomEvent('hud', { detail: { kind: 'translation', text: event.text, heard: event.transcript,
          from: event.source_language, to: event.target_language } }));
        if ($('trSpeak').checked) { mic?.pause(); speaker.say(event.text, event.target_language); }
      } else if (event.type === 'error') {
        if (event.soft) return;
        const errCard = turnCard('a err');
        if (event.transcript) errCard.append(el('p', 'heard', event.transcript));
        errCard.append(el('p', 'said', event.error));
      }
    }, { contentType: 'audio/wav' }).catch(error => toast(`Translator unreachable: ${error.message}`));
    setStatus(mic ? 'Listening' : 'Ready');
  });
}

async function toggle() {
  if (mic) { stop(); return; }
  if ($('langA').value === $('langB').value) { toast('Choose two different languages.'); return; }
  speaker.unlock();
  mic = new Mic({ silenceMs: 650, maxMs: 14000 });
  mic.on('level', level => { $('trMeter').style.width = `${Math.round(level * 100)}%`; })
    .on('start', () => setStatus('Hearing you…'))
    .on('end', samples => sendPhrase(samples))
    .on('discard', () => setStatus('Listening'));
  try {
    await mic.start();
    $('trStart').classList.add('on');
    $('trStartLabel').textContent = 'Stop';
    setStatus('Listening');
  } catch (error) {
    mic = null;
    toast(error.name === 'NotAllowedError' ? 'Allow the microphone for this page, then press Start again.' : error.message);
  }
}

function stop() {
  mic?.stop(true);
  mic = null;
  $('trStart').classList.remove('on');
  $('trStartLabel').textContent = 'Start listening';
  $('trMeter').style.width = '0';
  setStatus('Ready');
}

async function typed(event) {
  event.preventDefault();
  const text = $('trText').value.trim();
  if (!text) return;
  $('trText').value = '';
  const a = $('langA').value, b = $('langB').value;
  const card = turnCard('a');
  card.append(el('p', 'heard', text));
  const said = el('p', 'said draft', '…');
  card.append(said);
  const result = await api('/api/translate', 'POST', { text, source_language: a, target_language: b, polish: $('trPolish').checked });
  if (!result.ok) { card.classList.add('err'); said.textContent = result.error; said.classList.remove('draft'); return; }
  said.textContent = result.text;
  said.classList.remove('draft');
  card.append(el('span', 'meta', `${label(a)} → ${label(b)}   ${result.engine}`));
  if ($('trSpeak').checked) { speaker.unlock(); speaker.say(result.text, b); }
}

export function configureTranslatorSpeaker(config) { speaker.engine = 'kokoro'; speaker.gender = 'male'; }

export function initTranslator() {
  speaker.on('idle', () => mic?.resume());
  $('trStart').addEventListener('click', toggle);
  $('trForm').addEventListener('submit', typed);
  $('langA').addEventListener('change', () => fillB($('langB').value));
  $('swap').addEventListener('click', () => {
    const a = $('langA').value, b = $('langB').value;
    $('langA').value = b;
    fillB(a);
  });
  $('trClear').addEventListener('click', () => {
    $('dialogue').replaceChildren(el('li', 'empty', 'Pick two languages, press Start, and talk. Each pause sends the phrase.'));
  });
}

export function stopTranslator() { if (mic) stop(); }

/* Opened by the assistant ("translate between Arabic and French"). */
export function openTranslator(a, b) {
  const codes = new Set(state.languages.map(l => l.code));
  if (a && codes.has(a)) { $('langA').value = a; fillB(b || $('langB').value); }
  else if (b && codes.has(b)) fillB(b);
  location.hash = 'translate';
  if (!mic) toggle();
}
