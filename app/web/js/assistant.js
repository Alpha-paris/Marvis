/* Assistant HUD: voice loop, streaming Qwen replies, camera vision, live captions. */
import { el, ms, stream, toast } from './api.js';
import { Mic, ServerMic, toBase64, wavBytes } from './audio.js';
import { Camera, drawBoxes, fileToJpeg } from './camera.js';
import { guessLanguage, Speaker } from './voice.js';
import { state } from './state.js';
import { openTranslator } from './translate.js';
import { feedbackRow } from './teach.js';
import { LensVisualizer } from './visual.js';
import { Dust } from './entity.js';
import { Lattice } from './lattice.js';
import { play, sfx, unlockSfx } from './sfx.js';

const $ = id => document.getElementById(id);
const conversation = [];          // {role, content} sent as context
const speaker = new Speaker();
const camera = new Camera($('cameraFeed'), $('cameraCanvas'));
camera.onDetections = list => showDetections(list);
camera.onStatus = text => toast(text, 7000);
camera.onLost = message => { cameraUi(); toast(message, 6000); };
const viz = new LensVisualizer($('lensWave'));
window.__lensViz = viz;
const presence = new Lattice($('lensCore'), viz);         // geodesic presence: precise geometry that moves with the sound
if (presence.ok) { document.body.classList.add('alive'); new Dust($('dust'), viz); }
viz.shouldDraw = () => !presence.ok || document.body.classList.contains('camera-on');
viz.onEnergy = e => $('lens').style.setProperty('--level', e.toFixed(3));   // the glow breathes with the voice
let mic = null;
let controller = null;            // aborts the reply in flight
let captionTimer = null;
let partialBusy = false;
let replyLang = null;

const LABELS = { idle: 'Tap', listening: '', thinking: '', speaking: '', error: 'Tap' };
const FADE_MS = 5000;            // words disappear a few seconds after the reply ends
const FORGET_MS = 15 * 60000;    // after 15 quiet minutes a new conversation starts
let fadeTimer = null, lastTurnAt = 0;

function fadeLater(delay = FADE_MS) {
  clearTimeout(fadeTimer);
  fadeTimer = setTimeout(() => {
    const subs = $('subs');
    if (subs.matches(':hover') || subs.contains(document.activeElement)) { fadeLater(2500); return; }   // you're reading or teaching
    subs.classList.add('gone');
  }, delay);
}
function unfade() { clearTimeout(fadeTimer); $('subs').classList.remove('gone'); }

function setState(next) {
  if (next === 'error' && document.body.dataset.state !== 'error') play('error');
  document.body.dataset.state = next;
  viz.setMode(next);
  window.__avatar?.setMode(next);
  window.__body?.setMode(next);
  $('lensLabel').textContent = next === 'listening' && !mic ? LABELS.idle : LABELS[next];
  if (next === 'idle' || next === 'listening' || next === 'error') fadeLater(next === 'error' ? 7000 : FADE_MS);
  else unfade();
  $('lens').setAttribute('aria-label', mic ? 'Stop or interrupt the conversation' : 'Start a voice conversation');
}

function caption(text, kind = '') {
  if (text && text !== '…') document.dispatchEvent(new CustomEvent('hud', { detail: { text, kind: kind || 'ai' } }));
  clearTimeout(captionTimer);
  if (kind === 'user') {            // what you said: small, above
    if (text !== '…') $('heard').textContent = text;
    $('caption').textContent = '';
    $('fb').replaceChildren();
  } else {
    $('caption').className = `caption ${kind}`;
    $('caption').textContent = text;
  }
  if (text) unfade();
  camSubs();
}

/* The conversation over the camera picture: what you said, then what Marvis is saying. */
let camSubsTimer = null;
function camSubs() {
  const you = $('heard').textContent.trim(), ai = $('caption').textContent.trim();
  $('csYou').textContent = you && you !== '…' ? you : '';
  $('csAi').textContent = ai;
  $('camSubs').classList.toggle('show', Boolean(you || ai));
  clearTimeout(camSubsTimer);
  camSubsTimer = setTimeout(() => $('camSubs').classList.remove('show'), 9000);
}

/* Live object detection: corner boxes on the picture + a row of what is seen. */
let seenKey = '';
function showDetections(list) {
  if (!camera.on) list = [];
  drawBoxes($('camBoxes'), camera.mode === 'server' ? list : [], camera.size);
  const counts = {};
  list.filter(d => d.score >= 0.5).forEach(d => { counts[d.label] = (counts[d.label] || 0) + 1; });
  const key = Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k}:${n}`).join(',');
  if (key === seenKey) return;
  seenKey = key;
  $('camSeen').replaceChildren(...Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 6).map(([label, n]) =>
    el('span', `seen-chip${label === 'person' ? ' person' : ''}`, n > 1 ? `${label} ×${n}` : label)));
}

/* Small floating tags (Online · Wikipedia, Big brain, Photo saved…) that vanish by themselves. */
function pill(label, detail = '', ok = true) {
  const node = el('span', `pill${ok ? '' : ' bad'}`);
  node.append(el('b', '', label));
  if (detail) node.append(el('span', '', detail));
  $('pills').append(node);
  while ($('pills').children.length > 3) $('pills').firstChild.remove();
  setTimeout(() => { node.classList.add('out'); setTimeout(() => node.remove(), 600); }, 3200);
}

function tail(text, max = 150) {
  return text.length <= max ? text : '…' + text.slice(text.length - max).replace(/^\S*\s/, '');
}

/* ------------------------------------------------------------ chat list */
/* The written version on screen: line breaks, numbered/bulleted lines and **bold**, built safely (no HTML). */
function renderWritten(p, text) {
  const nodes = [];
  String(text).split('\n').forEach((line, i) => {
    if (i) nodes.push(document.createElement('br'));
    line.split(/(\*\*[^*]+\*\*)/).forEach(part => {
      if (/^\*\*[^*]+\*\*$/.test(part)) { const b = document.createElement('b'); b.textContent = part.slice(2, -2); nodes.push(b); }
      else if (part) nodes.push(document.createTextNode(part.replace(/^\s*[-*•]\s+/, '• ').replace(/`/g, '')));
    });
  });
  p.replaceChildren(...nodes);
}

function addBubble(role, text, extra = {}) {
  $('chat').querySelector('.empty')?.remove();
  $('thinkingBubble')?.remove();
  const li = el('li', role);
  const head = el('div', 'meta');
  head.append(el('span', 'who', role === 'user' ? 'You' : role === 'err' ? 'Problem' : 'Marvis'));
  const when = extra.time ? new Date(extra.time) : new Date();
  head.append(el('time', '', when.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })));
  li.append(head);
  if (extra.image) { const img = el('img', 'thumb'); img.src = extra.image; img.alt = 'Image sent to the AI'; li.append(img); }
  const p = el('p', '', text);
  if (role.startsWith('ai')) renderWritten(p, text);
  li.append(p);
  if (role.startsWith('ai')) li.append(bubbleActions(li, p));
  if (extra.before) $('chat').insertBefore(li, extra.before); else $('chat').append(li);
  while ($('chat').children.length > 200) $('chat').firstChild.remove();
  if (role === 'err') caption(text, 'err');
  if (!extra.before) scrollChat();
  return { li, p };
}

/* Replay or copy any answer of Marvis. */
function bubbleActions(li, p) {
  const bar = el('div', 'bubble-actions');
  const replay = el('button', 'chip-btn', '🔊');
  replay.type = 'button'; replay.title = 'Say it again'; replay.setAttribute('aria-label', 'Say it again');
  replay.addEventListener('click', () => {
    speaker.unlock();
    speaker.stop();
    markSpeaking(li);
    const text = li.dataset.voice || p.textContent;
    text.split(/(?<=[.!?…])\s+/).filter(Boolean).forEach(sentence => speaker.say(sentence, pickLang(sentence)));
  });
  const copy = el('button', 'chip-btn', '⧉');
  copy.type = 'button'; copy.title = 'Copy'; copy.setAttribute('aria-label', 'Copy');
  copy.addEventListener('click', () => { navigator.clipboard?.writeText(p.textContent).then(() => toast('Copied.', 1200)).catch(() => {}); });
  bar.append(replay, copy);
  return bar;
}

let speakingBubble = null;
function markSpeaking(li) {
  speakingBubble?.classList.remove('speaking');
  speakingBubble = li || null;
  speakingBubble?.classList.add('speaking');
}

function scrollChat() {
  const chat = $('chat');
  requestAnimationFrame(() => { chat.scrollTop = chat.scrollHeight; });
}

function showThinking() {
  if ($('thinkingBubble')) return;
  const li = el('li', 'ai thinking');
  li.id = 'thinkingBubble';
  const dots = el('div', 'dots');
  dots.append(el('i'), el('i'), el('i'));
  li.append(dots);
  $('chat').append(li);
  scrollChat();
}

/* Voice bar: pause mid-sentence, resume exactly there, or stop. */
function voiceBar() {
  const busy = speaker.busy || speaker.paused;
  $('voiceBar').classList.toggle('show', Boolean(busy));
  $('vPause').hidden = Boolean(speaker.paused);
  $('vResume').hidden = !speaker.paused;
  $('voiceBar').classList.toggle('paused', Boolean(speaker.paused));
}

function resetChat() {
  conversation.length = 0;
  $('chat').replaceChildren();
  $('heard').textContent = '';
  caption('');
  $('telemetry').replaceChildren();
}

function telemetry(timing = {}, model = '') {
  const parts = [];
  if (timing.stt_ms != null) parts.push(['heard in', timing.stt_ms]);
  if (timing.first_token_ms != null) parts.push(['first word', timing.first_token_ms]);
  if (timing.total_ms != null) parts.push(['full reply', timing.total_ms]);
  const node = $('telemetry');
  node.replaceChildren();
  parts.forEach(([label, value], i) => {
    if (i) node.append('   ');
    node.append(`${label} `, el('b', '', ms(value)));
  });
  if (model) node.append(`   ${model}`);
}

/* ------------------------------------------------------------ the turn */
async function converse(payload, { userText, image } = {}) {
  stopReply(false);
  controller = new AbortController();
  const signal = controller.signal;
  if (camera.on && !payload.image) {
    const frame = camera.capture();
    if (frame) payload.image = frame.base64;
  }
  if (camera.on) payload.camera_session = true;
  if (lastTurnAt && Date.now() - lastTurnAt > FORGET_MS) conversation.length = 0;   // fresh start after a long pause
  lastTurnAt = Date.now();
  $('heard').textContent = ''; $('caption').textContent = ''; $('fb').replaceChildren();
  const history = conversation.slice(-8);
  let handoff = null;
  if (userText) { addBubble('user', userText, { image }); conversation.push({ role: 'user', content: userText }); caption(userText, 'user'); }
  setState('thinking');
  showThinking();
  if (mic && (!state.config.barge_in || mic.server)) { mic.release(); viz.setAnalyser(null); }   // the Mac mic cannot tell his voice from yours   // replies stay loud (see audio.js)
  else mic?.pause();
  let bubble = null, answer = '';
  // No spoken filler phrases: Marvis answers directly; the sphere shows it is thinking.
  let spokeSomething = false;
  const filler = null;
  replyLang = null;
  try {
    await stream('/api/converse', { ...payload, history }, event => {
      if (signal.aborted) return;
      switch (event.type) {
        case 'transcript':
          addBubble('user', event.text);
          conversation.push({ role: 'user', content: event.text });
          caption(event.text, 'user');
          replyLang = event.language || null;
          break;
        case 'vision': $('lensLabel').textContent = 'Looking'; break;
        case 'remembered':
          actionChip({ name: 'remember', label: 'Remembered', args: {}, result: event.fact, ok: true });
          break;
        case 'online':
                    pill(event.offline ? 'Memory' : 'Online', (event.names || []).join(' · '));
          break;
        case 'brain':
          if (event.name === 'cloud') {
            pill('Big brain');
          } else if (event.fallback) {
            pill('Local', 'big brain unavailable', false);
          }
          break;
        case 'pondering':
          break;                                   // thinking is shown on the sphere, never said out loud
        case 'mission': showMission(event); break;
        case 'library': pill('Library', (event.titles || [])[0] || ''); break;
        case 'waking': pill('Local brain', 'waking up…'); $('lensLabel').textContent = 'Waking up'; break;
        case 'mission_step': missionStep(event); break;
        case 'action':
          spokeSomething = true;
          if (event.mission_done) missionDone(event.mission_done);
          if (event.build_started) { hideCard(1500); watchBuilds(); }
          if (event.offers?.length) showOffers(event.offers);
          if (event.config) { state.config = event.config; document.dispatchEvent(new CustomEvent('config', { detail: event.config })); }
          if (event.instant) play('action');
          if (event.daily) {
            setTimeout(() => document.dispatchEvent(new CustomEvent('daily-changed')), 300);
            if (['remind', 'alarm'].includes(event.daily) && 'Notification' in window && Notification.permission === 'default') {
              try { Notification.requestPermission(); } catch {}
            }
          }
          actionChip(event);
          if (event.device) handoff = runDeviceAction(event) || handoff;
          break;
        case 'hint': toast(event.text); break;
        case 'delta':
          if (!bubble) { bubble = addBubble('ai streaming', ''); markSpeaking(bubble.li); }
          answer += event.text;
          renderWritten(bubble.p, answer);
          if (!speaker.busy) caption(tail(answer));
          scrollChat();
          break;
        case 'sentence':
          spokeSomething = true;
          speaker.say(event.text, pickLang(event.text), event.show);
          break;
        case 'done':
          if (event.handoff) break;
          bubble?.li.classList.remove('streaming');
          if (!bubble && event.answer) { bubble = addBubble('ai', event.display || event.answer); markSpeaking(bubble.li); }
          if (bubble && event.voice) bubble.li.dataset.voice = event.voice;
          conversation.push({ role: 'assistant', content: event.answer });
          if (bubble) {
            const asked = [...conversation].reverse().find(m => m.role === 'user')?.content || '';
            if (asked && event.model !== 'instant' && event.model !== 'online') $('fb').replaceChildren(feedbackRow(asked, event.answer));
          }
          if (!speaker.busy) caption(tail(event.display || event.answer, 220));
          telemetry(event.timing, event.model);
          break;
        case 'error':
          if (event.ignored) { caption(''); break; }          // echo or noise: say nothing, keep waiting
          if (event.soft) { caption(event.error, 'soft'); fadeLater(3000); break; }
          addBubble('err', event.error);
          caption('');
          setState('error');
          break;
      }
    }, { signal });
  } catch (error) {
    if (error.name !== 'AbortError') { addBubble('err', `Lost the connection to the companion: ${error.message}`); setState('error'); }
  } finally {
    clearTimeout(filler);
    $('thinkingBubble')?.remove();
    bubble?.li.classList.remove('streaming');
    if (controller?.signal === signal) controller = null;
    if (handoff && !signal.aborted) { await handoff(); return; }
    if (!signal.aborted) afterReply();
  }
}

/* ------------------------------------------------------------ missions and device offers */
let cardTimer = null;
function card({ kicker, title, steps, actions = true }) {
  clearTimeout(cardTimer);
  $('mcKicker').textContent = kicker;
  $('mcTitle').textContent = title;
  $('mcSteps').replaceChildren(...steps);
  $('mcActions').hidden = !actions;
  $('mcard').classList.remove('done');
  $('mcard').hidden = false;
}
function hideCard(delay = 0) { clearTimeout(cardTimer); cardTimer = setTimeout(() => { $('mcard').hidden = true; }, delay); }

function showMission(plan) {
  if (!plan.steps?.length) return;
  card({ kicker: 'Mission · waiting for your OK', title: plan.title, steps: plan.steps.map(s => el('li', '', s.text)) });
  $('mcAccept').hidden = false; $('mcCancel').textContent = 'Cancel';
  $('mcAccept').onclick = () => { $('mcActions').hidden = true; $('mcKicker').textContent = 'Mission · running';
    $('mcSteps').firstElementChild?.classList.add('run'); converse({ mission: 'accept' }, {}); };
  $('mcCancel').onclick = () => { hideCard(); converse({ mission: 'cancel' }, {}); };
}
function missionStep(step) {
  const li = $('mcSteps').children[step.index];
  if (!li) return;
  li.classList.remove('run'); li.classList.add(step.ok ? 'ok' : 'fail');
  if (!step.ok && step.said) li.append(el('small', '', step.said));
  li.nextElementSibling?.classList.add('run');
}
function missionDone(result) {
  $('mcKicker').textContent = result.done === result.total ? 'Mission · done' : `Mission · ${result.done}/${result.total} done`;
  $('mcard').classList.add('done');
  hideCard(6000);
}

/* New devices found: each one waits for Accept. */
function showOffers(offers) {
  const rows = offers.slice(0, 5).map(c => {
    const li = el('li', '', c.name);
    li.append(el('small', '', c.label || ''));
    const yes = el('button', 'primary small', 'Connect');
    yes.type = 'button';
    yes.style.marginTop = '6px';
    yes.addEventListener('click', async () => {
      li.classList.add('run'); yes.remove();
      const r = await fetch('/api/discover', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ op: 'accept', key: c.key }) }).then(x => x.json()).catch(() => ({ ok: false, error: 'No answer.' }));
      li.classList.remove('run'); li.classList.add(r.ok ? 'ok' : 'fail');
      li.append(el('small', '', r.ok ? r.message : r.error));
      if (r.ok) speaker.say(r.message, 'en');
    });
    li.append(yes);
    return li;
  });
  card({ kicker: 'New device', title: offers.length > 1 ? `${offers.length} devices found` : offers[0].name, steps: rows, actions: true });
  $('mcAccept').hidden = true;
  $('mcCancel').textContent = 'Not now';
  $('mcCancel').onclick = () => {
    offers.forEach(c => fetch('/api/discover', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ op: 'ignore', key: c.key }) }).catch(() => {}));
    hideCard(); $('mcAccept').hidden = false; $('mcCancel').textContent = 'Cancel';
  };
}

/* A build runs in the background: when it finishes, Marvis says how it went. */
const announced = new Set();
let buildTimer = null;
async function watchBuilds() {
  clearTimeout(buildTimer);
  try {
    const r = await fetch('/api/builds').then(x => x.json());
    const jobs = r.jobs || [];
    for (const j of jobs) {
      const key = `${j.name}@${j.started}`;
      if (!j.running && j.summary && !announced.has(key)) {
        announced.add(key);
        pill(j.ok ? 'Built' : 'Build failed', j.name, j.ok);
        play('action');
        speaker.say(j.summary, j.fr ? 'fr' : 'en');
      }
    }
    if (jobs.some(j => j.running)) buildTimer = setTimeout(watchBuilds, 4000);
  } catch {}
}

async function watchForDevices() {
  try {
    const r = await fetch('/api/discover').then(x => x.json());
    const fresh = (r.announce || []).filter(c => c.controllable);
    if (fresh.length && $('mcard').hidden) { showOffers(fresh); pill('New device', fresh[0].name); play('action'); }
  } catch {}
}

/* ------------------------------------------------------------ actions */
function actionChip(event) {
  const detail = event.name === 'set_timer' ? `${event.args?.minutes ?? 1} min` :
    event.name === 'camera' ? (event.args?.on === false ? 'off' : 'on') :
    (event.result || '').split('\n')[0].slice(0, 48);
  pill(event.label || event.name, event.name === 'look' ? '' : detail, event.ok !== false);
}

async function ensureCamera() {
  if (!camera.on) await toggleCamera();
  for (let i = 0; i < 20 && camera.on && !camera.capture(); i++) await new Promise(r => setTimeout(r, 100));
  await new Promise(r => setTimeout(r, 250));   // let exposure settle
  return camera.capture();
}

const timers = [];
function runDeviceAction({ name, args = {} }) {
  if (name === 'look') {
    // The AI asked to see: open the camera, then ask again with the frame.
    return async () => {
      const frame = await ensureCamera();
      if (!frame) { addBubble('err', 'The camera could not start, so I cannot look right now.'); afterReply(); return; }
      converse({ text: args.question, image: frame.base64, look: true });
    };
  }
  if (name === 'camera') { if (Boolean(args.on ?? true) !== camera.on) toggleCamera(); }
  if (name === 'take_photo') takePhoto();
  if (name === 'set_timer') {
    const minutes = Number(args.minutes) || 1;
    const label = args.label || `${minutes} minute timer`;
    timers.push(setTimeout(() => {
      toast(`Timer done: ${label}`, 8000);
      speaker.say(`Your ${label} is done.`, 'en');
    }, minutes * 60000));
  }
  if (name === 'take_video') startVideo(Number(args.seconds) || 30);
  if (name === 'stop_video') stopVideo();
  if (name === 'open_translator') {
    // Hand the microphone to the translator right after "Translator on" is spoken.
    stopMic();
    setTimeout(() => { speaker.stop(); setState('idle'); openTranslator(args.language_a, args.language_b); }, 900);
  }
  return null;
}

/* ------------------------------------------------------------ photos and videos */
const postJson = (url, body = {}) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  .then(r => r.json()).catch(() => ({ ok: false, error: 'Marvis did not answer.' }));

async function takePhoto() {
  const frame = await ensureCamera();
  if (!frame) { toast('The camera is not available.'); return; }
  flash();
  let r;
  if (camera.mode === 'server') r = await postJson('/api/camera/photo');      // full resolution, from the Mac camera
  else {
    const big = camera.capture(1920) || frame;
    r = await postJson('/api/photo', { image: big.base64 });
  }
  if (!r.ok) { toast(r.error || 'Could not take the photo.'); return; }
  play('action');
  addMedia('photo', r);
}

function flash() {
  const f = $('camFlash');
  f.classList.remove('go'); void f.offsetWidth; f.classList.add('go');
}

/* A photo or a video in the conversation: tap a photo to see it big, ask Marvis about it, or play the video. */
function addMedia(kind, r) {
  const li = el('li', `ai media ${kind}`);
  const head = el('div', 'meta');
  head.append(el('span', 'who', 'Marvis'), el('time', '', new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })));
  li.append(head);
  const box = el('div', 'media-box');
  if (kind === 'photo') {
    const img = el('img', 'shot');
    img.src = r.url; img.alt = 'Photo'; img.loading = 'lazy';
    img.addEventListener('click', () => { $('lightboxImg').src = r.url; $('lightbox').hidden = false; });
    box.append(img);
  } else {
    const v = el('video', 'clip');
    v.src = r.url; v.controls = true; v.preload = 'metadata'; v.playsInline = true;
    box.append(v);
  }
  const info = el('p', 'media-info', kind === 'photo' ? `Photo saved · ${r.name}`
    : `Video saved · ${Math.round(r.seconds || 0)} s · ${r.mb} MB${r.sound ? '' : ' · no sound'} · ${r.name}`);
  box.append(info);
  li.append(box);
  const bar = el('div', 'bubble-actions');
  if (kind === 'photo') {
    const ask = el('button', 'chip-btn', 'Describe it');
    ask.type = 'button';
    ask.addEventListener('click', async () => {
      const blob = await fetch(r.url).then(x => x.blob());
      const b64 = await new Promise(res => { const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(',')[1]); fr.readAsDataURL(blob); });
      speaker.unlock();
      const text = 'Describe this photo briefly and read any important text.';
      converse({ text, image: b64, look: true }, { userText: text });
    });
    bar.append(ask);
  }
  const path = el('button', 'chip-btn', 'Copy path');
  path.type = 'button';
  path.addEventListener('click', () => navigator.clipboard?.writeText(r.path).then(() => toast('Path copied.', 1200)).catch(() => {}));
  bar.append(path);
  li.append(bar);
  $('chat').querySelector('.empty')?.remove();
  $('chat').append(li);
  scrollChat();
}

let recorder = null, recordTimer = null, recordTick = null, serverRec = false;
function recordingUi(on, started = Date.now()) {
  document.body.classList.toggle('recording', on);
  document.dispatchEvent(new CustomEvent('rec', { detail: { on } }));
  clearInterval(recordTick);
  $('recBtn').classList.toggle('on', on);
  $('recLabel').textContent = on ? 'Stop 0:00' : 'Video';
  $('camBadgeText').textContent = on ? 'REC 0:00' : 'LIVE';
  if (!on) { $('lensLabel').textContent = LABELS[document.body.dataset.state] || ''; return; }
  recordTick = setInterval(() => {
    const s = Math.round((Date.now() - started) / 1000);
    const t = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
    $('recLabel').textContent = `Stop ${t}`;
    $('camBadgeText').textContent = `REC ${t}`;
    $('lensLabel').textContent = `● ${t}`;
  }, 500);
}

async function startVideo(seconds = 120) {
  if (recorder || serverRec) { toast('Already recording.'); return; }
  const frame = await ensureCamera();
  if (!frame) { toast('The camera is not available.'); return; }
  if (camera.mode === 'server') {
    const r = await postJson('/api/camera/record', { seconds });
    if (!r.ok) { toast(r.error || 'Could not start the video.'); return; }
    serverRec = true;
    play('action');
    recordingUi(true);
    if (!r.sound) toast('Recording without sound: the microphone could not open.', 4000);
    recordTimer = setTimeout(stopVideo, seconds * 1000 + 300);
    return;
  }
  if (!camera.stream) { toast('The camera is not available.'); return; }
  const tracks = [...camera.stream.getVideoTracks()];
  let audioStream = null;
  try { audioStream = await navigator.mediaDevices.getUserMedia({ audio: true }); tracks.push(...audioStream.getAudioTracks()); } catch {}
  const type = ['video/mp4', 'video/webm;codecs=vp9,opus', 'video/webm'].find(t => window.MediaRecorder?.isTypeSupported?.(t)) || '';
  const chunks = [];
  recorder = new MediaRecorder(new MediaStream(tracks), type ? { mimeType: type, videoBitsPerSecond: 2_500_000 } : undefined);
  recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
  recorder.onstop = async () => {
    audioStream?.getTracks().forEach(t => t.stop());
    clearTimeout(recordTimer);
    recordingUi(false);
    const blob = new Blob(chunks, { type: recorder?.mimeType || type || 'video/webm' });
    recorder = null;
    const r = await fetch('/api/video', { method: 'POST', headers: { 'Content-Type': blob.type }, body: blob }).then(x => x.json()).catch(() => ({}));
    if (r.ok) addMedia('video', { ...r, mb: Math.round(blob.size / 1e5) / 10, sound: true });
    else toast(r.error || 'Could not save the video.');
  };
  recorder.start(1000);
  recordingUi(true);
  recordTimer = setTimeout(stopVideo, seconds * 1000);
}

async function stopVideo() {
  clearTimeout(recordTimer);
  if (serverRec) {
    serverRec = false;
    recordingUi(false);
    $('recLabel').textContent = 'Saving…';
    $('recBtn').disabled = true;
    const r = await postJson('/api/camera/record/stop');
    $('recBtn').disabled = false;
    $('recLabel').textContent = 'Video';
    if (r.ok) { play('action'); addMedia('video', r); } else toast(r.error || 'Could not save the video.');
    return;
  }
  if (recorder && recorder.state !== 'inactive') recorder.stop();
}

function pickLang(sentence) {
  // Script-based guesses are reliable; for other Latin-script languages trust Whisper's detection.
  const guessed = guessLanguage(sentence);
  if (['ar', 'zh', 'ja', 'ru', 'es'].includes(guessed)) return guessed;
  if (replyLang && !['en', 'fr', 'ar', 'zh', 'ja', 'ru', 'es'].includes(replyLang)) return replyLang;
  return guessed;
}

/* After each reply Marvis stops and waits for YOU: it ignores the echo of its own voice, does not answer
   noise, and if you say nothing it goes to sleep (tap the orb to wake it). */
const ECHO_HOLD_MS = 700;
let waitTimer = null, replyEndedAt = 0;
function waitForYou() {
  clearTimeout(waitTimer);
  replyEndedAt = Date.now();
  const mode = state.config.after_reply || 'listen';
  if (!mic) { setState('idle'); return; }
  if (mode === 'stop') { stopMic(); setState('idle'); return; }
  if (mic.released) {
    const m = mic;
    m.listen().then(() => { if (mic === m) { viz.setAnalyser(m.analyser); m.resume(350); } })
      .catch(() => { if (mic === m) { mic = null; setState('idle'); toast('The microphone could not restart. Tap the lens.'); } });
  } else mic.resume(ECHO_HOLD_MS);
  setState('listening');
  const seconds = Number(state.config.listen_seconds) || 20;
  if (state.config.always_listen !== false) return;   // always-on conversation: keep listening, never sleep
  waitTimer = setTimeout(() => {               // nobody spoke: sleep quietly
    if (mic && document.body.dataset.state === 'listening' && !mic.speaking) { stopMic(); setState('idle'); }
  }, seconds * 1000);
}

function afterReply() {
  if (speaker.busy) { setState('speaking'); return; }
  if (document.body.dataset.state === 'error') {
    if (mic) setTimeout(() => { if (document.body.dataset.state === 'error' && mic) waitForYou(); }, 1800);
    return;
  }
  waitForYou();
}

function stopReply(updateState = true) {
  if (controller) { controller.abort(); controller = null; }
  speaker.stop();
  if (mic?.server) fetch('/api/listen/quiet', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
  if (updateState) { if (mic) waitForYou(); else setState('idle'); }
}

/* ------------------------------------------------------------ voice loop */
// Mic levels arrive ~45 times a second; paint them at most once per frame.
let pendingLevel = 0, levelQueued = false, shownLevel = 0;
function setLevel(level) {
  pendingLevel = level;
  if (levelQueued) return;
  levelQueued = true;
  requestAnimationFrame(() => {
    levelQueued = false;
    shownLevel = shownLevel * 0.55 + pendingLevel * 0.45;   // smooth, no jitter
    $('lens').style.setProperty('--level', shownLevel.toFixed(3));
    viz.setLevel(shownLevel);
  });
}

/* Like a person listening: a small "Mm-hm." right after you finish a real sentence, while the answer is prepared.
   Not after very short words, not every time, never the same one twice in a row. */
const REACTIONS = ['Mm-hm.', 'Mm.', 'Hmm.', 'Right.', 'Yeah.', 'Okay.'];
let lastReaction = '';
function backchannel(seconds) {
  if (state.config.backchannel === false || seconds < 0.9 || Math.random() < 0.25) return;
  const pool = REACTIONS.filter(r => r !== lastReaction);
  const pick = pool[Math.floor(Math.random() * pool.length)];
  setTimeout(() => {
    if (speaker.busy && speaker.playing) return;                 // the answer is already talking
    if (speaker.quick(pick, 'en')) lastReaction = pick;
  }, 260);
}

async function startMic() {
  speaker.unlock();
  unlockSfx();
  if (state.config.backchannel !== false) speaker.warm(REACTIONS, 'en');   // pre-render so they play instantly
  mic = new Mic({ silenceMs: 540 });   // a little quicker to notice you've finished
  mic.preferName = state.config.audio_in_name || '';
  mic.on('level', level => setLevel(level))
    .on('start', () => { clearTimeout(waitTimer); if (document.body.dataset.state !== 'thinking') caption('…', 'user'); })
    .on('discard', () => { if (document.body.dataset.state === 'listening') waitForYou(); })
    .on('partial', samples => livePartial(samples))
    .on('end', samples => {
      play('send');
      clearTimeout(waitTimer);
      backchannel(samples.length / 16000);
      converse({ audio: toBase64(wavBytes(samples)), since_reply_ms: replyEndedAt ? Date.now() - replyEndedAt : 99999 });
    })
    .on('interrupt', () => {
      if (state.config.barge_in && (speaker.busy || controller)) { stopReply(); caption('Go ahead…', 'soft'); }
    });
  try {
    // The window's microphone first; if it is refused or does not answer within 3.5 s (Marvis.app),
    // the Mac's own microphone takes over, with the same voice detection.
    let timer;
    const timeout = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('mic-timeout')), 3500); });
    const webMic = mic;
    try {
      if (usingMacMic) throw new Error('mac-mic');          // already known: skip the 3.5 s wait
      const opening = webMic.start();
      opening.catch(() => {});
      timeout.catch(() => {});
      await Promise.race([opening, timeout]).catch(error => { opening.then(() => webMic.stop(), () => {}); throw error; });
    }
    catch (first) {
      try { webMic.stop(); } catch {}
      const handlers = mic.listeners;
      mic = new ServerMic();
      mic.listeners = handlers;
      mic.on('error', message => { stopMic(); setState('idle'); toast(message); });
      await mic.start();
      if (!usingMacMic) { usingMacMic = true; toast('Listening with the Mac microphone.'); }
    } finally { clearTimeout(timer); }
    viz.setAnalyser(mic.analyser);
    play('listen');
    setState('listening');
    caption('');
  } catch (error) {
    mic = null;
    setState('idle');
    toast(error.name === 'NotAllowedError' ? 'Allow the microphone for this page, then tap the lens again.' : error.message);
  }
}
let usingMacMic = false;

async function livePartial(samples) {
  if (!state.config.live_captions || partialBusy || document.body.dataset.state === 'thinking') return;
  partialBusy = true;
  try {
    const response = await fetch('/api/transcribe', { method: 'POST', headers: { 'Content-Type': 'audio/wav' }, body: wavBytes(samples) });
    const result = await response.json();
    if (result.ok && result.text && document.body.dataset.state === 'listening') caption(tail(result.text, 120), 'user');
  } catch {} finally { partialBusy = false; }
}

function stopMic() {
  if (mic) play('off');
  viz.setAnalyser(null);
  viz.setLevel(0);
  mic?.stop();
  mic = null;
  $('lens').style.setProperty('--level', '0');
}

let skipLens = 0;   // the click that just started always-on listening must not turn it off again
function onLens() {
  if (Date.now() - skipLens < 800) return;
  const current = document.body.dataset.state;
  if (current === 'thinking' || current === 'speaking') { stopReply(); return; }
  if (mic) { stopMic(); setState('idle'); }
  else startMic();
}

/* ------------------------------------------------------------ camera */
async function toggleCamera() {
  if (camera.on) {
    if (serverRec || recorder) await stopVideo();     // save the clip before the camera closes
    camera.stop();
    fetch('/api/preload', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
  }
  else {
    $('camButton').setAttribute('aria-busy', 'true');
    try { await camera.start(); }
    catch (error) { toast(error.name === 'NotAllowedError' ? 'Allow the camera for this page to use vision.' : error.message, 7000); }
    $('camButton').removeAttribute('aria-busy');
  }
  cameraUi();
}

function cameraUi() {
  document.body.classList.toggle('camera-on', camera.on);
  if (!camera.on) { showDetections([]); $('camSubs').classList.remove('show'); }
  else if (camera.size) $('lens').style.setProperty('--cam-ar', `${camera.size[0]} / ${camera.size[1]}`);
  $('camButton').setAttribute('aria-pressed', String(camera.on));
  document.dispatchEvent(new CustomEvent('camera', { detail: { on: camera.on, stream: camera.stream } }));
  $('lookButton').disabled = !camera.on;
}

function look() {
  const frame = camera.capture();
  if (!frame) { toast('The camera is still starting. Try again in a second.'); return; }
  const text = $('ask').value.trim() || 'Describe everything you can see in front of me, and read any text.';
  $('ask').value = '';
  speaker.unlock();
  converse({ text, image: frame.base64, look: true }, { userText: text, image: frame.url });
}

async function photo(event) {
  const file = event.target.files?.[0];
  event.target.value = '';
  if (!file) return;
  try {
    const jpeg = await fileToJpeg(file);
    const text = $('ask').value.trim() || 'Describe this photo briefly and read any important text.';
    $('ask').value = '';
    speaker.unlock();
    converse({ text, image: jpeg.base64, look: true }, { userText: text, image: jpeg.url });
  } catch (error) { toast(error.message); }
}

/* Used by the Home dashboard's quick actions. */
export function runCommand(text) {
  speaker.unlock();
  unlockSfx();
  return converse({ text }, { userText: text });
}
export function startTalking() { speaker.unlock(); if (!mic) startMic(); }
export function isTalking() { return Boolean(mic); }

/* Bluetooth glasses / earbuds button: play/pause starts or stops talking.
   Browsers only send media keys to a page that is playing audio, so a silent loop keeps the session alive. */
let mediaAudio = null, mediaArmed = false;
function mediaButton(on) {
  if (!('mediaSession' in navigator)) return;
  if (!on) {
    mediaAudio?.pause(); mediaAudio = null;
    for (const a of ['play', 'pause', 'nexttrack', 'previoustrack']) try { navigator.mediaSession.setActionHandler(a, null); } catch {}
    return;
  }
  if (!mediaAudio) {
    const silence = new Blob([wavBytes(new Float32Array(16000))], { type: 'audio/wav' });
    mediaAudio = new Audio(URL.createObjectURL(silence));
    mediaAudio.loop = true;
    mediaAudio.volume = 0.01;
  }
  mediaAudio.play().catch(() => {});
  navigator.mediaSession.metadata = new MediaMetadata({ title: state.config.assistant_name || 'Marvis', artist: 'Tap to talk' });
  const press = () => { onLens(); mediaAudio?.play().catch(() => {}); navigator.mediaSession.playbackState = 'playing'; };
  for (const a of ['play', 'pause', 'nexttrack', 'previoustrack']) try { navigator.mediaSession.setActionHandler(a, press); } catch {}
  navigator.mediaSession.playbackState = 'playing';
}

export function configureSpeaker(config) {
  if (mediaArmed) mediaButton(config.media_button !== false);
  speaker.engine = 'kokoro';
  speaker.outName = config.audio_out_name || '';
  speaker.gender = 'male';
  speaker.rate = config.voice_speed || 1;
  speaker.pauseMs = config.sentence_pause_ms ?? 250;
  sfx.enabled = config.ui_sounds !== false;
}

/* The avatar, chosen in Settings: "human" (the human hologram from a real portrait, default), "body" (the from-scratch hologram body),
   "image" (the living reference picture) or "classic" (the lens). If WebGL or a file fails, the lens stays. */
const AVATAR_KEY = 'marvis.avatar';
const avatarMode = () => (['wave', 'human', 'body', 'image', 'classic'].includes(localStorage.getItem(AVATAR_KEY)) ? localStorage.getItem(AVATAR_KEY) : 'holo');
async function mountAvatar() {
  const mode = avatarMode();
  if (mode === 'classic') return;
  try {
    if (mode === 'holo' || mode === 'wave') {
      const { Hologram } = await import('./holo.js');
      const label = document.createElement('div');
      label.className = 'holo-label';
      $('bodyStage').appendChild(label);
      const holo = new Hologram($('bodyCanvas'), viz, label, { waveOnly: mode === 'wave' });   // 'wave': keep the voice wave, no body
      window.__body = holo;                                        // setState() drives it like the body
      document.body.classList.add('body-3d', 'holo-only');
      // camera and voice live in the chat panel; the stage shows only him
      const actions = document.querySelector('.chat-actions');
      for (const id of ['muteButton', 'camButton']) { const btn = $(id); btn.classList.add('chat-icon'); actions.prepend(btn); }
      const nc = $('newChat'); nc.title = 'New chat'; nc.setAttribute('aria-label', 'New chat'); nc.classList.add('chat-icon', 'chat-new');
      nc.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>';
      // first tap: he assembles in front of you, then starts listening; after that a tap works like the lens
      $('bodyStage').addEventListener('click', () => {
        if (holo.create()) setTimeout(() => { if (!document.body.dataset.state || document.body.dataset.state === 'idle') onLens(); }, 4600);
        else if (state.config.always_listen !== false && mic && document.body.dataset.state === 'listening') return;   // always on: tapping him never mutes
        else onLens();
      });
    } else if (mode === 'human') {
      const { Human } = await import('./human.js');
      const human = new Human($('bodyCanvas'), viz);
      await human.ready;                                           // the portrait must load first
      window.__body = human;                                       // setState() drives it like the body
      document.body.classList.add('body-3d');
      $('bodyStage').addEventListener('click', onLens);            // tapping him = tapping the lens
    } else if (mode === 'body') {
      const { Body } = await import('./body/body.js');
      window.__body = new Body($('bodyCanvas'), viz);
      document.body.classList.add('body-3d');
      $('bodyStage').addEventListener('click', onLens);            // tapping the body = tapping the lens
    } else {
      const { Avatar } = await import('./avatar.js');
      const avatar = new Avatar($('avatarCanvas'));
      await avatar.ready;                                          // the picture must load first
      window.__avatar = avatar;
      document.body.classList.add('avatar-3d');
      const wrap = $('avatarWrap');
      wrap.addEventListener('click', onLens);
      wrap.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onLens(); } });
    }
  } catch (error) {
    console.warn('[avatar] using the classic lens instead:', error);
  }
}

/* Always-on conversation: as soon as Marvis opens he starts listening, and every time you speak he answers by voice.
   If the window needs a first click before it may use the microphone, the first click anywhere starts it. */
function autoListen() {
  let tries = 0;
  const go = () => {
    if (!state.config || !Object.keys(state.config).length) { if (tries++ < 50) setTimeout(go, 200); return; }
    if (state.config.always_listen === false || mic) return;
    const holo = window.__body;
    const begin = () => { if (!mic && (!document.body.dataset.state || document.body.dataset.state === 'idle')) startMic(); };
    if (holo?.create && holo.create()) setTimeout(begin, 4600); else begin();
    const firstTouch = () => { document.removeEventListener('pointerdown', firstTouch, true); speaker.unlock(); if (!mic) { skipLens = Date.now(); begin(); } };
    document.addEventListener('pointerdown', firstTouch, true);
  };
  setTimeout(go, 600);
}

export function initAssistant() {
  mountAvatar();
  autoListen();
  const avatarSelect = $('sAvatar');
  avatarSelect.value = avatarMode();
  avatarSelect.addEventListener('change', () => { localStorage.setItem(AVATAR_KEY, avatarSelect.value); location.reload(); });
  // The conversation panel can be hidden to give the body the whole screen.
  const chatToggle = $('chatToggle');
  chatToggle.addEventListener('click', () => {
    const closed = document.body.classList.toggle('chat-closed');
    chatToggle.textContent = closed ? 'Chat' : 'Hide';
    chatToggle.setAttribute('aria-expanded', String(!closed));
  });
  // Talk mode: one big button, chat out of the way, just the two of you speaking.
  const talk = document.createElement('button');
  talk.type = 'button'; talk.id = 'talkBtn'; talk.className = 'talk-btn';
  talk.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3"/></svg><span>Talk</span>';
  document.body.appendChild(talk);
  const setTalk = on => {
    document.body.classList.toggle('talk-mode', on);
    document.body.classList.toggle('chat-closed', on);
    chatToggle.textContent = on ? 'Chat' : 'Hide';
    talk.querySelector('span').textContent = on ? 'Back to chat' : 'Talk';
    try { localStorage.setItem('marvis.talk', on ? '1' : ''); } catch {}
    window.dispatchEvent(new Event('resize'));
    if (on) { speaker.unlock(); skipLens = Date.now(); if (!mic) startMic(); }
  };
  talk.addEventListener('click', event => { event.stopPropagation(); setTalk(!document.body.classList.contains('talk-mode')); });
  try { if (localStorage.getItem('marvis.talk')) setTimeout(() => setTalk(true), 800); } catch {}
  speaker.on('analyser', analyser => viz.setVoiceAnalyser(analyser))
    .on('word', strength => viz.pulse(strength))
    .on('utterance', u => window.__body?.speak?.(u))                 // lip sync: each sound gets its mouth shape
    .on('audio', audio => audio.addEventListener('timeupdate', () => viz.pulse(0.7)))
    .on('sentence', text => caption(tail(text, 180)))
    .on('start', () => { setState('speaking'); voiceBar(); })
    .on('idle', () => { voiceBar(); markSpeaking(null); if (controller) setState('thinking'); else afterReply(); })
    .on('paused', paused => { voiceBar(); document.body.dataset.paused = paused ? 'yes' : ''; $('lensLabel').textContent = paused ? 'Paused' : ''; })
    .on('error', message => toast(message));
  $('lens').addEventListener('click', onLens);
  $('camButton').addEventListener('click', toggleCamera);
  $('lookButton').addEventListener('click', look);
  $('shotBtn').addEventListener('click', () => { speaker.unlock(); takePhoto(); });
  $('recBtn').addEventListener('click', () => { if (serverRec || recorder) stopVideo(); else startVideo(120); });
  $('lightboxClose').addEventListener('click', () => { $('lightbox').hidden = true; });
  $('lightbox').addEventListener('click', e => { if (e.target === $('lightbox')) $('lightbox').hidden = true; });
  $('photoInput').addEventListener('change', photo);
  $('newChat').addEventListener('click', () => { stopReply(); resetChat(); });
  $('vPause').addEventListener('click', () => { speaker.pause(); voiceBar(); });
  $('vResume').addEventListener('click', () => { speaker.unlock(); speaker.resume(); voiceBar(); });
  $('vStop').addEventListener('click', () => { stopReply(); voiceBar(); });
  $('muteButton').addEventListener('click', () => {
    const muted = $('muteButton').getAttribute('aria-pressed') !== 'true';
    $('muteButton').setAttribute('aria-pressed', String(muted));
    speaker.enabled = !muted;
    if (muted) speaker.stop();
    toast(muted ? 'Replies will be shown, not spoken.' : 'Replies will be spoken.', 2000);
  });
  const openKeyboard = (open = !$('composer').classList.contains('open')) => {
    $('composer').classList.toggle('open', open);
    $('kbButton').setAttribute('aria-pressed', String(open));
    if (open) $('ask').focus(); else $('ask').blur();
  };
  $('kbButton').addEventListener('click', () => openKeyboard());
  document.addEventListener('keydown', event => {
    if ($('assistant').hidden || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key.length === 1 && event.key !== ' ' && document.activeElement === document.body) openKeyboard(true);
  });
  $('ask').addEventListener('blur', () => { if (!$('ask').value) setTimeout(() => openKeyboard(false), 150); });
  const tick = () => { $('gClock').textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); };
  tick(); setInterval(tick, 15000);
  // Live weather next to the clock (cached on the server, refreshed every 15 minutes).
  const glance = async () => {
    try {
      const g = await fetch('/api/glance').then(r => r.json());
      if (!g.ok) return;
      $('gWeather').hidden = false;
      $('gWeather').textContent = `${g.temp}°`;
      $('gWeather').title = `${g.place}: ${g.sky}`;
    } catch {}
  };
  glance(); setInterval(glance, 5 * 60000); setTimeout(glance, 8000);
  // Reminders and alarms: the Mac keeps time; the page says them out loud when they are due.
  const reminders = async () => {
    try {
      const r = await fetch('/api/daily/due').then(res => res.json());
      for (const item of r.due || []) {
        play('done');
        if (item.kind === 'alarm') { setTimeout(() => play('done'), 600); setTimeout(() => play('done'), 1200); }
        unfade();
        caption(item.say);
        speaker.say(item.say, guessLanguage(item.say));
        try { if ('Notification' in window && Notification.permission === 'granted') new Notification('Marvis', { body: item.say }); } catch {}
      }
      const next = r.next;
      $('gNext').hidden = !next;
      if (next) {
        const d = new Date(next.due * 1000);
        const soon = d - Date.now() < 86400000;
        $('gNext').textContent = soon ? `⏰ ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })}` : '';
        $('gNext').hidden = !soon;
        $('gNext').title = next.kind === 'alarm' ? 'Alarm' : next.text;
      }
    } catch {}
  };
  setInterval(reminders, 15000); setTimeout(reminders, 2500);
  document.addEventListener('daily-changed', reminders);
  setInterval(watchForDevices, 60000); setTimeout(watchForDevices, 30000);
  $('composer').addEventListener('submit', event => {
    event.preventDefault();
    const text = $('ask').value.trim();
    if (!text) return;
    $('ask').value = '';
    speaker.unlock();
    unlockSfx();
    converse({ text }, { userText: text });
  });
  // Any click on the page unlocks sound, so replies are audible even if they arrive later.
  document.addEventListener('pointerdown', () => {
    speaker.unlock(); unlockSfx();
    if (!mediaArmed) { mediaArmed = true; mediaButton(state.config.media_button !== false); }   // needs one tap first
  }, { passive: true });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') stopReply();
    if ((event.key === 'p' || event.key === 'P') && event.target === document.body && (speaker.busy || speaker.paused)) {
      if (speaker.paused) speaker.resume(); else speaker.pause();
      voiceBar();
    }
    if (event.code === 'Space' && event.target === document.body && !$('assistant').hidden) { event.preventDefault(); onLens(); }
  });
  document.querySelector('#assistant .room')?.classList.add('chat-ui');
  $('chat').hidden = false;
  $('newChat').hidden = false;
  $('composer').classList.add('open');
  resetChat();
  restoreRecent();
  setState('idle');
}

/* Pick the conversation up where it stopped (last 3 hours), so a reload does not wipe the context. */
async function restoreRecent() {
  try {
    const items = await fetch('/api/history').then(r => r.json());
    // The whole recent conversation is visible in the chat (newest last).
    const shown = items.filter(i => (i.kind === 'assistant' || i.kind === 'vision') && i.output && i.input).slice(0, 40).reverse();
    if (shown.length && !$('chat').children.length) {
      for (const item of shown) {
        addBubble('user', item.input, { time: item.time });
        const b = addBubble('ai', item.output, { time: item.time });
        b.li.classList.add('past');
      }
      const divider = el('li', 'divider', 'Earlier');
      $('chat').prepend(divider);
      scrollChat();
    }
    const since = Date.now() - 3 * 3600 * 1000;
    const recent = items.filter(i => (i.kind === 'assistant' || i.kind === 'vision') && Date.parse(i.time) > since && i.output)
      .slice(0, 6).reverse();
    if (!recent.length || conversation.length) return;
    // Kept as context only: the screen stays clean, but Marvis still knows what you talked about.
    for (const item of recent) conversation.push({ role: 'user', content: item.input }, { role: 'assistant', content: item.output });
    lastTurnAt = Date.parse(recent[recent.length - 1].time) || Date.now();
  } catch {}
}
