import { api } from './api.js';
import { h, put, brackets, credit } from './ui.js';

/** Sign in / create account / first-run setup. Resolves when the user is signed in. */
export function showAuth(root, state) {
  return new Promise(resolve => {
    let mode = state.needs_setup ? 'setup' : 'login';
    const render = () => {
      const setup = mode === 'setup', signup = mode === 'signup', login = mode === 'login';
      const err = h('div', { class: 'err', role: 'alert' });
      const user = h('input', { name: 'username', autocomplete: 'username', required: true, minlength: 3, maxlength: 32, autocapitalize: 'none' });
      const pass = h('input', { name: 'password', type: 'password', required: true, minlength: signup || setup ? 8 : 1,
        autocomplete: signup || setup ? 'new-password' : 'current-password' });
      const code = h('input', { name: 'code', autocomplete: 'off' });
      const consent = h('input', { type: 'checkbox', required: true });
      const btn = h('button', { class: 'btn primary', style: 'width:100%;min-height:50px', type: 'submit' },
        setup ? 'Create admin account' : signup ? 'Create account' : 'Sign in');
      const form = h('form', {
        onsubmit: async e => {
          e.preventDefault(); err.textContent = ''; btn.disabled = true;
          try {
            await api(login ? '/api/auth/login' : '/api/auth/signup', {
              method: 'POST', json: login ? { username: user.value, password: pass.value }
                : { username: user.value, password: pass.value, consent: consent.checked, setup_code: code.value }
            });
            resolve();
          } catch (ex) { err.textContent = ex.message; btn.disabled = false; }
        },
      });
      put(form,
        h('label', { class: 'field' }, h('span', {}, 'Username'), user),
        h('label', { class: 'field' }, h('span', {}, 'Password' + (login ? '' : ' (8+ characters)')), pass),
        setup && state.setup_code_required ? h('label', { class: 'field' }, h('span', {}, 'Setup code (FM_SETUP_CODE in your .env)'), code) : null,
        login ? null : h('label', { class: 'check' }, consent,
          h('span', {}, 'I understand FaceMatch stores my photos, videos and face signatures, and I agree to the ', h('a', { href: '/privacy', target: '_blank' }, 'privacy terms'), '.')),
        err, btn);
      const swap = login
        ? (state.signup_open ? h('div', { class: 'swap' }, 'New here? ', h('button', { type: 'button', onclick: () => { mode = 'signup'; render(); } }, 'Create an account')) : h('div', { class: 'swap' }, 'Sign-up is closed. Ask the admin for an account.'))
        : (setup ? null : h('div', { class: 'swap' }, 'Have an account? ', h('button', { type: 'button', onclick: () => { mode = 'login'; render(); } }, 'Sign in')));
      root.replaceChildren(h('div', { class: 'auth' }, h('div', { class: 'card' },
        h('div', { class: 'brand' }, h('img', { src: '/static/icon.svg', alt: '' }), 'FaceMatch'),
        h('h1', {}, setup ? 'Set up your server' : signup ? 'Create your account' : 'Find anyone in your library'),
        h('p', { class: 'lead' }, setup ? 'The first account is the admin. You can open or close sign-up later.' : signup ? 'Your photos and videos stay private to you.' : 'Search by face across every photo and video you have uploaded.'),
        login && !state.has_password ? h('p', { class: 'muted' }, 'The library on this PC has no password yet. On that PC, run: docker compose exec api python -m app.reset_password owner') : null,
        brackets(h('div', { style: 'padding:22px 18px;border-radius:14px;background:var(--panel)' }, form)), swap, credit())));
      user.focus();
    };
    render();
  });
}
