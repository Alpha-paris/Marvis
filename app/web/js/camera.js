/* The lens doubles as the glasses' camera viewport.
   On this Mac (Marvis window or a browser on the same Mac) the picture comes from the Marvis server, which reads the
   Mac camera itself and also detects objects live; a phone on the network uses its own camera through the browser. */
export class Camera {
  constructor(video, canvas) {
    this.video = video;
    this.canvas = canvas;
    this.mode = null;              // 'server' | 'web' | null
    this.stream = null;            // MediaStream (web camera, or the server picture for video recording)
    this.detections = [];
    this.onDetections = null;      // callback(list) when the detector reports
    this.onStatus = null;          // callback(text) while waiting for the camera
    this.onLost = null;            // callback(message) when the server camera stops
    this.size = null;
  }
  get on() { return this.mode !== null; }
  get source() { return this.mode === 'server' ? this.canvas : this.video; }

  async start() {
    const sameMac = ['127.0.0.1', 'localhost', '[::1]', '::1'].includes(location.hostname);
    let serverError = null;
    if (sameMac) {
      try { await this.startServer(); return; } catch (error) { serverError = error; }
    }
    try { await this.startWeb(); }
    catch (error) { throw serverError || error; }
  }

  async startWeb() {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('This browser cannot open a camera here.');
    const stream = await Promise.race([
      navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 960 } }, audio: false,
      }),
      new Promise((_, reject) => setTimeout(() => reject(new Error('The camera did not answer.')), 8000)),
    ]);
    this.stream = stream;
    this.video.srcObject = stream;
    await this.video.play().catch(() => {});
    this.mode = 'web';
    document.body.dataset.cam = 'web';
  }

  async startServer() {
    const r = await fetch('/api/camera/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
      .then(x => x.json());
    if (!r.ok) throw new Error(r.error || 'The Mac camera could not start.');
    this.mode = 'server';
    this.seq = -1;
    this.errors = 0;
    document.body.dataset.cam = 'server';
    const deadline = Date.now() + 65000;           // time to click "Allow" in the macOS camera prompt
    let asked = false;
    while (this.mode === 'server' && this.seq < 0) {
      const got = await this.pull();
      if (got === true) break;
      if (got && got.error) { this.stopServer(); throw new Error(got.error); }
      if (!asked && Date.now() > deadline - 62000) {
        asked = true;
        this.onStatus?.('If macOS asks, click Allow so Marvis can use the camera.');
      }
      if (Date.now() > deadline) { this.stopServer(); throw new Error('The Mac camera did not start.'); }
      await new Promise(res => setTimeout(res, 250));
    }
    if (this.mode !== 'server') throw new Error('Camera closed.');
    try { this.stream = this.canvas.captureStream ? this.canvas.captureStream(15) : null; } catch { this.stream = null; }
    this.loop();
  }

  /* One frame from the server. true = drawn, {error} = failed for good, null = not yet. */
  async pull() {
    const res = await fetch(`/api/camera/frame?after=${this.seq}`, { cache: 'no-store' }).catch(() => null);
    if (!res) return null;
    if (!res.ok) {
      const st = await res.json().catch(() => ({}));
      if (st.error) return { error: st.error };
      return null;
    }
    const seq = Number(res.headers.get('X-Seq') || 0);
    try { this.detections = JSON.parse(res.headers.get('X-Detections') || '[]'); } catch { this.detections = []; }
    const blob = await res.blob();
    if (seq === this.seq) { this.onDetections?.(this.detections); return true; }
    await this.draw(blob);
    this.seq = seq;
    this.onDetections?.(this.detections);
    return true;
  }

  async draw(blob) {
    let pic;
    if (window.createImageBitmap) {
      pic = await createImageBitmap(blob);
    } else {
      pic = new Image();
      const url = URL.createObjectURL(blob);
      pic.src = url;
      await pic.decode();
      URL.revokeObjectURL(url);
    }
    const w = pic.width, h = pic.height;
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
    this.size = [w, h];
    this.canvas.getContext('2d').drawImage(pic, 0, 0);
    pic.close?.();
  }

  async loop() {
    while (this.mode === 'server') {
      const got = await this.pull();
      if (got === true) { this.errors = 0; continue; }
      if (got && got.error) { const msg = got.error; this.stop(); this.onLost?.(msg); return; }
      if (++this.errors > 40) { this.stop(); this.onLost?.('The camera stopped.'); return; }
      await new Promise(res => setTimeout(res, 150));
    }
  }

  stopServer() {
    this.mode = null;
    fetch('/api/camera/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', keepalive: true }).catch(() => {});
  }

  stop() {
    if (this.mode === 'server') this.stopServer();
    this.mode = null;
    this.stream?.getTracks().forEach(t => t.stop());
    this.stream = null;
    this.video.srcObject = null;
    this.detections = [];
    this.onDetections?.([]);
    delete document.body.dataset.cam;
  }

  /* JPEG frame, longest side 512 px: about half the image tokens of 768 px, so the vision model answers sooner. */
  capture(maxSide = 512) {
    if (this.mode === 'server') {
      if (this.seq < 0 || !this.canvas.width) return null;
      return drawToJpeg(this.canvas, this.canvas.width, this.canvas.height, maxSide);
    }
    if (this.mode !== 'web' || !this.video.videoWidth) return null;
    return drawToJpeg(this.video, this.video.videoWidth, this.video.videoHeight, maxSide);
  }
}

function drawToJpeg(source, width, height, maxSide) {
  const scale = Math.min(1, maxSide / Math.max(width, height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height);
  const url = canvas.toDataURL('image/jpeg', 0.82);
  return { url, base64: url.split(',')[1] };
}

export function fileToJpeg(file, maxSide = 640) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const src = URL.createObjectURL(file);
    img.onload = () => { URL.revokeObjectURL(src); resolve(drawToJpeg(img, img.naturalWidth, img.naturalHeight, maxSide)); };
    img.onerror = () => { URL.revokeObjectURL(src); reject(new Error('That file is not an image the browser can open.')); };
    img.src = src;
  });
}

/* Boxes + names over the picture, matching object-fit: cover. */
export function drawBoxes(layer, detections, frameSize) {
  const cw = layer.clientWidth, ch = layer.clientHeight;
  const dpr = window.devicePixelRatio || 1;
  if (layer.width !== Math.round(cw * dpr) || layer.height !== Math.round(ch * dpr)) {
    layer.width = Math.round(cw * dpr); layer.height = Math.round(ch * dpr);
  }
  const ctx = layer.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cw, ch);
  if (!detections?.length || !frameSize) return;
  const [fw, fh] = frameSize;
  const s = Math.max(cw / fw, ch / fh);
  const ox = (cw - fw * s) / 2, oy = (ch - fh * s) / 2;
  ctx.font = '600 11px ui-monospace, Menlo, monospace';
  ctx.textBaseline = 'top';
  for (const d of detections) {
    const [x1, y1, x2, y2] = d.box;
    const x = ox + x1 * fw * s, y = oy + y1 * fh * s, w = (x2 - x1) * fw * s, h = (y2 - y1) * fh * s;
    const color = d.label === 'person' ? '#f2dab6' : '#a8e2ec';
    ctx.strokeStyle = color; ctx.lineWidth = 1.5; ctx.shadowColor = color; ctx.shadowBlur = 8;
    const k = Math.min(16, w / 3, h / 3);         // corner brackets: futuristic and light
    ctx.beginPath();
    ctx.moveTo(x, y + k); ctx.lineTo(x, y); ctx.lineTo(x + k, y);
    ctx.moveTo(x + w - k, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + k);
    ctx.moveTo(x + w, y + h - k); ctx.lineTo(x + w, y + h); ctx.lineTo(x + w - k, y + h);
    ctx.moveTo(x + k, y + h); ctx.lineTo(x, y + h); ctx.lineTo(x, y + h - k);
    ctx.stroke();
    ctx.shadowBlur = 0;
    const label = `${d.label} ${Math.round(d.score * 100)}%`;
    const tw = ctx.measureText(label).width + 10;
    const ly = Math.max(0, y - 18);
    ctx.fillStyle = 'rgba(8, 12, 26, .72)'; ctx.fillRect(x, ly, tw, 16);
    ctx.fillStyle = color; ctx.fillText(label, x + 5, ly + 2);
  }
}
