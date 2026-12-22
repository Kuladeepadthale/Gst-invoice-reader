// Shared helpers for the account pages.
async function api(path, body) {
  const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) });
  let data = {};
  try { data = await res.json(); } catch (e) {}
  if (!res.ok) {
    const d = data.detail;
    throw new Error(typeof d === 'string' ? d : Array.isArray(d) ? 'Please check the form and try again' : 'Something went wrong (' + res.status + ')');
  }
  return data;
}
function say(el, text, kind) { el.textContent = text; el.className = 'msg' + (kind ? ' ' + kind : ''); }
function nextUrl() {
  const n = new URLSearchParams(location.search).get('next') || '/';
  return n.startsWith('/') && !n.startsWith('//') ? n : '/';
}
function bindForm(form, handler) {
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const btn = form.querySelector('button[type=submit]'), msg = form.querySelector('.msg');
    btn.disabled = true; say(msg, '');
    try { await handler(Object.fromEntries(new FormData(form)), msg); }
    catch (err) { say(msg, err.message, 'err'); }
    finally { btn.disabled = false; }
  });
}
fetch('/api/me').then(r => r.json()).then(me => {
  const nav = document.querySelector('.nav');
  if (!nav) return;
  nav.innerHTML = '<a href="/pricing">Pricing</a>' + (me.logged_in
    ? '<a href="/account">Account</a>' : '<a href="/login">Log in</a><a class="cta" href="/signup">Sign up free</a>');
}).catch(() => {});
