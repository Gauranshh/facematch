import { api } from './api.js';
import { h, toast, bytes, THEMES, applyTheme, sheet, credit } from './ui.js';

let deferredInstall = null;
window.addEventListener('beforeinstallprompt', e => { e.preventDefault(); deferredInstall = e; });

export async function mountAccount(el, me, onLogout) {
  const st = await api('/api/stats').catch(() => null);
  const err = h('div', { class: 'err' });
  const themeRow = h('div', { class: 'swatches' }, THEMES.map(([id, c, label]) =>
    h('button', { class: 'sw', style: `--c:${c}`, 'aria-label': label, title: label, 'aria-pressed': document.documentElement.dataset.theme === id,
      onclick: async e => {
        applyTheme(id);
        themeRow.querySelectorAll('.sw').forEach(b => b.setAttribute('aria-pressed', b === e.currentTarget));
        api('/api/me/theme', { method: 'POST', json: { theme: id } }).catch(() => {});
      } })));
  const ios = /iphone|ipad/i.test(navigator.userAgent) && !navigator.standalone;
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  const children = [
    h('div', { class: 'page-h' }, h('h2', {}, me.login ? me.username : 'This PC'), h('p', {}, !me.login ? 'No login needed' : me.role === 'admin' ? 'Admin' : 'Member')),
    st ? h('div', { class: 'card2' }, h('h3', {}, 'Your library'),
      h('div', { class: 'stat-grid' },
        stat(st.photos, 'photos'), stat(st.videos, 'videos'), stat(st.faces, 'faces found'),
        stat(bytes(st.bytes) + (st.quota ? ' / ' + bytes(st.quota) : ''), 'storage used'))) : null,
    h('div', { class: 'card2' }, h('h3', {}, 'Theme'), themeRow),
    !standalone ? h('div', { class: 'card2' }, h('h3', {}, 'Install as an app'),
      ios ? h('p', { class: 'muted', style: 'margin:0' }, 'In Safari tap the Share button, then “Add to Home Screen”.')
        : h('button', { class: 'btn primary', onclick: async () => {
          if (!deferredInstall) return toast('Use your browser menu → “Install app” / “Add to Home screen”.');
          deferredInstall.prompt(); deferredInstall = null;
        } }, 'Install FaceMatch')) : null,
    me.role === 'admin' && me.login ? h('div', { id: 'admin' }) : null,
    !me.login ? h('div', { class: 'card2' }, h('h3', {}, 'Login'),
      h('p', { class: 'muted', style: 'margin:0 0 14px' }, 'FaceMatch opens without a login and only on this PC. Anyone who can use this PC can see your library. FaceMatch stores face signatures of the people in your photos; see ',
        h('a', { href: '/privacy', target: '_blank' }, 'Privacy'), '.'),
      me.hasPassword ? null : h('button', { class: 'btn', onclick: firstPwSheet }, 'Ask for a password')) : null,
    !me.login ? null : h('div', { class: 'card2' }, h('h3', {}, 'Account'),
      h('div', { class: 'chips' },
        h('button', { class: 'btn', onclick: pwSheet }, 'Change password'),
        h('button', { class: 'btn', onclick: async () => { await api('/api/auth/logout', { method: 'POST' }); onLogout(); } }, 'Sign out'),
        h('a', { class: 'btn', href: '/privacy', target: '_blank' }, 'Privacy'),
        h('button', { class: 'btn danger', onclick: delSheet }, 'Delete my account'))),
    credit(),
  ];
  el.replaceChildren(h('div', { class: 'wrap' }, children));
  if (me.role === 'admin' && me.login) adminPanel(el.querySelector('#admin'));

  function firstPwSheet() {
    const u = h('input', { autocomplete: 'username', required: true, minlength: 3, maxlength: 32, autocapitalize: 'none', value: me.username });
    const n = h('input', { type: 'password', autocomplete: 'new-password', required: true, minlength: 8 }), e = h('div', { class: 'err', role: 'alert' });
    const close = sheet('Ask for a password', h('form', { onsubmit: async ev => {
      ev.preventDefault();
      try { await api('/api/me/first-password', { method: 'POST', json: { username: u.value, new: n.value } }); close(); toast('Password set'); onLogout(); } catch (x) { e.textContent = x.message; }
    } }, h('p', { class: 'muted' }, 'From now on FaceMatch asks for this username and password. Your library stays as it is.'),
    h('label', { class: 'field' }, h('span', {}, 'Username'), u), h('label', { class: 'field' }, h('span', {}, 'Password (8+ characters)'), n), e,
    h('button', { class: 'btn primary', type: 'submit' }, 'Save')));
  }
  function pwSheet() {
    const o = h('input', { type: 'password', autocomplete: 'current-password' }), n = h('input', { type: 'password', autocomplete: 'new-password', minlength: 8 }), e = h('div', { class: 'err' });
    const close = sheet('Change password', h('form', { onsubmit: async ev => {
      ev.preventDefault();
      try { await api('/api/me/password', { method: 'POST', json: { old: o.value, new: n.value } }); close(); toast('Password changed'); } catch (x) { e.textContent = x.message; }
    } }, h('label', { class: 'field' }, h('span', {}, 'Current password'), o), h('label', { class: 'field' }, h('span', {}, 'New password (8+)'), n), e,
    h('button', { class: 'btn primary', type: 'submit' }, 'Save')));
  }
  function delSheet() {
    const p = h('input', { type: 'password', autocomplete: 'current-password' }), e = h('div', { class: 'err' });
    const close = sheet('Delete my account', h('form', { onsubmit: async ev => {
      ev.preventDefault();
      try { await api('/api/me/delete', { method: 'POST', json: { password: p.value } }); close(); onLogout(); } catch (x) { e.textContent = x.message; }
    } }, h('p', { class: 'muted' }, 'This permanently deletes your photos, videos, face data and account. It cannot be undone.'),
    h('label', { class: 'field' }, h('span', {}, 'Type your password to confirm'), p), e,
    h('button', { class: 'btn danger', type: 'submit' }, 'Delete everything')));
  }
}
const stat = (n, label) => h('div', { class: 'stat' }, h('b', {}, typeof n === 'number' ? n.toLocaleString() : n), h('span', {}, label));

async function adminPanel(box) {
  const o = await api('/api/admin/overview').catch(() => null);
  if (!o) return;
  const j = o.jobs;
  box.replaceChildren(h('div', { class: 'card2' }, h('h3', {}, 'Server'),
    h('div', { class: 'stat-grid', style: 'margin-bottom:14px' },
      stat(j.queued || 0, 'jobs waiting'), stat(j.running || 0, 'running now'), stat(j.failed || 0, 'failed'),
      stat(o.faces, 'faces indexed'), stat(o.users.length, 'accounts')),
    h('label', { class: 'check', style: 'align-items:center' },
      h('input', { type: 'checkbox', checked: o.signup, onchange: async e => { await api('/api/admin/signup', { method: 'POST', json: { open: e.target.checked } }); toast(e.target.checked ? 'Sign-up is open' : 'Sign-up is closed'); } }),
      h('span', {}, 'Anyone can create an account')),
    j.failed ? h('button', { class: 'btn small', onclick: async () => { await api('/api/admin/jobs/retry-failed', { method: 'POST' }); toast('Failed jobs re-queued'); adminPanel(box); } }, 'Retry failed jobs') : null,
    h('div', { class: 'scroll-x', style: 'margin-top:12px' }, h('table', {},
      h('thead', {}, h('tr', {}, ['User', 'Files', 'Storage', 'Limit (GB)', ''].map(t => h('th', {}, t)))),
      h('tbody', {}, o.users.map(u => h('tr', {},
        h('td', {}, u.username + (u.role === 'admin' ? ' ★' : '')), h('td', {}, u.items), h('td', {}, bytes(u.bytes)),
        h('td', {}, h('input', { value: u.quota_bytes == null ? '' : (u.quota_bytes / 2 ** 30), placeholder: 'default ' + o.default_quota_gb, size: 8, style: 'width:90px;min-height:34px;border-radius:8px;border:1px solid var(--line);background:var(--panel2);padding:0 8px',
          onchange: async e => { const v = e.target.value.trim(); await api(`/api/admin/users/${u.id}/quota`, { method: 'POST', json: { gb: v === '' ? null : +v } }); toast('Saved'); } })),
        h('td', {}, u.role === 'admin' ? null : h('button', { class: 'btn small danger', onclick: async () => {
          if (!confirm(`Delete ${u.username} and all of their files?`)) return;
          await api(`/api/admin/users/${u.id}`, { method: 'DELETE' }); adminPanel(box);
        } }, 'Delete')))))))));
}
