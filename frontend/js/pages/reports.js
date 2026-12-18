PT.init({ page: 'reports', title: 'Reports & Exports', subtitle: 'CSV and PDF with generation date and filters' }).then(async pg => {
  const { esc } = PT, list = await PT.api('/reports');
  const ranged = ['sales', 'purchases', 'profit', 'stock_movements'];
  pg.innerHTML = `<div class="card"><div class="toolbar"><label class="muted">Date range (for sales, purchase, profit and movement reports)</label><input type="date" id="s" value="${PT.addDays(-29)}"><input type="date" id="e" value="${PT.today()}"></div></div>
    <div class="grid g3 mt">${list.map(r => `<div class="card"><h2>${esc(r.title)}</h2><div class="muted">${ranged.includes(r.key) ? 'Uses the date range above' : 'Current snapshot'}${r.financial ? ' · financial' : ''}</div><div class="flex mt"><button class="btn sm" data-k="${r.key}" data-f="csv">⬇ CSV</button><button class="btn sec sm" data-k="${r.key}" data-f="pdf">⬇ PDF</button></div></div>`).join('')}</div>`;
  pg.addEventListener('click', PT.guard(async e => {
    const b = e.target.closest('[data-k]'); if (!b) return; b.disabled = true;
    try { await PT.download(`/reports/${b.dataset.k}?format=${b.dataset.f}&start=${PT.$('#s').value}&end=${PT.$('#e').value}`, `${b.dataset.k}_${PT.today()}.${b.dataset.f}`); PT.toast('Report downloaded'); } finally { b.disabled = false; }
  }));
});
