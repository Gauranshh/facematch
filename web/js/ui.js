// Tiny DOM helpers. Text is always inserted as text, never as HTML, so file names can't inject markup.
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style') el.style.cssText = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
// DOM append()/replaceChildren() would print the word "null", so these drop empty children first.
const real = a => a.flat(Infinity).filter(x => x != null && x !== false);
export const put = (el, ...kids) => (el.append(...real(kids)), el);
export const fill = (el, ...kids) => (el.replaceChildren(...real(kids)), el);
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];

export function svg(inner, cls) {          // inner is a trusted constant from this file
  const w = document.createElement('span');
  w.innerHTML = `<svg viewBox="0 0 24 24" ${cls ? `class="${cls}"` : ''} aria-hidden="true">${inner}</svg>`;
  return w.firstChild;
}
export const ICON = {
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  grid: '<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>',
  up: '<path d="M12 16V5M7.500 9.500L12 5l4.500 4.500M5 19h14"/>',
  user: '<circle cx="12" cy="8.500" r="3.800"/><path d="M5 20c1-4 4-5.500 7-5.500s6 1.500 7 5.500"/>',
  play: '<path d="M8 5.500v13l11-6.500z" style="fill:currentColor;stroke:none"/>',
};

let toastEl;
export function toast(msg, ms = 3200) {
  toastEl?.remove();
  toastEl = h('div', { class: 'toast', role: 'status' }, msg);
  document.body.append(toastEl);
  setTimeout(() => toastEl?.remove(), ms);
}

export function sheet(title, body) {
  const close = () => { scrim.remove(); document.removeEventListener('keydown', esc); };
  const esc = e => e.key === 'Escape' && close();
  const scrim = h('div', { class: 'scrim', onclick: e => e.target === scrim && close() },
    h('div', { class: 'sheet', role: 'dialog', 'aria-label': title }, h('h3', {}, title), body));
  document.addEventListener('keydown', esc);
  document.body.append(scrim);
  return close;
}

export const bytes = n => {
  if (n == null) return '';
  const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (n >= 100 || i === 0 ? n.toFixed(0) : n.toFixed(1)) + ' ' + u[i];
};
export const clock = ms => {                // 75000 -> 1:15, 3725000 -> 1:02:05
  const s = Math.max(0, Math.floor(ms / 1000)), hh = Math.floor(s / 3600), mm = Math.floor(s % 3600 / 60), ss = s % 60;
  return (hh ? hh + ':' + String(mm).padStart(2, '0') : mm) + ':' + String(ss).padStart(2, '0');
};
export const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

const REPO = 'https://github.com/Gauranshh/facematch';
/** Author credit and legal notices. Must stay visible in modified versions (see NOTICE). */
export const credit = () => h('p', { class: 'credit' }, 'FaceMatch, created by ',
  h('a', { href: REPO, target: '_blank', rel: 'noopener' }, 'Gauransh Bhartia'), '. © 2026. Free software under the ',
  h('a', { href: REPO + '/blob/main/LICENSE', target: '_blank', rel: 'noopener' }, 'AGPL-3.0'), ', with no warranty. ',
  h('a', { href: REPO, target: '_blank', rel: 'noopener' }, 'Source code'));

export const THEMES = [['dusk', '#0e1117', 'Dusk'], ['paper', '#f3f4f7', 'Paper'], ['mint', '#3ee6a8', 'Mint'],
  ['ember', '#ff6a3d', 'Ember'], ['ocean', '#4cc3ff', 'Ocean'], ['mono', '#ffffff', 'Mono']];
export function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem('fm_theme', t); } catch {}
  const bg = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
  document.querySelector('meta[name=theme-color]')?.setAttribute('content', bg);
}
export function brackets(el) { el.classList.add('vf'); el.append(h('i'), h('i')); return el; }
