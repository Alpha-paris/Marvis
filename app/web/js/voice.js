/* Sentence-by-sentence speech: the first sentence plays while Qwen is still writing the rest. */
// Same gender in every engine and language (matches the server's list).
const VOICES = {
  female: { en: ['Samantha', 'Ava', 'Allison', 'Susan', 'Zoe', 'Karen', 'Moira', 'Tessa', 'Serena', 'Fiona', 'Victoria', 'Google US English', 'Microsoft Aria', 'Microsoft Jenny'],
    fr: ['Amélie', 'Audrey', 'Aurélie', 'Marie', 'Virginie', 'Google français', 'Microsoft Denise'], ar: ['Laila', 'Mariam', 'Amira', 'Hala'],
    es: ['Mónica', 'Paulina', 'Marisol'], zh: ['Tingting', 'Meijia', 'Sinji'] },
  male: { en: ['Daniel', 'Alex', 'Tom', 'Aaron', 'Arthur', 'Oliver', 'Fred', 'Rishi', 'Google UK English Male', 'Microsoft Guy'],
    fr: ['Thomas', 'Nicolas', 'Jacques', 'Microsoft Henri'], ar: ['Majed', 'Maged', 'Tarik'], es: ['Jorge', 'Juan', 'Diego'], zh: ['Han', 'Li-mu'] },
};

export function guessLanguage(text = '') {
  if (/[؀-ۿ]/.test(text)) return 'ar';
  if (/[一-鿿]/.test(text)) return 'zh';
  if (/[぀-ヿ]/.test(text)) return 'ja';
  if (/[Ѐ-ӿ]/.test(text)) return 'ru';
  if (/[ñ¿¡]/i.test(text)) return 'es';
  const lower = ` ${text.toLowerCase()} `;
  const fr = (lower.match(/ (je|tu|vous|nous|est|les|des|une|pas|c'est|oui|merci|bonjour|avec|pour|dans|qui|que) /g) || []).length
    + (/[éèêàçùôî]/.test(lower) ? 2 : 0);
  const en = (lower.match(/ (the|you|is|are|and|what|how|it|to|of|i|with|for|this) /g) || []).length;
  return fr > en ? 'fr' : 'en';
}

export class Speaker {
  constructor() {
    this.engine = 'kokoro';        // always Marvis's own natural male voice (rendered on the Mac)
    this.gender = 'male';
    this.rate = 1;
    this.pauseMs = 300;
    this.enabled = true;
    this.queue = [];
    this.playing = false;
    this.generation = 0;
    this.listeners = {};
    this.voices = [];
    if ('speechSynthesis' in window) {
      const load = () => { this.voices = speechSynthesis.getVoices(); };
      load();
      speechSynthesis.addEventListener?.('voiceschanged', load);
    }
  }
  on(name, fn) { this.listeners[name] = fn; return this; }
  emit(name, ...args) { this.listeners[name]?.(...args); }
  get busy() { return this.playing || this.queue.length > 0; }

  /* Call from a click: browsers (Safari above all) only allow sound that starts from a user gesture.
     One AudioContext unlocked here then plays every later reply. */
  unlock() {
    try {
      if (!this.actx) {
        this.actx = new (window.AudioContext || window.webkitAudioContext)();
        // Every reply passes through this analyser, so the lens waves follow the real voice.
        this.analyser = this.actx.createAnalyser();
        this.analyser.fftSize = 1024;
        this.analyser.smoothingTimeConstant = 0.55;
        this.analyser.connect(this.actx.destination);
        this.emit('analyser', this.analyser);
      }
      if (this.actx.state !== 'running') this.actx.resume();
      const silent = this.actx.createBuffer(1, 1, 22050);
      const src = this.actx.createBufferSource(); src.buffer = silent; src.connect(this.actx.destination); src.start();
    } catch {}
    if (this.unlocked || !('speechSynthesis' in window)) return;
    this.unlocked = true;
    try { const u = new SpeechSynthesisUtterance(' '); u.volume = 0; speechSynthesis.speak(u); } catch {}
  }

  pickVoice(lang) {
    const want = this.gender === 'male' ? 'male' : 'female', other = want === 'male' ? 'female' : 'male';
    const all = this.voices.filter(v => v.lang?.toLowerCase().startsWith(lang));
    const local = all.filter(v => v.localService !== false);
    for (const pool of [local, all]) {
      for (const name of VOICES[want][lang] || []) {
        const hit = pool.find(v => v.name.startsWith(name) && /premium|enhanced/i.test(v.name)) || pool.find(v => v.name.startsWith(name));
        if (hit) return hit;
      }
    }
    const avoid = VOICES[other][lang] || [];
    return local.find(v => !avoid.some(n => v.name.startsWith(n))) || local[0] || null;
  }

  say(text, lang, show) {
    if (!this.enabled || !text.trim()) return;
    const item = { text: text.trim(), lang: lang || guessLanguage(text), gen: this.generation, show };
    if (this.engine !== 'browser') item.audio = this.fetchAudio(item);   // render ahead while earlier sentences play
    this.queue.push(item);
    if (!this.playing) this.next();
  }

  /* A small human reaction ("Mm-hm.") played at once from the warm cache. Returns false if it is not ready yet.
     The real answer waits for it to finish, so the two never overlap. */
  quick(text, lang = 'en') {
    const ready = this.cache?.get(`${lang}|${text}`);
    if (!ready || this.engine === 'browser') return false;
    this.quickDone = (async () => {
      const blob = await Promise.race([ready, new Promise(r => setTimeout(() => r(null), 150))]);
      if (!blob) return;
      const url = URL.createObjectURL(blob);
      await new Promise(resolve => {
        const a = new Audio(url);
        a.volume = 0.9;
        a.onended = a.onerror = () => { URL.revokeObjectURL(url); resolve(); };
        a.play().catch(resolve);
        setTimeout(resolve, 2500);
      });
    })();
    return true;
  }

  /* Short phrases ("Hmm.", "Let me think.") are rendered once and replayed instantly, so a filler
     never makes the real answer wait behind it. */
  warm(phrases, lang = 'en') {
    if (this.engine === 'browser') return;
    this.cache ||= new Map();
    for (const text of phrases) {
      const key = `${lang}|${text}`;
      if (this.cache.has(key)) continue;
      this.cache.set(key, this.render(text, lang).catch(() => { this.cache.delete(key); return null; }));
    }
  }

  async fetchAudio(item) {
    const key = `${item.lang}|${item.text}`;
    if (this.cache?.has(key)) {
      const blob = await this.cache.get(key);
      if (blob) return URL.createObjectURL(blob);
    }
    return URL.createObjectURL(await this.render(item.text, item.lang));
  }

  async render(text, lang) {
    // If the natural voice takes too long (busy Mac), the browser voice speaks instead of a long silence.
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 45000);   // the cloned voice can take longer the first time
    const response = await fetch('/api/tts', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: ctrl.signal,
      body: JSON.stringify({ text, lang }),
    }).finally(() => clearTimeout(timer));
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || 'Mac speech failed.');
    return await response.blob();
  }

  /* Pause / resume the voice exactly where it is (mid-sentence), without losing the rest of the answer. */
  pause() {
    if (this.paused || !this.busy) return false;
    this.paused = true;
    if (this.actx && this.actx.state === 'running') this.actx.suspend().catch(() => {});
    if (this.audio) this.audio.pause();
    this.emit('paused', true);
    return true;
  }

  resume() {
    if (!this.paused) return false;
    this.paused = false;
    if (this.actx) this.actx.resume().catch(() => {});
    if (this.audio) this.audio.play().catch(() => {});
    (this._waiters || []).splice(0).forEach(fn => fn());
    this.emit('paused', false);
    return true;
  }

  untilResumed() {
    if (!this.paused) return Promise.resolve();
    return new Promise(resolve => { (this._waiters ||= []).push(resolve); });
  }

  async next() {
    await this.untilResumed();
    if (this.quickDone) { await this.quickDone; this.quickDone = null; }   // let a small 'Mm-hm.' finish first
    const item = this.queue.shift();
    if (!item) { if (this.playing) { this.playing = false; this.emit('idle'); } return; }
    if (item.gen !== this.generation) return this.next();
    if (!this.playing) { this.playing = true; this.emit('start'); }
    this.emit('sentence', item.show || item.text);   // math shows "x = 2" while it says "x equals 2"
    this.current = item;                              // the avatar's mouth reads the spoken text
    try {
      if (this.engine !== 'browser') {
        let url = null;
        try { url = await item.audio; } catch { url = null; }
        // One natural voice only: if a sentence fails, try it once more (never a robotic browser voice).
        if (!url) { try { url = URL.createObjectURL(await this.render(item.text, item.lang)); } catch { url = null; } }
        if (url) await this.playUrl(url, item.gen);
      } else await this.speakBrowser(item);
    } catch (error) {
      this.emit('error', error.message || String(error));
    }
    // A natural pause between sentences (set on the Teach page).
    // Natural pacing, like a person: a breath after a comma, a full pause after a sentence, a bit more after a question.
    // The pause overlaps with preparing the next sentence, so it never adds up into a long silence.
    if (item.gen === this.generation && this.queue.length) {
      const end = item.text.trim().slice(-1);
      const factor = /[,;:،]/.test(end) ? 0.45 : /[?!؟]/.test(end) ? 1.3 : 1;
      const pause = new Promise(r => setTimeout(r, (this.pauseMs || 0) * factor));
      const upcoming = this.queue[0]?.audio;
      await Promise.all([pause, upcoming ? upcoming.catch(() => null) : null]);
    }
    if (item.gen === this.generation) this.next();
  }

  /* The browser's built-in voices are never used: some are female (Samantha), and Marvis has one male voice.
     If an old setting still asks for them, the sentence is rendered by Marvis's own voice instead. */
  async speakBrowser(item) {
    try { const url = URL.createObjectURL(await this.render(item.text, item.lang)); await this.playUrl(url, item.gen); } catch {}
  }

  speakBrowserLegacy(item) {
    return new Promise(resolve => {
      if (!('speechSynthesis' in window)) return resolve();
      const u = new SpeechSynthesisUtterance(item.text);
      u.lang = item.lang;
      const voice = this.pickVoice(item.lang);
      if (voice) u.voice = voice;
      u.rate = this.rate || 1;
      u.onboundary = e => { if (!e.name || e.name === 'word') this.emit('word', 1); };
      u.onstart = () => this.emit('word', 0.8);
      u.onend = u.onerror = () => resolve();
      speechSynthesis.speak(u);
    });
  }

  /* The chosen speaker (AirPods, glasses, a Bluetooth speaker), when the browser can route to it. */
  async sink() {
    if (!this.outName) return '';
    if (this._sinkFor === this.outName) return this._sink;
    this._sinkFor = this.outName;
    this._sink = '';
    try {
      const want = this.outName.toLowerCase();
      const dev = (await navigator.mediaDevices.enumerateDevices())
        .find(d => d.kind === 'audiooutput' && d.label && (d.label.toLowerCase().includes(want) || want.includes(d.label.toLowerCase())));
      this._sink = dev?.deviceId || '';
      if (this._sink && this.actx?.setSinkId) await this.actx.setSinkId(this._sink).catch(() => {});
    } catch {}
    return this._sink;
  }

  async playUrl(url, gen) {
    if (gen !== this.generation) { URL.revokeObjectURL(url); return; }
    const sinkId = await this.sink();
    // Web Audio keeps working after the first unlock, even when the reply arrives seconds later.
    // A suspended audio engine used to mean silence (the reply "played" but nothing came out).
    // Now it gets 600 ms to wake up; otherwise the plain <audio> player is used, which always reaches the speakers.
    if (this.actx && this.actx.state !== 'running') {
      await Promise.race([this.actx.resume().catch(() => {}), new Promise(r => setTimeout(r, 600))]);
    }
    if (this.actx && this.actx.state === 'running') {
      try {
        const data = await (await fetch(url)).arrayBuffer();
        const buffer = await this.actx.decodeAudioData(data);
        URL.revokeObjectURL(url);
        if (gen !== this.generation) return;
        await new Promise(resolve => {
          const src = this.actx.createBufferSource();
          src.buffer = buffer;
          src.connect(this.analyser || this.actx.destination);
          this.source = src;
          let finished = false;
          const startAt = this.actx.currentTime;
          const end = () => { if (finished) return; finished = true; clearInterval(guard); this.source = null; resolve(); };
          // Never hang on a lost "ended" event; the audio clock stands still while paused, so a pause never cuts a sentence.
          const guard = setInterval(() => { if (this.actx.currentTime - startAt > buffer.duration + 1.5) end(); }, 400);
          src.onended = end;
          src.start();
          // the avatar's mouth: the exact text, the audio and when it started (for lip sync)
          this.emit('utterance', { text: this.current?.text || '', buffer, ctx: this.actx, startAt });
        });
        return;
      } catch { /* fall through to the <audio> element */ }
    }
    await new Promise(resolve => {
      this.audio = new Audio(url);
      this.audio.volume = 1;
      if (sinkId && this.audio.setSinkId) this.audio.setSinkId(sinkId).catch(() => {});
      this.emit('audio', this.audio);
      this.emit('utterance', { text: this.current?.text || '', audio: this.audio });
      let finished = false;
      const done = () => { if (finished) return; finished = true; clearInterval(guard); URL.revokeObjectURL(url); resolve(); };
      let waited = 0;
      const guard = setInterval(() => { if (!this.paused) waited += 500; if (waited > 30000) done(); }, 500);
      this.audio.onended = this.audio.onerror = done;
      this.audio.play().catch(done);
    });
  }

  stop() {
    this.generation++;
    this.queue = [];
    if (this.paused) { this.paused = false; if (this.actx) this.actx.resume().catch(() => {}); (this._waiters || []).splice(0).forEach(fn => fn()); this.emit('paused', false); }
    if ('speechSynthesis' in window) speechSynthesis.cancel();
    if (this.audio) { this.audio.pause(); this.audio = null; }
    if (this.source) { try { this.source.stop(); } catch {} this.source = null; }
    if (this.playing) { this.playing = false; this.emit('idle'); }
  }
}
