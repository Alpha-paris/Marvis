/* Today: reminders, shopping list, to-do list and notes — the same things you can say to Marvis. */
import { api, el, toast } from './api.js';

const $ = id => document.getElementById(id);

function when(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  const mins = Math.round((d - now) / 60000);
  if (mins < 60 && mins >= 0) return `in ${Math.max(1, mins)} min · ${time}`;
  if (d.toDateString() === now.toDateString()) return `today ${time}`;
  const tomorrow = new Date(now); tomorrow.setDate(now.getDate() + 1);
  if (d.toDateString() === tomorrow.toDateString()) return `tomorrow ${time}`;
  return d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' }) + ` ${time}`;
}

function render(d) {
  const rem = d.reminders || [];
  $('tdReminders').replaceChildren(...(rem.length ? rem.map(r => {
    const li = el('li', 'td-row');
    const x = el('button', 'td-x', '×'); x.type = 'button'; x.title = 'Delete';
    x.addEventListener('click', async () => render(await api('/api/daily', 'POST', { op: 'delete_reminder', id: r.id }).then(() => api('/api/daily'))));
    const body = el('div', 'td-body');
    body.append(el('b', '', r.kind === 'alarm' ? 'Alarm' : r.text), el('span', 'td-when', when(r.due)));
    li.append(el('span', 'td-ico', r.kind === 'alarm' ? '⏰' : '•'), body, x);
    return li;
  }) : [el('li', 'empty-row', 'No reminders. Say “remind me in 20 minutes to…”')]));
  for (const name of ['shopping', 'todo']) {
    const items = d.lists?.[name] || [];
    $(name === 'shopping' ? 'tdShopping' : 'tdTodo').replaceChildren(...(items.length ? items.map(item => {
      const li = el('li', 'td-row');
      const tick = el('button', 'td-tick'); tick.type = 'button'; tick.title = 'Done';
      tick.addEventListener('click', async () => { li.classList.add('done'); render(await api('/api/daily', 'POST', { op: 'remove_item', list: name, item })); });
      li.append(tick, el('span', '', item));
      return li;
    }) : [el('li', 'empty-row', name === 'shopping' ? 'Empty. “Add milk and eggs to my shopping list.”' : 'Nothing to do.')]));
  }
  const notes = d.notes || [];
  $('tdNotes').replaceChildren(...(notes.length ? notes.slice(0, 12).map(n => {
    const li = el('li', 'td-note'); li.append(el('span', 'td-when', n.at.slice(5)), el('span', '', n.text)); return li;
  }) : [el('li', 'empty-row', '“Take a note: …”')]));
}

export async function loadToday() {
  const d = await api('/api/daily');
  if (d && d.ok !== false) render(d);
}

export function initToday() {
  $('todayForm').addEventListener('submit', async event => {
    event.preventDefault();
    const text = $('todayText').value.trim();
    if (!text) return;
    const r = await api('/api/daily', 'POST', { op: 'add', text });
    if (r.ok) { $('todayText').value = ''; toast(r.say, 2600); render(r); }
    else toast(r.error || 'Try: remind me in 20 minutes to call mom.');
  });
  for (const [form, input, list] of [['shopForm', 'shopText', 'shopping'], ['todoForm', 'todoText', 'todo']]) {
    $(form).addEventListener('submit', async event => {
      event.preventDefault();
      const item = $(input).value.trim();
      if (!item) return;
      $(input).value = '';
      render(await api('/api/daily', 'POST', { op: 'add_item', list, item }));
    });
  }
}
