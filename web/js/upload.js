import { api, ApiError } from './api.js';
import { h, fill, toast, bytes, brackets } from './ui.js';

const OK = new Set('jpg jpeg png webp bmp tif tiff heic heif gif mp4 mov m4v mkv webm avi mts m2ts 3gp wmv flv mpg mpeg ts'.split(' '));
const U = { items: [], running: 0, concurrency: 3, paused: false, skipped: 0, t0: 0, sentAtT0: 0, speed: 0, lastT: 0, lastSent: 0, wake: null };
let view = null, renderPending = false;

const ext = n => n.slice(n.lastIndexOf('.') + 1).toLowerCase();
const keyOf = it => `fm_up:${it.file.name}|${it.file.size}|${it.file.lastModified}|${it.rel}`;
const store = {
  get: k => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch {} },
  del: k => { try { localStorage.removeItem(k); } catch {} },
};

export function addFiles(list) {
  let n = 0;
  for (const { file, rel } of list) {
    if (!OK.has(ext(file.name))) { U.skipped++; continue; }
    U.items.push({ file, rel: rel || '', state: 'wait', sent: 0, size: file.size, tries: 0, err: '' });
    n++;
  }
  if (n) { U.paused = false; pump(); }
  paint();
  return n;
}

function pump() {
  while (!U.paused && U.running < U.concurrency) {
    const it = U.items.find(i => i.state === 'wait');
    if (!it) break;
    it.state = 'up'; U.running++;
    if (!U.t0) { U.t0 = performance.now(); }
    wakeLock(true);
    run(it).finally(() => { U.running--; if (!U.items.some(i => i.state === 'up' || i.state === 'wait')) wakeLock(false); pump(); paint(); });
  }
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function run(it) {
  try {
    const k = keyOf(it);
    let id = store.get(k), chunk = 8 << 20, offset = 0;
    if (id) {
      try {
        const s = await api(`/api/uploads/${id}`);
        if (s.done) { it.sent = it.size; it.state = 'done'; store.del(k); return; }
        offset = s.offset; chunk = s.chunk_size || chunk;
      } catch (e) { id = null; store.del(k); }
    }
    if (!id) {
      const r = await api('/api/uploads', { method: 'POST', json: { filename: it.file.name, size: it.file.size, rel_path: it.rel } });
      id = r.id; chunk = r.chunk_size; offset = 0; store.set(k, id);
    }
    it.sent = offset;
    while (offset < it.size) {
      if (U.paused) { it.state = 'wait'; return; }
      const end = Math.min(it.size, offset + chunk);
      try {
        offset = await sendChunk(id, offset, it.file.slice(offset, end), n => { it.sent = offset + n; });
        it.sent = offset; it.tries = 0;
      } catch (e) {
        if (e.status === 409 && e.detail && e.detail.offset != null) { offset = e.detail.offset; it.sent = offset; continue; }
        if (e.status && e.status < 500 && e.status !== 0 && e.status !== 408 && e.status !== 429) throw e;   // permanent
        if (++it.tries > 12) throw e;
        it.err = 'Reconnecting…'; paint();
        if (!navigator.onLine) await new Promise(r => window.addEventListener('online', r, { once: true }));
        else await sleep(Math.min(30000, 1000 * 2 ** it.tries));
        it.err = '';
        try { const s = await api(`/api/uploads/${id}`); offset = s.offset; it.sent = offset; } catch {}
      }
      paint();
    }
    await completeWithRetry(id);
    store.del(k);
    it.state = 'done'; it.sent = it.size;
  } catch (e) {
    it.state = 'error'; it.err = e.message || 'Upload failed';
  }
}

async function completeWithRetry(id) {
  for (let i = 0; ; i++) {
    try { return await api(`/api/uploads/${id}/complete`, { method: 'POST' }); }
    catch (e) { if (i >= 5 || (e.status && e.status < 500)) throw e; await sleep(1500 * (i + 1)); }
  }
}

function sendChunk(id, offset, blob, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open('PATCH', `/api/uploads/${id}?offset=${offset}`);
    x.setRequestHeader('content-type', 'application/octet-stream');
    x.upload.onprogress = e => { onProgress(e.loaded); paint(); };
    x.onload = () => {
      let j = null; try { j = JSON.parse(x.responseText); } catch {}
      if (x.status === 200) resolve(j.offset);
      else reject(new ApiError(x.status, j && j.detail ? j.detail : 'Upload failed'));
    };
    x.onerror = () => reject(new ApiError(0, 'Connection lost'));
    x.ontimeout = () => reject(new ApiError(0, 'Timed out'));
    x.timeout = 10 * 60 * 1000;
    x.send(blob);
  });
}

async function wakeLock(on) {
  try {
    if (on && !U.wake && navigator.wakeLock) { U.wake = await navigator.wakeLock.request('screen'); U.wake.addEventListener('release', () => { U.wake = null; }); }
    else if (!on && U.wake) { await U.wake.release(); U.wake = null; }
  } catch {}
}
window.addEventListener('beforeunload', e => { if (U.running) { e.preventDefault(); e.returnValue = ''; } });
window.addEventListener('online', () => pump());
export const uploadsActive = () => U.running + U.items.filter(i => i.state === 'wait').length;

// ---- reading dropped folders -------------------------------------------------------------
async function walk(entry, path, out) {
  if (entry.isFile) {
    const file = await new Promise((res, rej) => entry.file(res, rej)).catch(() => null);
    if (file) out.push({ file, rel: path });
  } else if (entry.isDirectory) {
    const rd = entry.createReader();
    for (;;) {
      const batch = await new Promise((res, rej) => rd.readEntries(res, rej)).catch(() => []);
      if (!batch.length) break;
      for (const e of batch) await walk(e, path ? `${path}/${entry.name}` : entry.name, out);
    }
  }
}
async function fromDrop(dt) {
  const out = [];
  const entries = [...dt.items].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (!entries.length) return [...dt.files].map(file => ({ file, rel: '' }));
  for (const e of entries) await walk(e, '', out);
  return out;
}

// ---- screen --------------------------------------------------------------------------------
function paint() {
  if (!view || renderPending) return;
  renderPending = true;
  setTimeout(() => { renderPending = false; draw(); }, 200);
}

function draw() {
  if (!view?.isConnected) return;
  const all = U.items;
  const done = all.filter(i => i.state === 'done').length, err = all.filter(i => i.state === 'error').length;
  const up = all.filter(i => i.state === 'up'), wait = all.filter(i => i.state === 'wait').length;
  const total = all.reduce((a, i) => a + i.size, 0), sent = all.reduce((a, i) => a + (i.state === 'done' ? i.size : i.sent), 0);
  const now = performance.now();
  if (now - U.lastT > 900) { U.speed = U.lastT ? 0.6 * U.speed + 0.4 * ((sent - U.lastSent) / ((now - U.lastT) / 1000)) : 0; U.lastT = now; U.lastSent = sent; }
  const left = total - sent, eta = U.speed > 1000 ? left / U.speed : 0;
  const pct = total ? sent / total * 100 : 0;
  const busy = up.length || wait;
  fill(view.querySelector('.stats'),
    all.length ? h('div', {},
      h('div', { class: 'up-sum' },
        h('div', {}, h('b', {}, `${done}/${all.length}`), h('span', {}, 'files uploaded')),
        h('div', {}, h('b', {}, bytes(sent)), h('span', {}, 'of ' + bytes(total))),
        busy ? h('div', {}, h('b', {}, bytes(Math.max(0, U.speed)) + '/s'), h('span', {}, eta ? 'about ' + eta2(eta) + ' left' : 'starting…')) : null,
        err ? h('div', {}, h('b', { style: 'color:var(--bad)' }, err), h('span', {}, 'failed')) : null),
      h('div', { class: 'bar', role: 'progressbar', 'aria-valuenow': Math.round(pct), 'aria-valuemin': 0, 'aria-valuemax': 100 }, h('i', { style: `width:${pct}%` })),
      h('div', { class: 'chips', style: 'margin-top:14px' },
        busy ? h('button', { class: 'chip', onclick: () => { U.paused = !U.paused; if (!U.paused) pump(); draw(); } }, U.paused ? 'Resume' : 'Pause') : null,
        err ? h('button', { class: 'chip', onclick: () => { all.filter(i => i.state === 'error').forEach(i => { i.state = 'wait'; i.tries = 0; i.err = ''; }); pump(); draw(); } }, 'Retry failed') : null,
        done || err ? h('button', { class: 'chip', onclick: () => { U.items = U.items.filter(i => i.state === 'wait' || i.state === 'up'); draw(); } }, 'Clear finished') : null),
      U.skipped ? h('p', { class: 'muted', style: 'font-size:13px' }, `${U.skipped} file${U.skipped > 1 ? 's' : ''} skipped (not photos or videos).`) : null) : null);
  const show = [...up, ...all.filter(i => i.state === 'error').slice(0, 20), ...all.filter(i => i.state === 'wait').slice(0, 6)];
  view.querySelector('.uplist').replaceChildren(...show.map(i => h('div', { class: 'up ' + i.state },
    h('div', { class: 'n', title: (i.rel ? i.rel + '/' : '') + i.file.name }, (i.rel ? i.rel + '/' : '') + i.file.name),
    h('div', { class: 's' }, i.state === 'error' ? i.err : i.err || (i.state === 'wait' ? 'waiting' : `${Math.round(i.sent / i.size * 100)}% · ${bytes(i.size)}`)),
    i.state === 'up' ? h('div', { class: 'bar' }, h('i', { style: `width:${i.sent / i.size * 100}%` })) : null)));
  if (wait > 6) view.querySelector('.uplist').append(h('p', { class: 'muted', style: 'font-size:13px;text-align:center' }, `+ ${wait - 6} more waiting`));
}
const eta2 = s => s < 90 ? Math.ceil(s) + ' s' : s < 5400 ? Math.ceil(s / 60) + ' min' : (s / 3600).toFixed(1) + ' h';

export function mountUpload(el) {
  const files = h('input', { type: 'file', multiple: true, accept: 'image/*,video/*,.heic,.heif,.mkv,.mts,.m2ts', class: 'sr', id: 'upf' });
  const dir = h('input', { type: 'file', webkitdirectory: true, directory: true, multiple: true, class: 'sr', id: 'upd' });
  files.addEventListener('change', () => { addFiles([...files.files].map(file => ({ file, rel: '' }))); files.value = ''; });
  dir.addEventListener('change', () => {
    addFiles([...dir.files].map(file => ({ file, rel: file.webkitRelativePath ? file.webkitRelativePath.split('/').slice(0, -1).join('/') : '' })));
    dir.value = '';
  });
  const drop = brackets(h('div', { class: 'drop' },
    h('h3', {}, 'Add photos and videos'),
    h('p', {}, 'Any size. Big files upload in pieces and pick up where they left off if your connection drops.'),
    h('div', { class: 'row' },
      h('label', { class: 'btn primary', for: 'upf' }, 'Choose files'),
      h('label', { class: 'btn', for: 'upd' }, 'Choose a folder'))));
  ['dragover', 'dragenter'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', async e => { e.preventDefault(); addFiles(await fromDrop(e.dataTransfer)); });
  view = h('div', { class: 'wrap' },
    h('div', { class: 'page-h' }, h('h2', {}, 'Upload'), h('p', {}, 'Keep this page open while files upload. Faces are found automatically afterwards.')),
    files, dir, drop, h('div', { class: 'stats' }), h('div', { class: 'uplist' }),
    h('p', { class: 'muted', style: 'font-size:13px;margin-top:22px' }, 'Photos: JPG, PNG, HEIC, WebP, TIFF… Videos: MP4, MOV, MKV, AVI, WebM… Duplicates are detected and skipped.'));
  el.replaceChildren(view);
  draw();
}
