import { h, svg, ICON, clock } from './ui.js';

/** Full-screen viewer for photos and videos. items: [{id, kind, name, spans?}]  */
export function openViewer(items, index = 0, startMs = null) {
  let i = index, video = null, raf = 0;
  const body = h('div', { class: 'vb' });
  const foot = h('div', { class: 'vf-foot' });
  const title = h('div', { class: 't' });
  const dl = h('a', { class: 'btn small', 'aria-label': 'Download original' }, 'Download');
  const root = h('div', { class: 'viewer', role: 'dialog', 'aria-modal': 'true' },
    h('div', { class: 'vh' }, h('button', { class: 'btn small', onclick: close, 'aria-label': 'Close' }, '✕'), title, dl),
    body, foot);
  const prev = h('button', { class: 'nav l', onclick: () => go(-1), 'aria-label': 'Previous' }, '‹');
  const next = h('button', { class: 'nav r', onclick: () => go(1), 'aria-label': 'Next' }, '›');
  document.body.append(root);
  document.body.style.overflow = 'hidden';
  document.addEventListener('keydown', key);
  let x0 = null;
  body.addEventListener('touchstart', e => { x0 = e.touches.length === 1 ? e.touches[0].clientX : null; }, { passive: true });
  body.addEventListener('touchend', e => {
    if (x0 == null || video) return;
    const dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 60) go(dx < 0 ? 1 : -1);
  });

  function key(e) {
    if (e.key === 'Escape') close();
    else if (e.key === 'ArrowLeft') go(-1);
    else if (e.key === 'ArrowRight') go(1);
  }
  function close() {
    cancelAnimationFrame(raf);
    video?.pause();
    document.removeEventListener('keydown', key);
    document.body.style.overflow = '';
    root.remove();
  }
  function go(d) { const n = i + d; if (n >= 0 && n < items.length) { i = n; show(null); } }

  function show(seekMs) {
    cancelAnimationFrame(raf);
    video?.pause(); video = null;
    const it = items[i];
    body.replaceChildren(); foot.replaceChildren();
    title.textContent = it.name;
    dl.href = `/api/media/${it.id}/file?download=1`;
    if (it.kind === 'video') {
      video = h('video', { controls: true, playsinline: true, preload: 'metadata', src: `/api/media/${it.id}/play` });
      body.append(video);
      const spans = it.spans || [];
      if (spans.length) {
        video.addEventListener('loadedmetadata', () => {
          const dur = video.duration * 1000;
          const tl = h('div', { class: 'vtl', 'aria-label': 'When this person appears' });
          for (const s of spans) {
            tl.append(h('button', {
              style: `left:${s.start / dur * 100}%;width:${Math.max(0.6, (s.end - s.start) / dur * 100)}%`,
              title: `${clock(s.start)} – ${clock(s.end)}`, 'aria-label': `Jump to ${clock(s.start)}`,
              onclick: () => { video.currentTime = s.start / 1000; video.play().catch(() => {}); },
            }));
          }
          const cur = h('div', { class: 'cur' }); tl.append(cur);
          const tick = () => { cur.style.left = (video.currentTime * 1000 / dur * 100) + '%'; raf = requestAnimationFrame(tick); };
          tick();
          foot.append(tl, h('div', { class: 'vstamps' }, spans.map(s =>
            h('button', { class: 'stamp', onclick: () => { video.currentTime = s.start / 1000; video.play().catch(() => {}); } },
              h('img', { src: `/api/faces/${s.face_id}/crop`, alt: '' }), `${clock(s.start)} – ${clock(s.end)}`))));
        }, { once: true });
        video.addEventListener('loadedmetadata', () => {
          const t = seekMs != null ? seekMs : spans[0].start;
          video.currentTime = Math.max(0, t / 1000 - 0.5);
        }, { once: true });
      }
    } else {
      body.append(h('img', { class: 'big', src: `/api/media/${it.id}/view`, alt: it.name }));
    }
    body.append(prev, next);
    prev.hidden = i === 0; next.hidden = i === items.length - 1;
  }
  show(startMs);
  return close;
}
