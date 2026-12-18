PT.init({ page: 'suppliers', title: 'Supplier Intelligence', subtitle: 'Transparent, configurable supplier scoring' }).then(async pg => {
  const { esc, pill, money } = PT, role = PT.user.role;
  const meds = await PT.api('/medicines');
  pg.innerHTML = `<div class="grid g-2-1"><div class="card"><h2>Suppliers</h2><div id="t"></div></div><div class="card"><h2>Score comparison</h2><div class="chart-box tall"><canvas id="c1"></canvas></div><div id="w" class="muted" style="font-size:12px"></div></div></div>
  <div class="card mt"><h2>Price comparison by medicine</h2><div class="toolbar"><select id="pm"><option value="">Select a medicine…</option>${meds.map(m => `<option value="${m.id}">${esc(m.name)} ${esc(m.strength)}</option>`).join('')}</select></div><div id="pc"></div></div>`;
  PT.$('#head-actions').innerHTML = `<button class="btn" id="add">+ Add supplier</button>`;
  const F = [{ name: 'name', label: 'Supplier name', required: true }, { name: 'contact_person', label: 'Contact person' }, { name: 'phone', label: 'Phone' }, { name: 'email', label: 'Email', type: 'email' },
    { name: 'address', label: 'Address', full: true }, { name: 'gstin', label: 'GSTIN', help: '15 characters, where applicable' }, { name: 'categories', label: 'Medicine categories supplied' }, { name: 'payment_terms', label: 'Payment terms', placeholder: 'Net 30' },
    ...(role !== 'inventory_staff' ? [{ name: 'rating', label: 'Manual rating (1–5)', type: 'number', min: 1, max: 5, step: '0.5' }] : [])];
  let tbl;
  const load = PT.guard(async () => {
    const [rows, cmp] = await Promise.all([PT.api('/suppliers?include_inactive=true'), PT.api('/suppliers/comparison')]);
    tbl.setRows(rows); const sc = cmp.suppliers.filter(s => s.score != null);
    PT.$('#w').innerHTML = 'Weights: ' + Object.entries(cmp.weights).map(([k, v]) => `${k} ${Math.round(v * 100)}%`).join(' · ') + '. Components without data are excluded and weights re-normalised.';
    const draw = () => PT.chart('c1', { type: 'radar', data: { labels: ['Punctuality', 'Price', 'Accuracy', 'Quality & docs', 'Reliability'], datasets: sc.map((s, i) => ({ label: s.supplier, data: ['punctuality', 'price', 'accuracy', 'quality', 'reliability'].map(k => s.components[k] ?? 0), borderColor: PT.PALETTE[i], backgroundColor: PT.PALETTE[i] + '22' })) }, options: { scales: { r: { min: 0, max: 100 } }, plugins: { legend: { display: true, position: 'bottom' } } } });
    draw(); window.addEventListener('themechange', draw);
  });
  tbl = PT.table(PT.$('#t'), {
    rows: [], searchPlaceholder: 'Search suppliers…', columns: [{ key: 'name', label: 'Supplier', render: s => `<b>${esc(s.name)}</b><div class="muted">${esc(s.contact_person)} ${esc(s.phone)}</div>` },
      { key: 'score', label: 'Score', render: s => s.score == null ? '<span class="muted">No data</span>' : `<div class="flex"><b>${s.score}</b><div class="bar" style="width:70px"><i style="width:${s.score}%"></i></div></div>` }, { key: 'confidence', label: 'Confidence', render: s => s.confidence },
      { key: 'payment_terms', label: 'Terms' }, { key: 'rating', label: 'Rating', render: s => s.rating ?? '—' }, { key: 'is_active', label: 'Status', render: s => pill(s.is_active ? 'active' : 'cancelled', s.is_active ? 'Active' : 'Inactive') },
      { label: '', sort: false, render: () => '<button class="btn sec sm" data-act="view">Details</button> <button class="btn sec sm" data-act="edit">Edit</button>' }],
    onAction: PT.guard(async (act, s) => {
      if (act === 'edit') return PT.formModal({ title: 'Edit supplier', fields: [...F, { name: 'is_active', label: 'Active', type: 'checkbox' }], values: s, wide: true, onSubmit: async v => { await PT.api('/suppliers/' + s.id, { method: 'PUT', body: { ...v, rating: v.rating || null } }); PT.toast('Saved'); load(); } });
      const d = await PT.api('/suppliers/' + s.id), c = d.score.components;
      const m = PT.modal({
        title: d.name, wide: true, body: `<div class="grid g2"><div><h3>Score breakdown (${d.score.score ?? 'n/a'}/100)</h3>${['punctuality', 'price', 'accuracy', 'quality', 'reliability'].map(k => `<div class="mt"><div class="flex"><span style="width:170px">${PT.label(k)}</span><b>${c[k] ?? '—'}</b></div><div class="bar"><i style="width:${c[k] || 0}%"></i></div></div>`).join('')}<p class="muted">${d.score.receipts} receipts · ${d.score.late_open_orders} overdue open orders</p></div>
        <div><h3>Catalogue prices</h3><div class="tbl-wrap mt"><table><thead><tr><th>Medicine</th><th class="r">Price</th><th class="r">Lead</th></tr></thead><tbody>${d.medicines.map(x => `<tr><td>${esc(x.medicine)}</td><td class="r">${money(x.unit_price)}</td><td class="r">${x.lead_time_days}d</td></tr>`).join('') || '<tr><td colspan="3" class="empty">None</td></tr>'}</tbody></table></div><button class="btn sec sm mt" id="addp">+ Set price</button></div></div>
        <h3 class="mt">Order history</h3><div class="tbl-wrap mt"><table><thead><tr><th>PO</th><th>Status</th><th>Ordered</th><th>Expected</th><th class="r">Total</th></tr></thead><tbody>${d.orders.map(o => `<tr><td>${esc(o.po_number)}</td><td>${pill(o.status)}${o.overdue ? ' ' + pill('critical', 'Overdue') : ''}</td><td>${o.order_date}</td><td>${PT.date(o.expected_date)}</td><td class="r">${money(o.total)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No orders</td></tr>'}</tbody></table></div>
        <h3 class="mt">Deliveries</h3><div class="tbl-wrap mt"><table><thead><tr><th>Invoice</th><th>Received</th><th>On time</th><th class="r">Total</th></tr></thead><tbody>${d.receipts.map(r => `<tr><td>${esc(r.invoice) || '—'}</td><td>${r.received_date}</td><td>${r.on_time == null ? '—' : pill(r.on_time ? 'ok' : 'critical', r.on_time ? 'Yes' : 'Late')}</td><td class="r">${money(r.total)}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">No deliveries</td></tr>'}</tbody></table></div>`
      });
      PT.$('#addp', m.el).onclick = () => PT.formModal({ title: 'Supplier price', fields: [{ name: 'medicine_id', label: 'Medicine', type: 'select', required: true, options: meds.map(x => ({ v: x.id, l: `${x.name} ${x.strength}` })) }, { name: 'unit_price', label: 'Unit price', type: 'number', step: '0.01', required: true }, { name: 'lead_time_days', label: 'Lead time (days)', type: 'number', value: 7, min: 0 }], onSubmit: async v => { await PT.api(`/suppliers/${s.id}/medicines`, { method: 'POST', body: v }); PT.toast('Saved'); m.close(); } });
    }),
  });
  PT.$('#add').onclick = () => PT.formModal({ title: 'Add supplier', fields: F, wide: true, onSubmit: async v => { await PT.api('/suppliers', { method: 'POST', body: { ...v, rating: v.rating || null } }); PT.toast('Supplier added'); load(); } });
  pg.addEventListener('change', PT.guard(async e => {
    if (e.target.id !== 'pm') return; const id = e.target.value; if (!id) return PT.$('#pc').innerHTML = '';
    const r = await PT.api('/suppliers/price-comparison?medicine_id=' + id);
    PT.$('#pc').innerHTML = `<div class="tbl-wrap"><table><thead><tr><th>Supplier</th><th class="r">Catalogue price</th><th class="r">Last paid</th><th>Last purchase</th><th class="r">Lead time</th></tr></thead><tbody>${r.map((x, i) => `<tr><td>${esc(x.supplier)} ${i === 0 && x.unit_price != null ? pill('ok', 'Lowest') : ''}</td><td class="r">${x.unit_price == null ? '—' : money(x.unit_price)}</td><td class="r">${x.last_paid == null ? '—' : money(x.last_paid)}</td><td>${PT.date(x.last_date)}</td><td class="r">${x.lead_time_days ?? '—'}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No price data yet</td></tr>'}</tbody></table></div>`;
  }));
  load();
});
