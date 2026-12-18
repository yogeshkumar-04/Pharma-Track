/* PharmaTrack frontend core: API client, UI helpers, layout. No inline scripts (CSP-friendly). */
const PT = (() => {
  const TOKEN = 'pt_token', THEME = 'pt_theme';
  const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const money = v => v == null ? '—' : '₹' + Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const num = v => v == null ? '—' : Number(v).toLocaleString('en-IN');
  const date = v => v ? String(v).slice(0, 10) : '—';
  const label = s => String(s || '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
  const pill = (s, text) => `<span class="pill p-${esc(s)}">${esc(text ?? label(s))}</span>`;
  const today = () => new Date().toISOString().slice(0, 10);
  const addDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
  let user = null;

  document.documentElement.dataset.theme = localStorage.getItem(THEME) || 'light';

  function errText(d) {
    if (!d) return 'Request failed';
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) return d.map(e => `${(e.loc || []).filter(x => x !== 'body').join('.')}: ${String(e.msg).replace('Value error, ', '')}`).join('; ');
    return JSON.stringify(d);
  }
  async function api(path, { method = 'GET', body, raw = false, form } = {}) {
    const headers = {}, t = localStorage.getItem(TOKEN);
    if (t) headers.Authorization = 'Bearer ' + t;
    let payload;
    if (form) payload = form; else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
    const r = await fetch('/api' + path, { method, headers, body: payload });
    if (r.status === 401 && !path.startsWith('/auth/login')) { localStorage.removeItem(TOKEN); location.href = 'login.html'; throw new Error('Session expired'); }
    if (!r.ok) { let d; try { d = (await r.json()).detail; } catch { } throw new Error(errText(d) || r.statusText); }
    return raw ? r : (r.status === 204 ? null : r.json());
  }
  async function download(path, filename) {
    const r = await api(path, { raw: true }), b = await r.blob(), a = document.createElement('a');
    a.href = URL.createObjectURL(b); a.download = filename; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }
  async function openBlob(path) { const r = await api(path, { raw: true }); window.open(URL.createObjectURL(await r.blob()), '_blank'); }

  function toast(msg, type = 'success') {
    let box = $('.toasts'); if (!box) { box = document.createElement('div'); box.className = 'toasts'; document.body.appendChild(box); }
    const t = document.createElement('div'); t.className = 'toast ' + type; t.textContent = msg; box.appendChild(t); setTimeout(() => t.remove(), type === 'error' ? 6500 : 3500);
  }
  const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message, 'error'); } };

  function modal({ title, body = '', footer = '', wide = false }) {
    const bg = document.createElement('div'); bg.className = 'modal-bg';
    bg.innerHTML = `<div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true"><div class="modal-h"><h2>${esc(title)}</h2><button class="icon-btn" data-close aria-label="Close">✕</button></div><div class="modal-b"></div>${footer ? '<div class="modal-f"></div>' : ''}</div>`;
    const b = $('.modal-b', bg); typeof body === 'string' ? b.innerHTML = body : b.appendChild(body);
    if (footer) { const f = $('.modal-f', bg); typeof footer === 'string' ? f.innerHTML = footer : f.appendChild(footer); }
    const close = () => { bg.remove(); document.removeEventListener('keydown', onKey); };
    const onKey = e => e.key === 'Escape' && close();
    bg.addEventListener('mousedown', e => { if (e.target === bg) close(); });
    bg.addEventListener('click', e => { if (e.target.closest('[data-close]')) close(); });
    document.addEventListener('keydown', onKey); document.body.appendChild(bg);
    return { el: bg, body: b, close };
  }
  function confirmBox(msg, okLabel = 'Confirm', danger = false) {
    return new Promise(res => {
      const m = modal({ title: 'Please confirm', body: `<p>${esc(msg)}</p>`, footer: `<button class="btn sec" data-close>Cancel</button><button class="btn ${danger ? 'danger' : ''}" data-ok>${esc(okLabel)}</button>` });
      $('[data-ok]', m.el).onclick = () => { m.close(); res(true); };
      m.el.addEventListener('click', e => { if (e.target.closest('[data-close]')) res(false); });
    });
  }

  /* form modal: fields = [{name,label,type,options:[{v,l}],required,step,min,max,placeholder,full,value,help}] */
  function formModal({ title, fields, values = {}, submit = 'Save', onSubmit, wide = false, intro = '' }) {
    const f = document.createElement('form'); f.noValidate = false;
    f.innerHTML = `${intro ? `<p class="muted">${intro}</p>` : ''}<div class="err" hidden></div><div class="form-grid">${fields.map(fd => {
      const v = values[fd.name] ?? fd.value ?? '', req = fd.required ? 'required' : '', id = 'f_' + fd.name;
      let inp;
      if (fd.type === 'select') inp = `<select id="${id}" name="${fd.name}" ${req}>${fd.required ? '' : '<option value="">—</option>'}${(fd.options || []).map(o => `<option value="${esc(o.v)}" ${String(o.v) === String(v) ? 'selected' : ''}>${esc(o.l)}</option>`).join('')}</select>`;
      else if (fd.type === 'textarea') inp = `<textarea id="${id}" name="${fd.name}" rows="3" ${req} placeholder="${esc(fd.placeholder || '')}">${esc(v)}</textarea>`;
      else if (fd.type === 'checkbox') inp = `<input type="checkbox" id="${id}" name="${fd.name}" ${v ? 'checked' : ''} style="width:auto">`;
      else inp = `<input id="${id}" name="${fd.name}" type="${fd.type || 'text'}" value="${esc(v)}" ${req} ${fd.step ? `step="${fd.step}"` : ''} ${fd.min != null ? `min="${fd.min}"` : ''} ${fd.max != null ? `max="${fd.max}"` : ''} placeholder="${esc(fd.placeholder || '')}" ${fd.type === 'password' ? 'autocomplete="new-password"' : ''}>`;
      return `<div class="${fd.full || fd.type === 'textarea' ? 'full' : ''}"><label for="${id}">${esc(fd.label)}${fd.required ? ' *' : ''}</label>${inp}${fd.help ? `<div class="muted" style="font-size:11.5px;margin-top:3px">${esc(fd.help)}</div>` : ''}</div>`;
    }).join('')}</div>`;
    const m = modal({ title, body: f, wide, footer: `<button type="button" class="btn sec" data-close>Cancel</button><button type="submit" class="btn" form="">${esc(submit)}</button>` });
    const btn = $('.modal-f .btn:not(.sec)', m.el); btn.onclick = () => f.requestSubmit();
    f.addEventListener('submit', async e => {
      e.preventDefault(); const out = {};
      fields.forEach(fd => { const el = f.elements[fd.name]; let v = fd.type === 'checkbox' ? el.checked : el.value; if (fd.type === 'number') v = v === '' ? null : Number(v); else if (typeof v === 'string' && v === '' && fd.type !== 'textarea' && !fd.keepEmpty) v = fd.type === 'select' || fd.type === 'date' ? null : v; out[fd.name] = v; });
      btn.disabled = true; $('.err', f).hidden = true;
      try { await onSubmit(out, m); m.close(); } catch (er) { const box = $('.err', f); box.textContent = er.message; box.hidden = false; box.scrollIntoView({ block: 'nearest' }); } finally { btn.disabled = false; }
    });
    setTimeout(() => (f.querySelector('input:not([type=checkbox]),select,textarea') || {}).focus?.(), 50);
    return m;
  }

  /* table: columns=[{key,label,render(row),sort,cls}] */
  function table(container, { columns, rows, search = true, pageSize = 15, empty = 'No records found', onAction, searchPlaceholder = 'Search…', extra = '' }) {
    let q = '', page = 0, sortKey = null, dir = 1, data = rows;
    container.innerHTML = `<div class="toolbar">${search ? `<input type="search" placeholder="${esc(searchPlaceholder)}" data-q>` : ''}<span class="sp"></span>${extra}</div><div class="tbl-wrap"><table><thead></thead><tbody></tbody></table></div><div class="pager"></div>`;
    const thead = $('thead', container), tbody = $('tbody', container), pager = $('.pager', container);
    const text = r => columns.map(c => String(r[c.key] ?? '')).join(' ').toLowerCase();
    function draw() {
      let list = data.filter(r => !q || text(r).includes(q));
      if (sortKey) list = [...list].sort((a, b) => { const x = a[sortKey], y = b[sortKey]; return (x == null) - (y == null) || (x > y ? 1 : x < y ? -1 : 0) * dir; });
      const pages = Math.max(1, Math.ceil(list.length / pageSize)); page = Math.min(page, pages - 1);
      thead.innerHTML = '<tr>' + columns.map(c => `<th class="${c.sort !== false && c.key ? 'sortable' : ''} ${c.cls || ''}" data-k="${c.key || ''}">${esc(c.label)}${sortKey === c.key ? (dir > 0 ? ' ▲' : ' ▼') : ''}</th>`).join('') + '</tr>';
      tbody.innerHTML = list.length ? list.slice(page * pageSize, (page + 1) * pageSize).map(r => '<tr>' + columns.map(c => `<td class="${c.cls || ''}">${c.render ? c.render(r) : esc(r[c.key] ?? '—')}</td>`).join('') + '</tr>').join('') : `<tr><td colspan="${columns.length}" class="empty">${esc(empty)}</td></tr>`;
      const rowsOnPage = list.slice(page * pageSize, (page + 1) * pageSize); tbody.__rows = rowsOnPage;
      pager.innerHTML = list.length > pageSize ? `<span>${list.length} records</span><button class="btn sec sm" data-p="-1" ${page === 0 ? 'disabled' : ''}>‹ Prev</button><span>${page + 1} / ${pages}</span><button class="btn sec sm" data-p="1" ${page >= pages - 1 ? 'disabled' : ''}>Next ›</button>` : `<span>${list.length} record(s)</span>`;
    }
    container.addEventListener('input', e => { if (e.target.matches('[data-q]')) { q = e.target.value.toLowerCase(); page = 0; draw(); } });
    container.addEventListener('click', e => {
      const th = e.target.closest('th.sortable'); if (th) { const k = th.dataset.k; dir = sortKey === k ? -dir : 1; sortKey = k; draw(); return; }
      const p = e.target.closest('[data-p]'); if (p) { page += +p.dataset.p; draw(); return; }
      const a = e.target.closest('[data-act]'); if (a && onAction) { const tr = a.closest('tr'), idx = [...tbody.children].indexOf(tr); onAction(a.dataset.act, tbody.__rows[idx], a); }
    });
    draw();
    return { setRows(r) { data = r; draw(); }, redraw: draw };
  }

  const charts = {};
  function chart(id, cfg) {
    if (!window.Chart) return; const el = document.getElementById(id); if (!el) return; charts[id]?.destroy();
    const dark = document.documentElement.dataset.theme === 'dark', grid = dark ? 'rgba(255,255,255,.08)' : 'rgba(0,0,0,.06)', tick = dark ? '#93a3b8' : '#6b7a8c';
    Chart.defaults.color = tick; Chart.defaults.font.family = 'Inter, system-ui, sans-serif';
    cfg.options = Object.assign({ responsive: true, maintainAspectRatio: false, plugins: { legend: { display: cfg.type === 'doughnut' || cfg.type === 'pie' || (cfg.data.datasets.length > 1), position: 'bottom' } } }, cfg.options || {});
    if (!['doughnut', 'pie', 'radar'].includes(cfg.type)) cfg.options.scales = Object.assign({ x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true } }, y: { grid: { color: grid }, beginAtZero: true } }, cfg.options.scales || {});
    charts[id] = new Chart(el, cfg); return charts[id];
  }
  const PALETTE = ['#13a89e', '#0b2545', '#e8890c', '#d6364b', '#2f7fd1', '#8e6bbf', '#1e9e5a', '#c9a227', '#6b7a8c'];

  const NAV = [
    ['Overview'], ['dashboard', 'Dashboard', '▦', 'all'],
    ['Inventory'], ['inventory', 'Medicines', '💊', 'all'], ['batches', 'Batches', '📦', 'all'], ['expiry', 'Expiry Risk', '⏳', 'all'], ['scan', 'Scan Barcode', '▥', 'all'], ['recalls', 'Recalls', '⚠', 'all'],
    ['Operations'], ['sales', 'Sales', '🧾', 'clin'], ['purchases', 'Purchases', '🚚', 'all'], ['suppliers', 'Suppliers', '🏭', 'all'], ['restock', 'Smart Restock', '↻', 'all'],
    ['Intelligence'], ['analytics', 'Analytics & PTIS', '📈', 'clin'], ['alerts', 'Alerts', '🔔', 'all'], ['assistant', 'AI Assistant', '✦', 'all'], ['reports', 'Reports', '🗎', 'all'],
    ['System'], ['admin', 'Administration', '⚙', 'admin'], ['profile', 'My Profile', '☺', 'all'],
  ];
  const allowed = (tag, role) => tag === 'all' || (tag === 'clin' && ['admin', 'pharmacist'].includes(role)) || (tag === 'admin' && role === 'admin');

  async function init({ page, title, subtitle = '', roles }) {
    if (!localStorage.getItem(TOKEN)) { location.href = 'login.html'; return new Promise(() => { }); }
    try { user = await api('/auth/me'); } catch { return new Promise(() => { }); }
    const app = $('#app'); app.className = 'layout';
    const nav = NAV.map(n => n.length === 1 ? `<div class="sec">${n[0]}</div>` : (allowed(n[3], user.role) ? `<a href="${n[0]}.html" class="${n[0] === page ? 'active' : ''}"><span class="ic">${n[2]}</span>${n[1]}</a>` : '')).join('');
    app.innerHTML = `<aside class="sidebar" id="side"><div class="brand"><i>℞</i>PharmaTrack</div><nav class="nav">${nav}</nav><div class="side-foot">Signed in as<br><b style="color:#fff">${esc(user.full_name)}</b> · ${esc(label(user.role))}</div></aside>
      <div class="main"><header class="topbar"><button class="icon-btn burger" id="burger" aria-label="Menu">☰</button><b>${esc(title)}</b><span class="sp"></span>
      <button class="icon-btn" id="bell" title="Active critical alerts">🔔<span class="badge-dot" id="bellN" hidden></span></button><button class="icon-btn" id="theme" title="Toggle theme">◐</button>
      <div class="user-chip"><div class="avatar">${esc(user.full_name[0] || '?')}</div><span class="nm">${esc(user.full_name)}</span></div><button class="btn sec sm" id="logout">Logout</button></header><main class="content" id="main"></main></div>`;
    $('#burger').onclick = () => $('#side').classList.toggle('open');
    $('#theme').onclick = () => { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = t; localStorage.setItem(THEME, t); window.dispatchEvent(new Event('themechange')); };
    $('#logout').onclick = async () => { try { await api('/auth/logout', { method: 'POST' }); } catch { } localStorage.removeItem(TOKEN); location.href = 'login.html'; };
    $('#bell').onclick = () => location.href = 'alerts.html';
    api('/alerts?severity=critical').then(a => { const n = a.filter(x => x.status === 'active').length; if (n) { $('#bellN').textContent = n; $('#bellN').hidden = false; } }).catch(() => { });
    const main = $('#main');
    if (roles && !roles.includes(user.role)) { main.innerHTML = '<div class="card"><h2>Access denied</h2><p>Your role does not have permission to view this page.</p></div>'; return new Promise(() => { }); }
    main.innerHTML = `<div class="page-head"><div><h1>${esc(title)}</h1>${subtitle ? `<div class="sub">${esc(subtitle)}</div>` : ''}</div><span class="sp"></span><div class="flex" id="head-actions"></div></div><div id="page"></div>`;
    api('/settings/pharmacy').then(s => { if (s.demo_data) main.insertAdjacentHTML('afterbegin', '<div class="banner"><b>DEMO ENVIRONMENT</b> — all data shown is generated sample data, not real pharmacy records.</div>'); }).catch(() => { });
    return $('#page');
  }
  const kpi = (lbl, val, cls = '', note = '') => `<div class="card kpi ${cls}"><span class="lbl">${esc(lbl)}</span><span class="val">${val}</span>${note ? `<span class="note">${esc(note)}</span>` : ''}</div>`;
  return { $, $$, esc, money, num, date, label, pill, today, addDays, api, download, openBlob, toast, guard, modal, confirmBox, formModal, table, chart, PALETTE, init, kpi, get user() { return user; } };
})();
