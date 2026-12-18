PT.init({ page: 'admin', title: 'Administration', subtitle: 'Users, settings, audit trail, backups', roles: ['admin'] }).then(async pg => {
  const { esc, pill } = PT;
  pg.innerHTML = `<div class="tabs">${['users:Users', 'settings:Settings & Rules', 'audit:Audit log', 'backup:Backups & Branches'].map((t, i) => `<button class="tab ${i ? '' : 'active'}" data-t="${t.split(':')[0]}">${t.split(':')[1]}</button>`).join('')}</div><div id="body"></div>`;
  const body = PT.$('#body'), tabs = { users, settings, audit, backup };
  pg.addEventListener('click', e => { const t = e.target.closest('.tab'); if (!t) return; PT.$$('.tab', pg).forEach(x => x.classList.toggle('active', x === t)); PT.guard(tabs[t.dataset.t])(); });
  const roleOpts = [{ v: 'admin', l: 'Admin' }, { v: 'pharmacist', l: 'Pharmacist' }, { v: 'inventory_staff', l: 'Inventory Staff' }];
  async function users() {
    body.innerHTML = '<div class="card"><div id="t"></div></div>'; PT.$('#head-actions').innerHTML = '<button class="btn" id="nu">+ New user</button>';
    const rows = await PT.api('/users');
    const reload = () => users();
    PT.table(PT.$('#t'), { rows, columns: [{ key: 'username', label: 'Username' }, { key: 'full_name', label: 'Name' }, { key: 'email', label: 'Email' }, { key: 'role', label: 'Role', render: u => pill('info', PT.label(u.role)) }, { key: 'is_active', label: 'Status', render: u => pill(u.is_active ? 'active' : 'cancelled', u.is_active ? 'Active' : 'Disabled') }, { key: 'last_login', label: 'Last login', render: u => u.last_login ? u.last_login.replace('T', ' ').slice(0, 16) : 'never' }, { label: '', sort: false, render: () => '<button class="btn sec sm" data-act="e">Edit</button>' }],
      onAction: (a, u) => PT.formModal({ title: 'Edit user ' + u.username, values: u, fields: [{ name: 'full_name', label: 'Full name', required: true }, { name: 'email', label: 'Email', type: 'email', required: true }, { name: 'role', label: 'Role', type: 'select', required: true, options: roleOpts }, { name: 'is_active', label: 'Account active', type: 'checkbox' }, { name: 'new_password', label: 'Reset password', type: 'password', help: 'Leave blank to keep. Min 8 chars with letters and digits.' }], onSubmit: async v => { if (!v.new_password) delete v.new_password; await PT.api('/users/' + u.id, { method: 'PUT', body: v }); PT.toast('User updated'); reload(); } }) });
    PT.$('#nu').onclick = () => PT.formModal({ title: 'New user', fields: [{ name: 'username', label: 'Username', required: true }, { name: 'full_name', label: 'Full name', required: true }, { name: 'email', label: 'Email', type: 'email', required: true }, { name: 'role', label: 'Role', type: 'select', required: true, value: 'pharmacist', options: roleOpts }, { name: 'password', label: 'Initial password', type: 'password', required: true, help: '8–64 chars, letters + digits' }], onSubmit: async v => { await PT.api('/users', { method: 'POST', body: v }); PT.toast('User created'); reload(); } });
  }
  async function settings() {
    PT.$('#head-actions').innerHTML = '';
    const [rules, sw, pw, pp, sales, rs] = await Promise.all(['rules', 'supplier_score_weights', 'ptis_weights', 'ptis_params', 'sales', 'restock'].map(k => PT.api('/settings/' + k)));
    const row = (obj, pre) => Object.entries(obj).filter(([, v]) => typeof v !== 'object').map(([k, v]) => `<div><label>${PT.label(k)}</label>${typeof v === 'boolean' ? `<input type="checkbox" data-k="${pre}.${k}" ${v ? 'checked' : ''} style="width:auto">` : `<input type="number" step="any" data-k="${pre}.${k}" value="${v}">`}</div>`).join('');
    body.innerHTML = `<div class="grid g2">
      <div class="card"><h2>Alert rules (JSON rule engine)</h2><h3>Expiry thresholds (days)</h3><div class="form-grid mt">${row(rules.expiry_rules, 'rules.expiry_rules')}</div><h3 class="mt">Stock</h3><div class="form-grid mt">${row(rules.stock_rules, 'rules.stock_rules')}</div><h3 class="mt">Suppliers / recalls</h3><div class="form-grid mt">${row(rules.supplier_rules, 'rules.supplier_rules')}${row(rules.recall_rules, 'rules.recall_rules')}</div><h3 class="mt">Unusual movement</h3><div class="form-grid mt">${row(rules.movement_rules, 'rules.movement_rules')}</div></div>
      <div class="grid" style="align-content:start"><div class="card"><h2>Supplier Intelligence Score weights</h2><div class="form-grid">${row(sw, 'supplier_score_weights')}</div></div><div class="card"><h2>PTIS weights</h2><div class="form-grid">${row(pw, 'ptis_weights')}</div><h3 class="mt">PTIS parameters</h3><div class="form-grid mt">${row(pp, 'ptis_params')}</div></div>
      <div class="card"><h2>Sales & restock</h2><div class="form-grid">${row(sales, 'sales')}${row(rs, 'restock')}</div></div></div></div><button class="btn mt" id="save">Save all settings</button> <span class="muted">Weights are re-normalised automatically; changes take effect immediately.</span>`;
    PT.$('#save').onclick = PT.guard(async () => {
      const out = {}; PT.$$('[data-k]', body).forEach(i => { const p = i.dataset.k.split('.'), top = p[0]; let o = out[top] ??= {}; p.slice(1, -1).forEach(s => o = o[s] ??= {}); o[p.at(-1)] = i.type === 'checkbox' ? i.checked : +i.value; });
      for (const [k, v] of Object.entries(out)) await PT.api('/settings/' + k, { method: 'PUT', body: { value: v } });
      PT.toast('Settings saved — re-run rules from the Alerts page to apply new thresholds');
    });
  }
  async function audit() {
    PT.$('#head-actions').innerHTML = ''; body.innerHTML = '<div class="card"><div id="t"></div></div>';
    PT.table(PT.$('#t'), { rows: await PT.api('/audit-logs?limit=500'), pageSize: 20, searchPlaceholder: 'Search audit log…', columns: [{ key: 'at', label: 'When', render: a => a.at.replace('T', ' ') }, { key: 'user', label: 'User', render: a => a.user || 'system' }, { key: 'action', label: 'Action' }, { key: 'entity', label: 'Entity', render: a => `${esc(a.entity)}${a.entity_id ? ' #' + a.entity_id : ''}` }, { key: 'details', label: 'Details', render: a => `<span class="muted" style="font-size:12px">${esc((a.details || '').slice(0, 140))}</span>` }, { key: 'ip', label: 'IP' }] });
  }
  async function backup() {
    PT.$('#head-actions').innerHTML = '<button class="btn" id="bk">Create backup now</button>';
    const [b, br] = await Promise.all([PT.api('/backups'), PT.api('/branches')]);
    body.innerHTML = `<div class="grid g2"><div class="card"><h2>Database backups</h2><p class="muted">A daily backup also runs automatically (SQLite). Files are stored in the server's backup folder.</p><ul class="list">${b.map(x => `<li>${esc(x.name)}<span style="flex:1"></span><span class="muted">${x.size_kb} KB</span></li>`).join('') || '<li class="muted">No backups yet</li>'}</ul></div>
      <div class="card"><h2>Branches</h2><ul class="list">${br.map(x => `<li><b>${esc(x.code)}</b> ${esc(x.name)}</li>`).join('')}</ul><button class="btn sec sm mt" id="nb">+ Add branch</button><p class="muted mt">The data model is multi-branch ready (branch_id on batches, sales, purchases, alerts).</p></div></div>`;
    PT.$('#bk').onclick = PT.guard(async () => { const r = await PT.api('/backups', { method: 'POST' }); PT.toast('Backup created: ' + r.file); backup(); });
    PT.$('#nb').onclick = () => PT.formModal({ title: 'New branch', fields: [{ name: 'name', label: 'Name', required: true }, { name: 'code', label: 'Code', required: true }, { name: 'address', label: 'Address' }], onSubmit: async v => { await PT.api('/branches', { method: 'POST', body: v }); PT.toast('Branch added'); backup(); } });
  }
  users();
});
