PT.init({ page: 'sales', title: 'Sales', subtitle: 'FEFO allocation — expired and recalled batches are never sold', roles: ['admin', 'pharmacist'] }).then(async pg => {
  const { esc, money, pill } = PT;
  const [meds, cfg] = await Promise.all([PT.api('/medicines'), PT.api('/sales/settings')]);
  const sellable = meds.filter(m => m.sellable_stock > 0);
  let cart = [];
  pg.innerHTML = `<div class="grid g-2-1"><div class="card"><h2>New sale</h2>
    <div class="toolbar"><input list="ml" id="ms" placeholder="Search medicine…" style="min-width:260px"><datalist id="ml">${sellable.map(m => `<option value="${esc(m.name)} ${esc(m.strength)} [#${m.id}]">`).join('')}</datalist><input type="number" id="mq" min="1" value="1" style="width:90px"><button class="btn" id="addc">Add</button></div>
    <div class="tbl-wrap"><table><thead><tr><th>Medicine</th><th class="r">Qty</th><th>FEFO batch allocation</th><th class="r">Amount</th><th></th></tr></thead><tbody id="cart"></tbody></table></div></div>
    <div class="card"><h2>Checkout</h2><div class="form-grid"><div class="full"><label>Customer (optional)</label><input id="cust"></div><div><label>Discount % (max ${cfg.max_discount_percent})</label><input type="number" id="disc" min="0" max="${cfg.max_discount_percent}" step="0.5" value="0"></div>
    <div><label>Payment</label><select id="pay"><option>cash</option><option>card</option><option>upi</option><option>other</option></select></div></div>
    <ul class="list mt"><li>Subtotal <span style="flex:1"></span><b id="sub">₹0.00</b></li><li>Discount <span style="flex:1"></span><b id="dis">₹0.00</b></li><li>Total <span style="flex:1"></span><span class="cart-total" id="tot">₹0.00</span></li></ul>
    <button class="btn mt" style="width:100%;justify-content:center;padding:11px" id="done" disabled>Complete sale</button></div></div>
  <div class="card mt"><h2>Sales history</h2><div id="t"></div></div>`;
  let sub = 0, tbl;
  async function refresh() {
    PT.$('#cart').innerHTML = ''; sub = 0;
    if (!cart.length) PT.$('#cart').innerHTML = '<tr><td colspan="5" class="empty">Cart is empty</td></tr>';
    else {
      try {
        const p = await PT.api('/sales/preview', { method: 'POST', body: cart.map(c => ({ medicine_id: c.id, quantity: c.q })) }); sub = p.subtotal;
        PT.$('#cart').innerHTML = p.lines.map(l => `<tr><td><b>${esc(l.medicine)}</b></td><td class="r">${l.quantity}</td><td>${l.allocations.map(a => `<div>${esc(a.batch_number)} <span class="muted">exp ${a.expiry_date}</span> × ${a.quantity} @ ${money(a.unit_price)}</div>`).join('')}</td><td class="r">${money(l.allocations.reduce((s, a) => s + a.line_total, 0))}</td><td><button class="btn sec sm" data-rm="${l.medicine_id}">✕</button></td></tr>`).join('');
      } catch (e) { PT.toast(e.message, 'error'); cart.pop(); return refresh(); }
    }
    totals();
  }
  function totals() { const d = Math.min(+PT.$('#disc').value || 0, cfg.max_discount_percent), da = Math.round(sub * d) / 100; PT.$('#sub').textContent = money(sub); PT.$('#dis').textContent = '−' + money(da); PT.$('#tot').textContent = money(sub - da); PT.$('#done').disabled = !cart.length; }
  PT.$('#addc').onclick = () => {
    const mt = /\[#(\d+)\]/.exec(PT.$('#ms').value); if (!mt) return PT.toast('Pick a medicine from the list', 'warn');
    const id = +mt[1], q = +PT.$('#mq').value, ex = cart.find(c => c.id === id); if (q < 1) return;
    ex ? ex.q += q : cart.push({ id, q }); PT.$('#ms').value = ''; PT.$('#mq').value = 1; refresh();
  };
  pg.addEventListener('click', e => { const r = e.target.closest('[data-rm]'); if (r) { cart = cart.filter(c => c.id != r.dataset.rm); refresh(); } });
  PT.$('#disc').oninput = totals;
  PT.$('#done').onclick = PT.guard(async () => {
    PT.$('#done').disabled = true;
    try {
      const s = await PT.api('/sales', { method: 'POST', body: { items: cart.map(c => ({ medicine_id: c.id, quantity: c.q })), discount_percent: +PT.$('#disc').value || 0, customer_name: PT.$('#cust').value, payment_method: PT.$('#pay').value } });
      PT.toast(`Sale ${s.invoice_number} completed — ${money(s.total)}`); cart = []; PT.$('#cust').value = ''; PT.$('#disc').value = 0; refresh(); loadHist();
      PT.modal({ title: 'Sale completed', body: `<p><b>${esc(s.invoice_number)}</b> — total <b>${money(s.total)}</b></p>`, footer: `<button class="btn sec" data-close>Close</button><button class="btn" id="pdf">Open invoice (PDF)</button>` }).el.querySelector('#pdf').onclick = () => PT.openBlob(`/sales/${s.id}/invoice.pdf`);
    } finally { totals(); }
  });
  const loadHist = PT.guard(async () => tbl.setRows(await PT.api('/sales')));
  tbl = PT.table(PT.$('#t'), {
    rows: [], searchPlaceholder: 'Search invoice or customer…', columns: [{ key: 'invoice_number', label: 'Invoice' }, { key: 'sale_date', label: 'Date', render: s => s.sale_date.slice(0, 16) }, { key: 'customer_name', label: 'Customer', render: s => esc(s.customer_name) || '<span class="muted">Walk-in</span>' },
      { key: 'item_count', label: 'Lines', cls: 'r' }, { key: 'total', label: 'Total', cls: 'r', render: s => money(s.total) }, { key: 'returned_total', label: 'Refunded', cls: 'r', render: s => s.returned_total ? money(s.returned_total) : '—' },
      { label: '', sort: false, render: () => '<button class="btn sec sm" data-act="inv">Invoice</button> <button class="btn sec sm" data-act="ret">Return</button>' }],
    onAction: PT.guard(async (a, s) => {
      if (a === 'inv') return PT.openBlob(`/sales/${s.id}/invoice.pdf`);
      const d = await PT.api('/sales/' + s.id), body = document.createElement('div');
      body.innerHTML = `<div class="err" hidden></div><p class="muted">Items are restocked only if the batch is still active and unexpired.</p>${d.items.map(i => `<div class="flex" style="margin:8px 0"><span style="flex:1">${esc(i.medicine)} · batch ${esc(i.batch_number)} <span class="muted">(sold ${i.quantity}, returned ${i.returned_qty})</span></span><input type="number" min="0" max="${i.quantity - i.returned_qty}" value="0" style="width:90px" data-ri="${i.id}"></div>`).join('')}<label class="mt">Reason *</label><input id="rr">`;
      const m = PT.modal({ title: 'Return items — ' + d.invoice_number, body, footer: '<button class="btn sec" data-close>Cancel</button><button class="btn" id="ok">Process return</button>' });
      PT.$('#ok', m.el).onclick = async () => {
        const items = PT.$$('[data-ri]', body).map(i => ({ sale_item_id: +i.dataset.ri, quantity: +i.value })).filter(i => i.quantity > 0), err = PT.$('.err', body);
        try { const r = await PT.api(`/sales/${s.id}/return`, { method: 'POST', body: { reason: PT.$('#rr', body).value, items } }); PT.toast(`Refund ${money(r.refund)} · ${r.restocked_units} units restocked`); m.close(); loadHist(); } catch (e) { err.textContent = e.message; err.hidden = false; }
      };
    }),
  });
  refresh(); loadHist();
});
