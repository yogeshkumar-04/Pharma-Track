if (localStorage.getItem('pt_token')) location.replace('dashboard.html');
document.documentElement.dataset.theme = 'light';
PT.$('#f').addEventListener('submit', async e => {
  e.preventDefault(); const b = PT.$('#b'), err = PT.$('#err'); b.disabled = true; err.hidden = true; b.textContent = 'Signing in…';
  try {
    const r = await PT.api('/auth/login', { method: 'POST', body: { username: PT.$('#u').value.trim(), password: PT.$('#p').value } });
    localStorage.setItem('pt_token', r.access_token); location.href = 'dashboard.html';
  } catch (ex) { err.textContent = ex.message; err.hidden = false; b.disabled = false; b.textContent = 'Sign in'; }
});
