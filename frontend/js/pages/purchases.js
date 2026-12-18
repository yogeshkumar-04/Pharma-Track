PT.init({ page: 'purchases', title: 'Purchase Orders', subtitle: 'Stock increases only when goods are received' }).then(async pg => {
  const { esc, pill, money } = PT, clin = PT.user.role !== 'inventory_staff';
  const [sups, meds] = await Promise.all([PT.api('/suppliers'), PT.api('/medicines')]);
  pg.innerHTML = `<div class="card"><div id="t"></div></div>`; PT.$('#head-actions').innerHTML = `<button class="btn" id="new">+ New purchase order</button>`;
  let tbl;
  const load = PT.guard(async () => tbl.setRows(await PT.api('/purchase-orders?status=' + PT.$('#fs').value)));
  tbl = PT.table(PT.$('#t'), {
    rows: [], searchPlaceholder: 'Search PO number or supplier…', extra: `<select id="fs"><option value="">All statuses</option>${['draft', 'pending_approval', 'ordered', 'partially_received', 'received', 'cancelled'].map(s => `<option value="${s}">${PT.label(s)}</option>`).join('')}</select>`,
    columns: [{ key: 'po_number', label: 'PO #' }, { key: 'supplier', label: 'Supplier' }, { key: 'status', label: 'Status', render: p => pill(p.status) + (p.overdue ? ' ' + pill('critical', 'Overdue') : '') + (p.source === 'restock' ? ' <span class="muted">(restock)</span>' : '') },
      { key: 'order_date', label: 'Ordered' }, { key: 'expected_date', label: 'Expected', render: p => PT.date(p.expected_date) }, { key: 'total_cost', label: 'Total', cls: 'r', render: p => money(p.total_cost) }, { label: '', sort: false, render: () => '<button class="btn sec sm" data-act="open">Open</button>' }],
    onAction: (a, p) => openPO(p.id),
  });
  pg.addEventListener('change', e => e.target.id === 'fs' && load());
  async function openPO(id) {
    const po = await PT.api('/purchase-orders/' + id);
    const btns = [];
    if (po.status === 'draft') btns.push(['submit', 'Submit for approval', '']);
    if (po.status === 'pending_approval' && clin) btns.push(['approve', 'Approve & place order', '']);
    if (['draft', 'pending_approval', 'ordered'].includes(po.status) && clin) btns.push(['cancel', 'Cancel order', 'danger']);
    if (['ordered', 'partially_received'].includes(po.status)) btns.push(['receive', 'Receive goods', '']);
    const m = PT.modal({
      title: po.po_number, wide: true, footer: `<button class="btn sec" data-close>Close</button>${btns.map(b => `<button class="btn ${b[2]}" data-a="${b[0]}">${b[1]}</button>`).join('')}`,
      body: `<div class="flex"><div><label>Supplier</label>${esc(po.supplier)}</div><div><label>Status</label>${pill(po.status)}</div><div><label>Expected</label>${PT.date(po.expected_date)}</div><div><label>Total</label><b>${money(po.total_cost)}</b></div></div>
      <div class="tbl-wrap mt"><table><thead><tr><th>Medicine</th><th class="r">Ordered</th><th class="r">Received</th><th class="r">Unit price</th><th class="r">Line</th></tr></thead><tbody>${po.items.map(i => `<tr><td>${esc(i.medicine)} ${esc(i.strength)}</td><td class="r">${i.quantity}</td><td class="r">${i.received_qty}</td><td class="r">${money(i.unit_price)}</td><td class="r">${money(i.quantity * i.unit_price)}</td></tr>`).join('')}</tbody></table></div>${po.notes ? `<p class="muted">${esc(po.notes)}</p>` : ''}`,
    });
    m.el.addEventListener('click', PT.guard(async e => {
      const b = e.target.closest('[data-a]'); if (!b) return; const a = b.dataset.a;
      if (a === 'receive') { m.close(); return receive(po); }
      if (a === 'cancel' && !(await PT.confirmBox('Cancel this purchase order?', 'Cancel order', true))) return;
      await PT.api(`/purchase-orders/${id}/${a}`, { method: 'POST' }); PT.toast('Updated'); m.close(); load();
    }));
  }
  function receive(po) {
    const open = po.items.filter(i => i.received_qty < i.quantity);
    const body = document.createElement('div');
    body.innerHTML = `<div class="err" hidden></div><div class="form-grid"><div><label>Supplier invoice no.</label><input id="inv"></div><div><label>Received date</label><input type="date" id="rd" value="${PT.today()}" max="${PT.today()}"></div>
      <div class="full"><label><input type="checkbox" id="doc" checked style="width:auto"> Documentation complete (invoice, batch certificate)</label></div></div>
      ${open.map(i => `<div class="card mt" data-i="${i.id}"><b>${esc(i.medicine)} ${esc(i.strength)}</b> <span class="muted">— outstanding ${i.quantity - i.received_qty}</span><div class="form-grid mt">
        <div><label>Accepted qty</label><input type="number" min="0" max="${i.quantity - i.received_qty}" value="${i.quantity - i.received_qty}" data-f="q"></div><div><label>Rejected (damaged/wrong)</label><input type="number" min="0" value="0" data-f="r"></div>
        <div><label>Batch number *</label><input data-f="b"></div><div><label>Selling price / unit *</label><input type="number" step="0.01" min="0" data-f="s"></div>
        <div><label>Mfg date</label><input type="date" data-f="m"></div><div><label>Expiry date *</label><input type="date" data-f="e" min="${PT.addDays(1)}"></div></div></div>`).join('')}`;
    const m = PT.modal({ title: 'Receive goods — ' + po.po_number, wide: true, body, footer: '<button class="btn sec" data-close>Cancel</button><button class="btn" id="ok">Confirm receipt</button>' });
    PT.$('#ok', m.el).onclick = async () => {
      const items = PT.$$('[data-i]', body).map(c => { const g = f => PT.$(`[data-f=${f}]`, c).value; return { po_item_id: +c.dataset.i, quantity: +g('q') || 0, rejected_quantity: +g('r') || 0, batch_number: g('b'), mfg_date: g('m') || null, expiry_date: g('e'), selling_price: +g('s') || 0 }; }).filter(i => i.quantity + i.rejected_quantity > 0);
      const err = PT.$('.err', body); err.hidden = true;
      try { await PT.api(`/purchase-orders/${po.id}/receive`, { method: 'POST', body: { invoice_number: PT.$('#inv', body).value, received_date: PT.$('#rd', body).value, documentation_complete: PT.$('#doc', body).checked, items } }); PT.toast('Goods received — stock updated'); m.close(); load(); }
      catch (e) { err.textContent = e.message; err.hidden = false; }
    };
  }
  PT.$('#new').onclick = () => {
    const body = document.createElement('div'); let n = 0;
    body.innerHTML = `<div class="err" hidden></div><div class="form-grid"><div><label>Supplier *</label><select id="sup">${sups.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></div><div><label>Expected delivery</label><input type="date" id="exp" value="${PT.addDays(7)}"></div><div class="full"><label>Notes</label><input id="nt"></div></div>
      <h3 class="mt">Items</h3><div id="rows"></div><button class="btn sec sm mt" id="addrow">+ Add medicine</button><p class="right cart-total">Total: <span id="tot">₹0.00</span></p>`;
    const rows = PT.$('#rows', body);
    const calc = () => PT.$('#tot', body).textContent = money(PT.$$('.irow', rows).reduce((s, r) => s + (+PT.$('[data-q]', r).value || 0) * (+PT.$('[data-p]', r).value || 0), 0));
    const add = () => { const r = document.createElement('div'); r.className = 'irow form-grid mt'; r.style.gridTemplateColumns = '3fr 1fr 1fr auto';
      r.innerHTML = `<select data-m>${meds.map(x => `<option value="${x.id}">${esc(x.name)} ${esc(x.strength)}</option>`).join('')}</select><input type="number" min="1" placeholder="Qty" data-q><input type="number" min="0" step="0.01" placeholder="Unit price" data-p><button class="btn sec sm" data-x>✕</button>`; rows.appendChild(r); };
    add(); body.addEventListener('input', calc); body.addEventListener('click', e => { if (e.target.id === 'addrow') add(); if (e.target.dataset.x !== undefined) { e.target.closest('.irow').remove(); calc(); } });
    const m = PT.modal({ title: 'New purchase order', wide: true, body, footer: '<button class="btn sec" data-close>Cancel</button><button class="btn" id="ok">Create draft</button>' });
    PT.$('#ok', m.el).onclick = async () => {
      const items = PT.$$('.irow', rows).map(r => ({ medicine_id: +PT.$('[data-m]', r).value, quantity: +PT.$('[data-q]', r).value, unit_price: +PT.$('[data-p]', r).value }));
      const err = PT.$('.err', body); err.hidden = true;
      try { await PT.api('/purchase-orders', { method: 'POST', body: { supplier_id: +PT.$('#sup', body).value, expected_date: PT.$('#exp', body).value || null, notes: PT.$('#nt', body).value, items } }); PT.toast('Purchase order created'); m.close(); load(); }
      catch (e) { err.textContent = e.message; err.hidden = false; }
    };
  };
  load();
});
