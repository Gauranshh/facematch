import { api } from './api.js';
import { h, fill, toast, clock, debounce, svg, ICON } from './ui.js';
import { openViewer } from './viewer.js';
import { download } from './search.js';

const L = { items: [], next: null, loading: false, kind: '', status: '', q: '', selecting: false, sel: new Set(), done: false };
let obs, gridEl, wrapEl, sentinel, barEl;

export function mountLibrary(el) {
  const input = h('input', { type: 'search', placeholder: 'Search by file name', 'aria-label': 'Search by file name', value: L.q,
    style: 'flex:1;min-width:160px;min-height:40px;border-radius:999px;border:1px solid var(--line);background:var(--panel);padding:0 16px',
    oninput: debounce(e => { L.q = e.target.value; reload(); }, 300) });
  const filters = h('div', { class: 'chips' });
  const drawFilters = () => filters.replaceChildren(
    ...[['', '', 'All'], ['photo', '', 'Photos'], ['video', '', 'Videos'], ['', 'pending', 'Processing'], ['', 'failed', 'Failed']].map(([k, s, label]) =>
      h('button', { class: 'chip', 'aria-pressed': L.kind === k && L.status === s, onclick: () => { L.kind = k; L.status = s; drawFilters(); reload(); } }, label)));
  drawFilters();
  gridEl = h('div', { class: 'grid' });
  sentinel = h('div', { style: 'height:1px' });
  barEl = h('div');
  wrapEl = h('div', { class: 'wrap' },
    h('div', { class: 'page-h' }, h('h2', {}, 'Library'), h('p', {}, 'Everything you uploaded. New files show up here while they are being indexed.')),
    h('div', { style: 'display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px;align-items:center' }, input,
      h('button', { class: 'chip', 'aria-pressed': L.selecting, onclick: e => { L.selecting = !L.selecting; L.sel.clear(); e.target.setAttribute('aria-pressed', L.selecting); paintSel(); } }, 'Select')),
    filters, h('div', { style: 'height:12px' }), gridEl, sentinel, barEl);
  el.replaceChildren(wrapEl);
  obs?.disconnect();
  obs = new IntersectionObserver(es => es[0].isIntersecting && more(), { rootMargin: '600px' });
  obs.observe(sentinel);
  reload();
}

async function reload() {
  L.items = []; L.next = null; L.done = false; L.sel.clear();
  gridEl.replaceChildren();
  await more();
}

export async function refreshLibrary() {   // called by the stats poller so statuses update live
  if (!gridEl?.isConnected || L.loading) return;
  const r = await api('/api/media?' + qs({ limit: Math.max(60, L.items.length) })).catch(() => null);
  if (!r) return;
  L.items = r.items; L.next = r.next; L.done = !r.next;
  draw();
}

const qs = extra => new URLSearchParams({ kind: L.kind, status: L.status === 'pending' ? '' : L.status, q: L.q, ...extra }).toString();

async function more() {
  if (L.loading || L.done) return;
  L.loading = true;
  try {
    const r = await api('/api/media?' + qs({ before: L.next || 0, limit: 60 }));
    L.items = L.items.concat(r.items); L.next = r.next; L.done = !r.next;
    draw();
  } catch (e) { toast(e.message); }
  L.loading = false;
}

function draw() {
  let items = L.items;
  if (L.status === 'pending') items = items.filter(m => m.status === 'queued' || m.status === 'processing');
  if (!items.length) {
    gridEl.replaceChildren();
    gridEl.className = '';
    gridEl.append(h('div', { class: 'empty' }, h('h3', {}, L.q || L.kind || L.status ? 'Nothing here' : 'Your library is empty'),
      h('p', {}, L.q || L.kind || L.status ? 'No files match these filters.' : 'Upload photos or videos and they will appear here.'),
      L.q || L.kind || L.status ? null : h('a', { class: 'btn primary', href: '#upload' }, 'Upload')));
    paintSel(); return;
  }
  gridEl.className = 'grid' + (L.selecting ? ' selecting' : '');
  gridEl.replaceChildren(...items.map((m, k) => tile(m, items, k)));
  paintSel();
}

function tile(m, items, k) {
  const ready = m.status === 'done';
  const t = h('button', {
    class: 'tile', 'aria-label': m.name, role: L.selecting ? 'checkbox' : 'button', 'aria-checked': L.sel.has(m.id), dataset: { id: m.id },
    onclick: () => {
      if (L.selecting) { L.sel.has(m.id) ? L.sel.delete(m.id) : L.sel.add(m.id); t.setAttribute('aria-checked', L.sel.has(m.id)); paintSel(); return; }
      if (m.status === 'failed') return toast(m.error || 'This file could not be read.');
      const playable = items.filter(x => x.status === 'done' || x.thumb);
      openViewer(playable, Math.max(0, playable.findIndex(x => x.id === m.id)));
    },
  }, m.thumb ? h('img', { src: `/api/media/${m.id}/thumb`, loading: 'lazy', alt: '' }) : h('div', { class: 'ph' }, m.name),
    m.kind === 'video' ? h('div', { class: 'play' }, svg(ICON.play)) : null,
    m.kind === 'video' && m.duration ? h('span', { class: 'badge' }, clock(m.duration * 1000)) : null,
    !ready ? h('span', { class: 'st' + (m.status === 'failed' ? ' fail' : '') },
      m.status === 'failed' ? 'Failed · tap for reason' : m.status === 'queued' ? 'Waiting…' : m.progress != null ? `Indexing ${Math.round(m.progress * 100)}%` : 'Indexing…') : null,
    h('span', { class: 'sel' }));
  return t;
}

function paintSel() {
  gridEl.classList.toggle('selecting', L.selecting);
  gridEl.querySelectorAll('.tile').forEach(t => { t.setAttribute('aria-checked', L.sel.has(+t.dataset.id)); t.setAttribute('role', L.selecting ? 'checkbox' : 'button'); });
  const ids = [...L.sel];
  const failed = L.items.filter(m => L.sel.has(m.id) && m.status === 'failed').map(m => m.id);
  fill(barEl, L.selecting ? h('div', { class: 'selbar' },
    h('button', { class: 'btn small', onclick: () => { L.items.forEach(m => L.sel.add(m.id)); paintSel(); } }, 'Select loaded'),
    h('button', { class: 'btn small', disabled: !ids.length, onclick: () => download(ids) }, 'Download'),
    failed.length ? h('button', { class: 'btn small', onclick: async () => { await api('/api/media/retry', { method: 'POST', json: { ids: failed } }); toast('Retrying'); reload(); } }, 'Retry') : null,
    h('button', { class: 'btn small danger', disabled: !ids.length, onclick: async () => {
      if (!confirm(`Delete ${ids.length} item${ids.length > 1 ? 's' : ''} permanently?`)) return;
      await api('/api/media/delete', { method: 'POST', json: { ids } }); toast('Deleted'); L.sel.clear(); reload();
    } }, ids.length ? `Delete ${ids.length}` : 'Delete')) : null);
}
