/* App shell: navigation, configuration, and engine health. */
import { api } from './api.js';
import { configureSpeaker, initAssistant } from './assistant.js';
import { fillSettings, initPages, loadDiagnostics, loadHistory, loadModels, renderStatus } from './pages.js';
import { homeVisible, initHome } from './home.js';
import { initTeach, loadTeach } from './teach.js';
import { initDevices, loadDevices } from './devices.js';
import { initHub, loadHub } from './models.js';
import { initBuild, loadBuilds } from './build.js';
import { initToday, loadToday } from './today.js';
import { initLoop, loadLoop } from './loop.js';
import { initLibrary, loadLibrary } from './library.js';
import { state } from './state.js';
import { configureTranslatorSpeaker, initTranslator, initTranslatorLanguages, stopTranslator } from './translate.js';

const $ = id => document.getElementById(id);
const PAGES = ['home', 'assistant', 'today', 'translate', 'devices', 'build', 'engines', 'history', 'settings'];
let healthTimer = null;

function show(page) {
  if (!PAGES.includes(page)) page = 'assistant';
  for (const id of PAGES) $(id).hidden = id !== page;
  document.querySelectorAll('.tab').forEach(tab => {
    if (tab.dataset.page === page) tab.setAttribute('aria-current', 'page');
    else tab.removeAttribute('aria-current');
  });
  if (page !== 'translate') stopTranslator();
  homeVisible(page === 'home');
  if (page === 'history') loadHistory();
  if (page === 'settings') { loadTeach(); loadLibrary(); loadLoop(); }
  if (page === 'build') loadBuilds();
  if (page === 'today') loadToday();
  if (page === 'devices') loadDevices();
  if (page === 'engines') { refreshHealth(); loadModels(); loadDiagnostics(); loadHub(); }
  if (location.hash !== `#${page}`) history.replaceState(null, '', `#${page}`);
}

function summary(h) {
  const parts = [];
  if (h.cloud_active) parts.push(`Cloud brain ${h.cloud_model || ''} answering${h.ollama_server_available ? '' : ' · Ollama asleep'}`);
  else if (!h.ollama_server_available) parts.push('Ollama is off');
  else if (!h.ollama_model_available) parts.push(`${h.ollama_model} not installed`);
  else parts.push(`${h.ollama_model} ready`);
  parts.push(h.whisper_cli_exists && h.whisper_model_exists ? 'Whisper ready' : 'Whisper missing');
  if (h.vision_model_available) parts.push('vision ready');
  if (h.warm?.started && h.warm.seconds == null) parts.unshift('Loading models');
  if (h.free_disk_gb != null && h.free_disk_gb < 5) parts.push(`only ${h.free_disk_gb} GB disk free — this slows the AI (see Engines)`);
  return parts.join(', ');
}

async function refreshHealth() {
  const h = await api('/api/health');
  const dot = $('engineDot'), rail = $('railStatus');
  if (!h || h.ok === false) {
    $('engineLine').textContent = 'Companion offline — run start_ai_glasses_app.command';
    document.body.classList.add('engine-problem');
    dot.className = 'dot bad';
    rail.className = 'rail-status bad';
    schedule(4000);
    return;
  }
  state.health = h;
  const ready = (h.ollama_model_available || h.cloud_active) && h.whisper_cli_exists && h.whisper_model_exists;
  const warming = h.warm?.started && h.warm.seconds == null;
  const level = ready && !warming ? 'ok' : (h.ollama_server_available || h.cloud_active ? 'warn' : 'bad');
  dot.className = `dot ${level}`;
  rail.className = `rail-status ${level}`;
  $('engineLine').textContent = level === 'ok' ? '' : summary(h);
  document.body.classList.toggle('engine-problem', level === 'bad');
  renderStatus(h);
  schedule(warming ? 2000 : 20000);
}

function schedule(delay) { clearTimeout(healthTimer); healthTimer = setTimeout(refreshHealth, delay); }

function applyConfig(config) {
  state.config = config;
  configureSpeaker(config);
  configureTranslatorSpeaker(config);
}

async function boot() {
  document.querySelectorAll('.tab').forEach(tab => tab.addEventListener('click', () => show(tab.dataset.page)));
  window.addEventListener('hashchange', () => show(location.hash.slice(1)));
  document.addEventListener('config', event => applyConfig(event.detail));
  initAssistant();
  initTranslator();
  initPages(refreshHealth);
  initHome(show);
  initTeach();
  initDevices();
  initHub(refreshHealth);
  initBuild();
  initToday();
  initLoop();
  initLibrary();
  show(location.hash.slice(1) || 'assistant');
  const [config, catalog] = await Promise.all([api('/api/config'), api('/api/languages')]);
  applyConfig(config.ok === false ? state.config : config);
  state.languages = catalog.languages || [];
  if (state.languages.length) initTranslatorLanguages(catalog, state.config);
  if (config.ok !== false) fillSettings(state.config);
  refreshHealth();
}

boot();
