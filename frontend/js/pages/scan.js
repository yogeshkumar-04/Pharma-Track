PT.init({ page: 'scan', title: 'Barcode / QR Scanning', subtitle: 'Camera scanning with manual fallback · batch & expiry from barcodes must be confirmed' }).then(async pg => {
  const { esc, pill, money } = PT;
  pg.innerHTML = `<div class="grid g2"><div class="card"><h2>Scan</h2><div id="reader"></div><div class="flex mt"><button class="btn" id="start">📷 Start camera</button><button class="btn sec" id="stop" hidden>Stop</button></div><div class="muted mt" id="cam"></div>
    <h3 class="mt">Manual entry (fallback)</h3><form class="flex" id="mf"><input id="code" placeholder="Type or paste barcode / GS1 string…" style="flex:1" autocomplete="off"><button class="btn">Look up</button></form></div><div class="card"><h2>Result</h2><div id="res" class="muted">Scan or enter a barcode to begin.</div></div></div>`;
  let scanner = null;
  async function lookup(code) {
    code = code.trim(); if (!code) return; const box = PT.$('#res');
    try {
      const r = await PT.api('/barcode/' + encodeURIComponent(code)), p = r.parsed;
      const parsed = p ? `<div class="banner">GS1 barcode detected. Batch <b>${esc(p.batch_number || '—')}</b>, expiry <b>${esc(p.expiry_date || '—')}</b> are <u>suggestions only</u> — verify against the pack before saving.</div>` : '';
      if (!r.found) { box.innerHTML = `${parsed}<div class="err">${esc(r.message)}</div>`; return; }
      const m = r.medicine;
      box.innerHTML = `${parsed}<h3>${esc(m.name)} ${esc(m.strength)}</h3><div class="muted">${esc(m.generic_name)} · sellable ${m.sellable_stock} · on hand ${m.total_stock}</div>
        <div class="tbl-wrap mt"><table><thead><tr><th>Batch</th><th>Expiry</th><th>Status</th><th class="r">Qty</th><th></th></tr></thead><tbody>${r.batches.map(b => `<tr><td>${esc(b.batch_number)}</td><td>${b.expiry_date}</td><td>${pill(b.status === 'recalled' ? 'recalled' : b.expiry_class)}</td><td class="r">${b.available_qty}</td><td><button class="btn sec sm" data-adj="${b.id}" data-n="${esc(b.batch_number)}">Update stock</button></td></tr>`).join('') || '<tr><td colspan="5" class="empty">No batches in stock</td></tr>'}</tbody></table></div>
        <button class="btn mt" id="nb">+ Add batch for this medicine</button>`;
      PT.$('#nb').onclick = () => addBatch(m, p);
    } catch (e) { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; }
  }
  async function addBatch(m, p) {
    const sups = await PT.api('/suppliers');
    PT.formModal({ title: `Add batch — ${m.name}`, wide: true, intro: 'Confirm every field against the physical pack.', values: { batch_number: p?.batch_number, expiry_date: p?.expiry_date, mfg_date: p?.mfg_date, received_date: PT.today() },
      fields: [{ name: 'batch_number', label: 'Batch number', required: true }, { name: 'quantity', label: 'Quantity', type: 'number', min: 1, required: true }, { name: 'expiry_date', label: 'Expiry date', type: 'date', required: true }, { name: 'mfg_date', label: 'Mfg date', type: 'date' },
        { name: 'purchase_price', label: 'Purchase price', type: 'number', step: '0.01', required: true }, { name: 'selling_price', label: 'Selling price', type: 'number', step: '0.01', required: true }, { name: 'supplier_id', label: 'Supplier', type: 'select', options: sups.map(s => ({ v: s.id, l: s.name })) }, { name: 'received_date', label: 'Received', type: 'date' }],
      onSubmit: async v => { await PT.api('/batches', { method: 'POST', body: { ...v, medicine_id: m.id } }); PT.toast('Batch added'); lookup(PT.$('#code').value || m.barcode); } });
  }
  pg.addEventListener('click', e => { const b = e.target.closest('[data-adj]'); if (!b) return; PT.formModal({ title: 'Barcode stock update — batch ' + b.dataset.n, fields: [{ name: 'delta', label: 'Change (+/−)', type: 'number', required: true }, { name: 'reason', label: 'Reason', value: 'Barcode stock count', required: true }], onSubmit: async v => { await PT.api(`/batches/${b.dataset.adj}/adjust`, { method: 'POST', body: v }); PT.toast('Stock updated'); lookup(PT.$('#code').value); } }); });
  PT.$('#mf').addEventListener('submit', e => { e.preventDefault(); lookup(PT.$('#code').value); });
  PT.$('#start').onclick = async () => {
    if (!window.Html5Qrcode) return PT.toast('Scanner library could not load (offline?). Use manual entry.', 'warn');
    try {
      scanner = new Html5Qrcode('reader');
      await scanner.start({ facingMode: 'environment' }, { fps: 10, qrbox: { width: 260, height: 160 } }, txt => { PT.$('#code').value = txt; lookup(txt); stop(); }, () => { });
      PT.$('#start').hidden = true; PT.$('#stop').hidden = false;
    } catch (e) { PT.$('#cam').textContent = 'Camera unavailable (' + (e.message || e) + '). Camera access needs HTTPS or localhost — use manual entry instead.'; }
  };
  const stop = async () => { try { await scanner?.stop(); scanner?.clear(); } catch { } PT.$('#start').hidden = false; PT.$('#stop').hidden = true; };
  PT.$('#stop').onclick = stop;
});
