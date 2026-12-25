import { api } from './api.js';
import { h, fill, $, svg, ICON, applyTheme } from './ui.js';
import { showAuth } from './auth.js';
import { mountSearch, setBaseThreshold } from './search.js';
import { mountLibrary, refreshLibrary } from './library.js';
import { mountUpload, uploadsActive } from './upload.js';
import { mountAccount } from './account.js';

const root = $('#root');
let me = null, pollT = 0, lastStats = null, tab = 'search';

try { applyTheme(localStorage.getItem('fm_theme') || 'dusk'); } catch { applyTheme('dusk'); }
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
window.addEventListener('fm:unauth', () => boot());

async function boot() {
  clearTimeout(pollT);
  let why = null;
  const st = await api('/api/auth/state').catch(e => { why = e; return null; });
  if (why && why.status === 403) { root.replaceChildren(h('div', { class: 'auth' }, h('div', { class: 'card' }, h('h1', {}, 'Open FaceMatch on its own PC'), h('p', { class: 'lead' }, why.message)))); return; }
  if (!st) { root.replaceChildren(h('div', { class: 'auth' }, h('div', { class: 'card' }, h('h1', {}, 'Can’t reach the server'), h('p', { class: 'lead' }, 'Check your connection and try again.'), h('button', { class: 'btn primary', onclick: boot }, 'Retry')))); return; }
  setBaseThreshold(st.match_threshold);
  if (!st.user) {
    await showAuth(root, st);
    return boot();
  }
  me = { ...st.user, login: st.login, hasPassword: st.has_password };
  applyTheme(me.theme);
  shell();
}

const TABS = [['search', 'Find', ICON.search], ['library', 'Library', ICON.grid], ['upload', 'Upload', ICON.up], ['account', 'Account', ICON.user]];
let pill, main, tabEl;

function shell() {
  pill = h('span', { class: 'pill', hidden: true });
  main = h('main', { id: 'main' });
  tabEl = h('nav', { class: 'tabs', 'aria-label': 'Main' }, TABS.map(([id, label, ic]) =>
    h('a', { href: '#' + id, dataset: { tab: id } }, svg(ic), label)));
  root.replaceChildren(h('div', { class: 'app' },
    h('header', { class: 'top' }, h('div', { class: 'brand' }, h('img', { src: '/static/icon.svg', alt: '' }), 'FaceMatch'), h('span', { class: 'spacer' }), pill),
    tabEl, main));
  window.onhashchange = route;
  route();
  poll();
}

const mounted = {};
function route() {
  const id = (location.hash || '#search').slice(1);
  tab = TABS.some(t => t[0] === id) ? id : 'search';
  tabEl.querySelectorAll('a').forEach(a => a.dataset.tab === tab ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  // Search and Upload keep their state when you switch tabs, so each lives in its own persistent container.
  for (const [t] of TABS) {
    let c = mounted[t];
    if (!c) {
      c = mounted[t] = h('section', { dataset: { pane: t }, hidden: true });
      main.append(c);
      if (t === 'search') mountSearch(c);
      if (t === 'upload') mountUpload(c);
    }
    c.hidden = t !== tab;
  }
  if (tab === 'library') mountLibrary(mounted.library);
  if (tab === 'account') mountAccount(mounted.account, me, () => { for (const k in mounted) delete mounted[k]; boot(); });
  main.scrollTo(0, 0);
}

async function poll() {
  clearTimeout(pollT);
  try {
    const s = await api('/api/stats');
    const left = s.pending;
    pill.hidden = !(left || uploadsActive() || s.failed);
    fill(pill,
      left ? h('span', { class: 'dot' }) : null,
      left ? h('span', {}, 'Indexing ', h('b', {}, left.toLocaleString()), ' left') : uploadsActive() ? h('span', {}, 'Uploading…') : h('span', {}, h('b', {}, s.failed), ' failed'));
    if (lastStats && (lastStats.pending !== s.pending || lastStats.done !== s.done) && tab === 'library') refreshLibrary();
    lastStats = s;
    pollT = setTimeout(poll, left || uploadsActive() ? 3000 : 15000);
  } catch (e) { pollT = setTimeout(poll, 8000); }
}

boot();
