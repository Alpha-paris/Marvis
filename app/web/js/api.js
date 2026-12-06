/* Tiny client for the local companion API. */
export async function api(path, method = 'GET', data) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: data ? { 'Content-Type': 'application/json' } : {},
      body: data ? JSON.stringify(data) : undefined,
    });
  } catch {
    return { ok: false, error: 'The companion server is not running. Start it with start_ai_glasses_app.command.' };
  }
  try {
    const result = await response.json();
    if (!response.ok && result && !result.error) result.error = `Request failed (${response.status}).`;
    return result;
  } catch {
    return { ok: false, error: `The companion sent an unreadable reply (${response.status}).` };
  }
}

/* POST and read newline-delimited JSON events as they stream in. */
export async function stream(path, body, onEvent, { signal, contentType = 'application/json' } = {}) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': contentType },
    body: contentType === 'application/json' ? JSON.stringify(body) : body,
    signal,
  });
  const type = response.headers.get('Content-Type') || '';
  if (!type.includes('ndjson')) {
    let error = `Request failed (${response.status}).`;
    try { error = (await response.json()).error || error; } catch {}
    onEvent({ type: 'error', error });
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let newline;
    while ((newline = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, newline).trim();
      buffer = buffer.slice(newline + 1);
      if (line) { try { onEvent(JSON.parse(line)); } catch {} }
    }
  }
  if (buffer.trim()) { try { onEvent(JSON.parse(buffer)); } catch {} }
}

export function toast(message, ms = 4200) {
  const node = document.getElementById('toast');
  node.textContent = message;
  node.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { node.hidden = true; }, ms);
}

export const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
};

export const ms = value => value == null ? '—' : value < 1000 ? `${value} ms` : `${(value / 1000).toFixed(1)} s`;
