PT.init({ page: 'inventory', title: 'Medicine Inventory', subtitle: 'Medicine master data and live stock levels' }).then(async pg => {
  const { esc, pill, num, money } = PT, role = PT.user.role, canArchive = role !== 'inventory_staff';
  let cats = await PT.api('/categories'), tbl;
  pg.innerHTML = `<div class="card"><div id="t"></div></div>`;
  PT.$('#head-actions').innerHTML = `<button class="btn sec" id="exp">⬇ Export CSV</button><button class="btn sec" id="imp">⬆ Import CSV</button><button class="btn sec" id="cat">+ Category</button><button class="btn" id="add">+ Add medicine</button>`;
  const fields = () => [
    { name: 'name', label: 'Medicine name', required: true }, { name: 'generic_name', label: 'Generic name' }, { name: 'brand_name', label: 'Brand name' },
    { name: 'category_id', label: 'Category', type: 'select', options: cats.map(c => ({ v: c.id, l: c.name })) }, { name: 'manufacturer', label: 'Manufacturer' },
    { name: 'dosage_form', label: 'Dosage form', placeholder: 'Tablet, Syrup…' }, { name: 'strength', label: 'Strength', placeholder: '500 mg' }, { name: 'unit', label: 'Unit of measure', value: 'unit' },
    { name: 'barcode', label: 'Barcode', help: 'Scan or type; must be unique' }, { name: 'min_stock', label: 'Minimum stock level', type: 'number', min: 0, value: 0 },
    { name: 'reorder_level', label: 'Reorder level', type: 'number', min: 0, value: 0 }, { name: 'description', label: 'Description', type: 'textarea' }];
  async function load() {
    const q = new URLSearchParams({ category_id: PT.$('#fc')?.value || '', status: PT.$('#fs')?.value || '', archived: PT.$('#fa')?.value || 'false' });
    [...q.keys()].forEach(k => !q.get(k) && q.delete(k));
    const rows = await PT.api('/medicines?' + q);
    tbl.setRows(rows);
  }
  const filters = `<select id="fc"><option value="">All categories</option>${cats.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join('')}</select>
    <select id="fs"><option value="">Any stock status</option><option value="ok">In stock</option><option value="low">Low</option><option value="out">Out of stock</option></select>
    <select id="fa"><option value="false">Active</option><option value="true">Archived</option></select>`;
  tbl = PT.table(PT.$('#t'), {
    extra: filters, searchPlaceholder: 'Search name, generic, brand, barcode…', rows: [], onAction: PT.guard(async (act, r) => {
      if (act === 'view') return view(r.id);
      if (act === 'edit') return edit(r);
      if (act === 'arch') { if (await PT.confirmBox(`${r.is_archived ? 'Restore' : 'Archive'} ${r.name}?`)) { await PT.api(`/medicines/${r.id}${r.is_archived ? '?restore=true' : ''}`, { method: 'DELETE' }); PT.toast('Done'); load(); } }
    }),
    columns: [{ key: 'code', label: 'ID' }, { key: 'name', label: 'Medicine', render: r => `<b>${esc(r.name)}</b><div class="muted">${esc(r.generic_name)} ${esc(r.strength)}</div>` }, { key: 'category', label: 'Category' },
      { key: 'dosage_form', label: 'Form' }, { key: 'sellable_stock', label: 'Sellable', cls: 'r', render: r => num(r.sellable_stock) }, { key: 'total_stock', label: 'On hand', cls: 'r', render: r => num(r.total_stock) + (r.expired_stock || r.recalled_stock ? ` <span class="muted" title="Expired/recalled units are excluded from sellable stock">(${r.expired_stock + r.recalled_stock} blocked)</span>` : '') },
      { key: 'min_stock', label: 'Min', cls: 'r' }, { key: 'stock_status', label: 'Status', render: r => pill(r.stock_status, { ok: 'In stock', low: 'Low', out: 'Out' }[r.stock_status]) },
      { key: 'nearest_expiry', label: 'Next expiry', render: r => PT.date(r.nearest_expiry) },
      { label: '', sort: false, render: r => `<button class="btn sec sm" data-act="view">View</button> <button class="btn sec sm" data-act="edit">Edit</button>${canArchive ? ` <button class="btn sec sm" data-act="arch">${r.is_archived ? 'Restore' : 'Archive'}</button>` : ''}` }],
  });
  pg.addEventListener('change', e => e.target.closest('#fc,#fs,#fa') && PT.guard(load)());
  const form = (title, values, url, method) => PT.formModal({ title, fields: fields(), values, wide: true, onSubmit: async v => { await PT.api(url, { method, body: v }); PT.toast('Medicine saved'); load(); } });
  const edit = r => form('Edit medicine', r, `/medicines/${r.id}`, 'PUT');
  PT.$('#add').onclick = () => form('Add medicine', {}, '/medicines', 'POST');
  PT.$('#exp').onclick = PT.guard(() => PT.download('/medicines/export', 'medicines.csv'));
  PT.$('#cat').onclick = () => PT.formModal({ title: 'New category', fields: [{ name: 'name', label: 'Category name', required: true }], onSubmit: async v => { await PT.api('/categories', { method: 'POST', body: v }); PT.toast('Category added'); location.reload(); } });
  PT.$('#imp').onclick = () => {
    const m = PT.modal({ title: 'Import medicines (CSV)', body: `<p class="muted">Header row required. Columns: <code>name, generic_name, brand_name, category, manufacturer, dosage_form, strength, unit, barcode, description, min_stock, reorder_level</code>. Duplicates are skipped.</p><input type="file" accept=".csv" id="file"><div id="res" class="mt"></div>`, footer: `<button class="btn sec" data-close>Close</button><button class="btn" id="go">Import</button>` });
    PT.$('#go', m.el).onclick = PT.guard(async () => {
      const f = PT.$('#file', m.el).files[0]; if (!f) return PT.toast('Choose a CSV file', 'warn');
      const fd = new FormData(); fd.append('file', f); const r = await PT.api('/medicines/import', { method: 'POST', form: fd });
      PT.$('#res', m.el).innerHTML = `<div class="banner" style="margin:0">Created <b>${r.created}</b> · skipped duplicates <b>${r.skipped_duplicates}</b> · errors <b>${r.errors.length}</b></div>${r.errors.map(e => `<div class="err mt">Line ${e.line}: ${esc(e.error)}</div>`).join('')}`; load();
    });
  };
  async function view(id) {
    const m = await PT.api('/medicines/' + id);
    PT.modal({ title: `${m.name} ${m.strength}`, wide: true, body: `<div class="grid g3"><div><label>Generic</label>${esc(m.generic_name) || '—'}</div><div><label>Manufacturer</label>${esc(m.manufacturer) || '—'}</div><div><label>Barcode</label>${esc(m.barcode) || '—'}</div>
      <div><label>Sellable / on hand</label>${m.sellable_stock} / ${m.total_stock}</div><div><label>Min / reorder level</label>${m.min_stock} / ${m.reorder_level}</div><div><label>Status</label>${pill(m.stock_status)}</div></div>
      <h3 class="mt">Batches</h3><div class="tbl-wrap mt"><table><thead><tr><th>Batch</th><th>Expiry</th><th>Class</th><th class="r">Qty</th><th class="r">Buy</th><th class="r">Sell</th></tr></thead><tbody>${m.batches.map(b => `<tr><td>${esc(b.batch_number)}</td><td>${b.expiry_date}</td><td>${pill(b.status === 'recalled' ? 'recalled' : b.expiry_class)}</td><td class="r">${b.available_qty}</td><td class="r">${money(b.purchase_price)}</td><td class="r">${money(b.selling_price)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No batches</td></tr>'}</tbody></table></div>` });
  }
  PT.guard(load)();
});
