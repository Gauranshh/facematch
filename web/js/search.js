import { api } from './api.js';
import { h, fill, toast, clock, debounce, brackets } from './ui.js';
import { openViewer } from './viewer.js';

const S = { qid: null, faces: [], picked: new Set([0]), mode: 'any', rejected: 0, level: 1, kind: 'all', sort: 'match', results: [], total: 0, busy: false, preview: null, selecting: false, sel: new Set() };
let base = 0.363;

export function setBaseThreshold(t) { base = t; }
const LEVELS = [['Loose', -0.07], ['Balanced', 0], ['Strict', 0.08], ['Strictest', 0.17]];
const thr = () => +(base + LEVELS[S.level][1]).toFixed(3);

export function mountSearch(el) {
  const file = h('input', { type: 'file', accept: 'image/*', class: 'sr', id: 'qfile' });
  const cam = h('input', { type: 'file', accept: 'image/*', capture: 'user', class: 'sr', id: 'qcam' });
  const more = h('input', { type: 'file', accept: 'image/*', multiple: true, class: 'sr', id: 'qmore' });
  for (const inp of [file, cam]) inp.addEventListener('change', () => inp.files[0] && detect(inp.files[0], false));
  more.addEventListener('change', async () => { for (const f of [...more.files]) await detect(f, true); more.value = ''; });
  const out = h('div');
  const drop = h('div', { class: 'drop' },
    h('h3', {}, 'Who are you looking for?'),
    h('p', {}, 'Add a clear photo of the person. FaceMatch finds them in every photo and video you uploaded.'),
    h('div', { class: 'row' },
      h('label', { class: 'btn primary', for: 'qfile' }, 'Choose a photo'),
      h('label', { class: 'btn', for: 'qcam' }, 'Take a selfie')));
  brackets(drop);
  ['dragover', 'dragenter'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', e => e.dataTransfer.files[0] && detect(e.dataTransfer.files[0]));

  el.replaceChildren(h('div', { class: 'wrap' },
    h('div', { class: 'page-h' }, h('h2', {}, 'Find a person'), h('p', {}, 'Photos and videos, including the moment they appear in a video.')),
    file, cam, more, drop, out));

  async function detect(f, append) {
    const note = drop.querySelector('p');
    note.textContent = 'Looking for faces…';
    const fd = new FormData(); fd.append('photo', f);
    if (append && S.qid) fd.append('query_id', S.qid);
    try {
      const r = await api('/api/search/detect', { method: 'POST', form: fd });
      if (append && S.qid === r.query_id) {
        S.faces = S.faces.concat(r.faces);
        S.picked.add(r.faces[0].i);                 // the clearest face of the new photo joins the search
        S.mode = 'same';                            // several pictures of one person
      } else {
        S.qid = r.query_id; S.faces = r.faces; S.picked = new Set([0]); S.mode = 'any'; S.rejected = 0;
      }
      S.results = []; S.total = 0;
      note.textContent = 'Add a clear photo of the person. FaceMatch finds them in every photo and video you uploaded.';
      drawQuery(); run(true);
    } catch (e) {
      note.textContent = e.message;
    }
    file.value = ''; cam.value = '';
  }

  function drawQuery() {
    const srcs = new Set(S.faces.map(f => f.src));
    const chips = S.faces.map(f => h('button', {
      class: 'q-face', 'aria-pressed': S.picked.has(f.i), 'aria-label': `Face ${f.i + 1}`,
      onclick: () => {
        if (S.picked.has(f.i)) { if (S.picked.size > 1) S.picked.delete(f.i); } else S.picked.add(f.i);
        drawQuery(); runSoon();
      },
    }, h('span', { class: 'im', style: `background-image:url(${f.crop})` }),
      srcs.size > 1 ? `Photo ${f.src + 1}` : S.faces.length > 1 ? `Face ${f.i + 1}` : 'Selected',
      (f.issues && f.issues.length) ? h('small', { style: 'display:block;color:var(--warn)', title: 'Weak photos are matched more strictly. A sharp, front-facing photo works best.' }, f.issues.join(', ') + ' face')
        : f.small ? h('small', { style: 'display:block;color:var(--warn)' }, 'small face') : null));
    const multi = S.picked.size > 1;
    const modes = [['same', 'Same person'], ['any', 'Any of them'], ['all', 'All together']];
    out.replaceChildren(h('div', { class: 'query', style: 'margin-top:18px' },
      h('div', { class: 'q-faces' }, chips,
        h('label', { class: 'q-face', for: 'qmore', style: 'cursor:pointer' },
          h('span', { class: 'im', style: 'display:grid;place-items:center;font-size:30px;color:var(--accent);border:2px dashed var(--line)' }, '+'), 'Add another photo')),
      srcs.size < 2 ? h('p', { class: 'muted', style: 'margin:0;font-size:13px' }, 'Tip: add 2–3 different sharp, front-facing photos of the same person and choose “Same person”. This is the best way to keep look-alike relatives out.') : null,
      multi ? h('div', { class: 'q-bar' },
        h('div', { class: 'chips', role: 'group', 'aria-label': 'Match mode' },
          modes.map(([m, label]) => h('button', { class: 'chip', 'aria-pressed': S.mode === m, onclick: () => { S.mode = m; drawQuery(); runSoon(); } }, label)))) : null,
      h('div', { class: 'q-bar' },
        h('label', { class: 'range' }, 'Match', h('input', {
          type: 'range', min: 0, max: LEVELS.length - 1, value: S.level, 'aria-label': 'Match strictness',
          oninput: e => { S.level = +e.target.value; lbl.textContent = LEVELS[S.level][0]; runSoon(); } }),
          (() => { lbl = h('b', {}, LEVELS[S.level][0]); return lbl; })()),
        S.rejected ? h('button', { class: 'chip', onclick: async () => { await api('/api/search/reject', { method: 'POST', json: { query_id: S.qid, clear: true } }); S.rejected = 0; toast('Hidden people restored'); drawQuery(); run(true); } }, `Show ${S.rejected} hidden again`) : null),
      h('div', { class: 'chips' },
        ['all', 'photo', 'video'].map(k => h('button', { class: 'chip', 'aria-pressed': S.kind === k, onclick: () => { S.kind = k; drawQuery(); run(true); } },
          { all: 'Everything', photo: 'Photos', video: 'Videos' }[k]))),
      res));
    drawResults();
  }
  let lbl; const res = h('div'); const runSoon = debounce(() => run(true), 350);

  async function run(fresh) {
    if (!S.qid || S.busy) return;
    S.busy = true;
    if (fresh) { res.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'spin' }))); S.results = []; S.sel.clear(); }
    try {
      const r = await api('/api/search', { method: 'POST', json: { query_id: S.qid, faces: [...S.picked], mode: S.mode, threshold: thr(), kind: S.kind, sort: S.sort, offset: S.results.length, limit: 120 } });
      S.results = S.results.concat(r.results); S.total = r.total; S.rejected = r.rejected || 0;
    } catch (e) { toast(e.message); if (e.status === 404) { S.qid = null; } }
    S.busy = false; drawResults();
  }

  function drawResults() {
    const R = S.results;
    if (!S.qid) return;
    if (!R.length) {
      res.replaceChildren(h('div', { class: 'empty' }, h('h3', {}, 'No matches yet'),
        h('p', {}, 'Nothing in your library looks like this person. Try “Loose”, a clearer photo, or upload more of your library first.')));
      return;
    }
    const photos = R.filter(x => x.kind === 'photo'), videos = R.filter(x => x.kind === 'video');
    const tiles = photos.map((p, k) => {
      const t = h('button', {
        class: 'tile', role: S.selecting ? 'checkbox' : 'button', 'aria-checked': S.sel.has(p.id), 'aria-label': p.name,
        onclick: () => S.selecting ? toggle(p.id, t) : openViewer(photos, k),
      }, p.thumb ? h('img', { src: `/api/media/${p.id}/thumb`, loading: 'lazy', alt: '' }) : h('div', { class: 'ph' }, p.name),
        h('span', { class: 'sim' }, Math.round(p.sim * 100) + '%'), h('span', { class: 'sel' }));
      return t;
    });
    const cards = videos.map((v, k) => videoCard(v, k, videos));
    fill(res,
      h('div', { class: 'summary' }, h('h3', {}, `${S.total} ${S.total === 1 ? 'match' : 'matches'}`),
        h('span', { class: 'muted' }, [photos.length ? `${photos.length} photo${photos.length > 1 ? 's' : ''}` : '', videos.length ? `${videos.length} video${videos.length > 1 ? 's' : ''}` : ''].filter(Boolean).join(' · '))),
      h('div', { class: 'chips', style: 'margin-bottom:12px' },
        h('button', { class: 'chip', 'aria-pressed': S.sort === 'match', onclick: () => { S.sort = 'match'; run(true); drawQuery(); } }, 'Best match'),
        h('button', { class: 'chip', 'aria-pressed': S.sort === 'date', onclick: () => { S.sort = 'date'; run(true); drawQuery(); } }, 'Newest'),
        photos.length ? h('button', { class: 'chip', 'aria-pressed': S.selecting, onclick: () => { S.selecting = !S.selecting; S.sel.clear(); drawResults(); } }, S.selecting ? 'Done selecting' : 'Select photos') : null),
      videos.length ? h('div', { class: 'vlist' }, cards) : null,
      photos.length ? h('div', { class: 'grid' + (S.selecting ? ' selecting' : ''), style: videos.length ? 'margin-top:16px' : '' }, tiles) : null,
      S.selecting ? h('div', { class: 'selbar' },
        h('button', { class: 'btn small', onclick: () => { photos.forEach(p => S.sel.add(p.id)); drawResults(); } }, 'Select all ' + photos.length),
        h('button', { class: 'btn small', disabled: !S.sel.size, onclick: () => notThem(photos.filter(p => S.sel.has(p.id)).map(p => p.face_id)) }, 'Not this person'),
        h('button', { class: 'btn primary small', disabled: !S.sel.size, onclick: () => download([...S.sel]) }, S.sel.size ? `Download ${S.sel.size}` : 'Download')) : null,
      R.length < S.total ? h('div', { style: 'text-align:center;margin-top:18px' }, h('button', { class: 'btn', onclick: () => run(false) }, 'Show more')) : null);
  }

  async function notThem(ids) {
    ids = ids.filter(Boolean);
    if (!ids.length) return;
    try {
      await api('/api/search/reject', { method: 'POST', json: { query_id: S.qid, face_ids: ids } });
      toast('Hidden, along with anyone who looks more like them than like your person.');
      S.selecting = false; S.sel.clear();
      drawQuery(); run(true);
    } catch (e) { toast(e.message); }
  }

  function toggle(id, t) {
    S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id);
    t.setAttribute('aria-checked', S.sel.has(id));
    drawResults();
  }

  function videoCard(v, k, all) {
    const dur = (v.duration || 1) * 1000;
    const spans = v.spans || [];
    const open = at => openViewer(all, k, at);
    return h('article', { class: 'vcard' },
      h('button', { class: 'th', onclick: () => open(spans[0]?.start ?? 0), 'aria-label': 'Play ' + v.name },
        v.thumb ? h('img', { src: `/api/media/${v.id}/thumb`, loading: 'lazy', alt: '' }) : null,
        v.face_id ? h('img', { class: 'who', src: `/api/faces/${v.face_id}/crop`, alt: 'Best match' }) : null,
        h('span', { class: 'badge', style: 'position:absolute;left:6px;bottom:6px;font-size:11px;font-weight:700;padding:2px 7px;border-radius:999px;background:rgba(0,0,0,.65);color:#fff' }, clock(dur))),
      h('div', {}, h('h4', { title: v.name }, v.name),
        h('div', { class: 'meta' }, `${v.spans_total} appearance${v.spans_total === 1 ? '' : 's'} · ${Math.round(v.sim * 100)}% match`),
        h('div', { class: 'tl', 'aria-hidden': 'true' }, spans.map(s => h('i', { style: `left:${s.start / dur * 100}%;width:${Math.max(0.5, (s.end - s.start) / dur * 100)}%` })))),
      h('div', { class: 'wide stamps' }, spans.slice(0, 12).map(s =>
        h('button', { class: 'stamp', onclick: () => open(s.start) }, h('img', { src: `/api/faces/${s.face_id}/crop`, alt: '' }), `${clock(s.start)}–${clock(s.end)}`)),
        spans.length > 12 ? h('button', { class: 'stamp', style: 'padding:0 12px', onclick: () => open(spans[12].start) }, `+${spans.length - 12} more`) : null,
        h('button', { class: 'stamp', style: 'padding:0 12px;color:var(--mute)', onclick: () => notThem(spans.map(s => s.face_id)) }, 'Not this person')));
  }
}

export function download(ids) {
  const f = h('form', { method: 'post', action: '/api/export', style: 'display:none' }, h('input', { name: 'ids', value: ids.join(',') }));
  document.body.append(f); f.submit(); setTimeout(() => f.remove(), 1000);
  toast('Preparing your zip…');
}
