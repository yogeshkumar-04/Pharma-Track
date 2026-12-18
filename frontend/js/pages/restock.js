PT.init({ page: 'restock', title: 'Smart Restock Analyzer', subtitle: 'Reorder point = avg daily demand × lead time + safety stock' }).then(async pg => {
  const { esc, money, pill } = PT, canApprove = PT.user.role !== 'inventory_staff';
  pg.innerHTML = `<div class="card"><div id="t"></div><div class="note-box">Recommended quantity = target stock − projected stock (on hand + already on order). Medicines whose projected stock is above the reorder point are <b>not</b> recommended, so pending orders never cause duplicate purchases. Suppliers are ranked by price adjusted for their Intelligence Score. Items with “limited” or “none” data quality use conservative fallbacks (3 days’ cover or the medicine’s reorder level).</div></div>`;
  PT.$('#head-actions').innerHTML = `<label class="muted"><input type="checkbox" id="all" style="width:auto"> Show all medicines</label>${canApprove ? '<button class="btn" id="appr">Approve selected → create orders</button>' : ''}`;
  const sel = new Set(); let tbl, rows = [];
  const load = PT.guard(async () => { rows = await PT.api('/restock?show_all=' + PT.$('#all').checked); sel.clear(); tbl.setRows(rows.map(r => ({ ...r, _k: r.medicine_id }))); });
  tbl = PT.table(PT.$('#t'), {
    rows: [], pageSize: 20, searchPlaceholder: 'Search medicine or supplier…', columns: [
      ...(canApprove ? [{ label: '', sort: false, render: r => r.recommended_qty && r.supplier_id ? `<input type="checkbox" data-sel="${r.medicine_id}" ${sel.has(r.medicine_id) ? 'checked' : ''} style="width:auto">` : '' }] : []),
      { key: 'medicine', label: 'Medicine', render: r => `<b>${esc(r.medicine)}</b> <span class="muted">${esc(r.strength)}</span>` }, { key: 'current_stock', label: 'On hand', cls: 'r' }, { key: 'pending_orders', label: 'On order', cls: 'r' },
      { key: 'avg_daily_demand', label: 'Demand/day', cls: 'r' }, { key: 'lead_time_days', label: 'Lead', cls: 'r', render: r => r.lead_time_days + 'd' }, { key: 'safety_stock', label: 'Safety', cls: 'r' }, { key: 'reorder_point', label: 'Reorder pt', cls: 'r' },
      { key: 'recommended_qty', label: 'Order qty', cls: 'r', render: r => r.recommended_qty ? `<b style="color:var(--teal-d)">${r.recommended_qty}</b>` : '—' },
      { key: 'supplier', label: 'Suggested supplier', render: r => r.supplier ? `${esc(r.supplier)}<div class="muted">${money(r.unit_price)}/unit${r.alternatives.length ? ' · alt: ' + esc(r.alternatives.map(a => a.supplier).join(', ')) : ''}</div>` : '<span class="muted">none known</span>' },
      { key: 'estimated_cost', label: 'Est. cost', cls: 'r', render: r => r.estimated_cost == null ? '—' : money(r.estimated_cost) }, { key: 'data_quality', label: 'Data', render: r => pill(r.data_quality === 'sufficient' ? 'ok' : r.data_quality === 'limited' ? 'warn' : 'info', r.data_quality) },
      { key: 'reason', label: 'Reason', sort: false, render: r => `<span class="muted" style="font-size:12px">${esc(r.reason)}</span>` }],
  });
  pg.addEventListener('change', e => { if (e.target.id === 'all') return load(); const c = e.target.closest('[data-sel]'); if (c) c.checked ? sel.add(+c.dataset.sel) : sel.delete(+c.dataset.sel); });
  const ap = PT.$('#appr');
  if (ap) ap.onclick = PT.guard(async () => {
    const items = rows.filter(r => sel.has(r.medicine_id)).map(r => ({ medicine_id: r.medicine_id, supplier_id: r.supplier_id, quantity: r.recommended_qty }));
    if (!items.length) return PT.toast('Select at least one recommendation', 'warn');
    const total = rows.filter(r => sel.has(r.medicine_id)).reduce((s, r) => s + (r.estimated_cost || 0), 0);
    if (!(await PT.confirmBox(`Create approved purchase orders for ${items.length} medicine(s), est. ${money(total)}?`, 'Approve & create'))) return;
    const r = await PT.api('/restock/approve', { method: 'POST', body: { items } });
    PT.toast(`${r.created.length} purchase order(s) created: ${r.created.map(c => c.po_number).join(', ')}`); load();
  });
  load();
});
