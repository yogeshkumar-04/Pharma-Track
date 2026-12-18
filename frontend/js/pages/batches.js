PT.init({ page: 'batches', title: 'Batches & Expiry', subtitle: 'Batch-level stock with FEFO ordering' }).then(async pg => {
  const { esc, pill, money } = PT, role = PT.user.role, clin = role !== 'inventory_staff';
  const [meds, sups] = await Promise.all([PT.api('/medicines'), PT.api('/suppliers')]);
  pg.innerHTML = `<div class="card"><div id="t"></div></div>`;
  PT.$('#head-actions').innerHTML = `<button class="btn" id="add">+ Add batch</button>`;
  let tbl;
  const load = PT.guard(async () => tbl.setRows(await PT.api('/batches?' + new URLSearchParams({ expiry_class: PT.$('#fx').value, in_stock_only: PT.$('#fi').checked })).then(r => r.map(b => ({ ...b, _s: `${b.medicine} ${b.batch_number} ${b.supplier || ''}` })))));
  tbl = PT.table(PT.$('#t'), {
    searchPlaceholder: 'Search medicine, batch, supplier…', rows: [], extra: `<select id="fx"><option value="">All expiry classes</option>${['expired', 'critical', 'warning', 'upcoming', 'safe', 'recalled'].map(c => `<option value="${c}">${PT.label(c)}</option>`).join('')}</select><label style="margin:0"><input type="checkbox" id="fi" checked style="width:auto"> In stock only</label>`,
    columns: [{ key: 'medicine', label: 'Medicine', render: b => `<b>${esc(b.medicine)}</b> <span class="muted">${esc(b.strength)}</span>` }, { key: 'batch_number', label: 'Batch' }, { key: 'supplier', label: 'Supplier' },
      { key: 'expiry_date', label: 'Expiry' }, { key: 'days_to_expiry', label: 'Days left', cls: 'r' }, { key: 'expiry_class', label: 'Status', render: b => pill(b.status === 'recalled' ? 'recalled' : b.expiry_class) },
      { key: 'available_qty', label: 'Available', cls: 'r', render: b => `${b.available_qty} <span class="muted">/ ${b.initial_qty}</span>` }, { key: 'purchase_price', label: 'Buy', cls: 'r', render: b => money(b.purchase_price) }, { key: 'selling_price', label: 'Sell', cls: 'r', render: b => money(b.selling_price) },
      { label: '', sort: false, render: b => `<button class="btn sec sm" data-act="hist">History</button> <button class="btn sec sm" data-act="adj">Adjust</button>${clin && (b.expiry_class === 'expired' || b.status === 'recalled') && b.available_qty ? ' <button class="btn danger sm" data-act="wo">Write-off</button>' : ''}` }],
    onAction: PT.guard(async (act, b) => {
      if (act === 'hist') { const d = await PT.api('/batches/' + b.id); PT.modal({ title: `Batch ${b.batch_number} history`, wide: true, body: `<img src="" id="qr" alt="" style="float:right;width:110px;display:none"><div class="tbl-wrap"><table><thead><tr><th>When</th><th>Type</th><th class="r">Qty</th><th>Reason</th></tr></thead><tbody>${d.history.map(h => `<tr><td>${h.at.replace('T', ' ')}</td><td>${PT.label(h.type)}</td><td class="r">${h.quantity > 0 ? '+' : ''}${h.quantity}</td><td>${esc(h.reason)}</td></tr>`).join('')}</tbody></table></div>` }); }
      if (act === 'adj') PT.formModal({ title: `Adjust stock — ${b.medicine} / ${b.batch_number}`, intro: `Current available: <b>${b.available_qty}</b>. Every adjustment is audited and requires a reason.`, fields: [{ name: 'delta', label: 'Change (+ add / − remove)', type: 'number', required: true }, { name: 'reason', label: 'Reason', required: true, type: 'textarea' }], onSubmit: async v => { await PT.api(`/batches/${b.id}/adjust`, { method: 'POST', body: v }); PT.toast('Stock adjusted'); load(); } });
      if (act === 'wo') PT.formModal({ title: 'Write off stock', intro: `Removes all ${b.available_qty} units of this ${b.status === 'recalled' ? 'recalled' : 'expired'} batch (loss ${money(b.available_qty * b.purchase_price)} at cost). Dispose of it according to regulations.`, fields: [{ name: 'reason', label: 'Reason / disposal reference', required: true }], submit: 'Write off', onSubmit: async v => { await PT.api(`/batches/${b.id}/write-off`, { method: 'POST', body: v }); PT.toast('Written off'); load(); } });
    }),
  });
  pg.addEventListener('change', e => e.target.closest('#fx,#fi') && load());
  PT.$('#add').onclick = () => openAdd();
  window.openAdd = openAdd;
  function openAdd(pre = {}) {
    PT.formModal({
      title: 'Add batch', wide: true, values: pre, intro: 'Use Purchases → Receive for supplier deliveries. Manual entry is for opening stock and barcode intake.',
      fields: [{ name: 'medicine_id', label: 'Medicine', type: 'select', required: true, options: meds.map(m => ({ v: m.id, l: `${m.name} ${m.strength}` })) }, { name: 'batch_number', label: 'Batch number', required: true },
        { name: 'supplier_id', label: 'Supplier', type: 'select', options: sups.map(s => ({ v: s.id, l: s.name })) }, { name: 'quantity', label: 'Quantity received', type: 'number', min: 1, required: true },
        { name: 'mfg_date', label: 'Manufacturing date', type: 'date' }, { name: 'expiry_date', label: 'Expiry date', type: 'date', required: true },
        { name: 'purchase_price', label: 'Purchase price / unit', type: 'number', step: '0.01', min: 0, required: true }, { name: 'selling_price', label: 'Selling price / unit', type: 'number', step: '0.01', min: 0, required: true },
        { name: 'received_date', label: 'Received date', type: 'date', value: PT.today() }],
      onSubmit: async v => { await PT.api('/batches', { method: 'POST', body: v }); PT.toast('Batch added'); load(); },
    });
  }
  load();
});
