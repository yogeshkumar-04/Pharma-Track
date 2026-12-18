PT.init({ page: 'analytics', title: 'Analytics, Forecast & PTIS', subtitle: 'Computed with Pandas / NumPy / scikit-learn from recorded transactions', roles: ['admin', 'pharmacist'] }).then(async pg => {
  const { esc, money, num, kpi, pill } = PT, P = PT.PALETTE, isAdmin = PT.user.role === 'admin';
  const [meds, cats, sups] = await Promise.all([PT.api('/medicines'), PT.api('/categories'), PT.api('/suppliers')]);
  pg.innerHTML = `<div class="tabs"><button class="tab active" data-t="sp">Sales & Profit</button><button class="tab" data-t="fc">Demand Forecast</button><button class="tab" data-t="pt">PharmaTrack Intelligence Score</button></div><div id="sp"></div><div id="fc" hidden></div><div id="pt" hidden></div>`;
  const loaded = {};
  pg.addEventListener('click', e => { const t = e.target.closest('.tab'); if (!t) return; PT.$$('.tab', pg).forEach(x => x.classList.toggle('active', x === t)); ['sp', 'fc', 'pt'].forEach(k => PT.$('#' + k).hidden = k !== t.dataset.t); if (!loaded[t.dataset.t]) { loaded[t.dataset.t] = 1; ({ fc: forecast, pt: ptis })[t.dataset.t]?.(); } });

  /* ---------- Sales & profit ---------- */
  const sp = PT.$('#sp'); loaded.sp = 1; let period = 'daily', data;
  sp.innerHTML = `<div class="card"><div class="toolbar"><label class="muted">From</label><input type="date" id="s" value="${PT.addDays(-89)}"><label class="muted">To</label><input type="date" id="e" value="${PT.today()}">
    <select id="m"><option value="">All medicines</option>${meds.map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select><select id="c"><option value="">All categories</option>${cats.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join('')}</select>
    <select id="u"><option value="">All suppliers</option>${sups.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select><button class="btn" id="go">Apply</button></div></div><div id="spb"></div>`;
  const run = PT.guard(async () => {
    const q = new URLSearchParams({ start: PT.$('#s').value, end: PT.$('#e').value }); [['m', 'medicine_id'], ['c', 'category_id'], ['u', 'supplier_id']].forEach(([i, k]) => PT.$('#' + i).value && q.set(k, PT.$('#' + i).value));
    data = await PT.api('/analytics/sales-profit?' + q); const t = data.totals, inv = data.inventory;
    PT.$('#spb').innerHTML = `<div class="grid g4 mt">${kpi('Revenue (net of returns)', money(t.revenue), 'ok')}${kpi('Purchase expenses', money(t.purchase_expenses), '', 'Goods received in range')}${kpi('Gross profit', money(t.gross_profit), 'teal', t.margin_pct == null ? '' : t.margin_pct + '% margin')}${kpi('Units sold', num(t.units_sold), '', num(t.invoices) + ' invoices')}
      ${kpi('Inventory valuation (cost)', money(inv.valuation_cost), '', 'Retail value ' + money(inv.valuation_retail))}${kpi('Stock turnover', inv.turnover_ratio ?? '—', '', inv.annualised_turnover == null ? 'Not enough data' : inv.annualised_turnover + '× annualised')}${kpi('Days inventory outstanding', inv.days_inventory_outstanding ?? '—')}${kpi('Realized expiry losses', money(data.expiry_losses_realized.value), 'crit', 'All-time write-offs')}</div>
      <div class="grid g-2-1 mt"><div class="card"><div class="flex"><h2 style="flex:1;margin:0">Revenue & profit</h2><select id="per" style="width:auto"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></div><div class="chart-box"><canvas id="a1"></canvas></div></div><div class="card"><h2>Sales by category</h2><div class="chart-box"><canvas id="a2"></canvas></div></div></div>
      <div class="grid g2 mt"><div class="card"><h2>Medicine-wise profit</h2><div id="mp"></div></div><div class="grid" style="align-content:start"><div class="card"><h2>Best-selling</h2><div id="bs"></div></div><div class="card"><h2>Slow-moving (in stock, fewest sales)</h2><div id="sm"></div></div></div></div>`;
    PT.table(PT.$('#mp'), { rows: data.by_medicine, pageSize: 10, columns: [{ key: 'medicine', label: 'Medicine' }, { key: 'units', label: 'Units', cls: 'r' }, { key: 'revenue', label: 'Revenue', cls: 'r', render: r => money(r.revenue) }, { key: 'profit', label: 'Profit', cls: 'r', render: r => money(r.profit) }, { key: 'margin_pct', label: 'Margin', cls: 'r', render: r => r.margin_pct == null ? '—' : r.margin_pct + '%' }] });
    PT.table(PT.$('#bs'), { rows: data.best_sellers, search: false, columns: [{ key: 'medicine', label: 'Medicine' }, { key: 'units', label: 'Units', cls: 'r' }] });
    PT.table(PT.$('#sm'), { rows: data.slow_movers, search: false, columns: [{ key: 'medicine', label: 'Medicine' }, { key: 'units_sold', label: 'Sold', cls: 'r' }, { key: 'stock', label: 'Stock', cls: 'r' }, { key: 'days_since_last_sale', label: 'Days since sale', cls: 'r', render: r => r.days_since_last_sale ?? 'never' }] });
    drawSP();
  });
  const drawSP = () => {
    if (!data) return; const s = data[period];
    PT.chart('a1', { type: period === 'daily' ? 'line' : 'bar', data: { labels: s.labels, datasets: [{ label: 'Revenue ₹', data: s.revenue, borderColor: P[0], backgroundColor: period === 'daily' ? 'rgba(19,168,158,.15)' : P[0], fill: period === 'daily', tension: .25, pointRadius: 0, borderRadius: 3 }, ...(s.profit ? [{ label: 'Profit ₹', data: s.profit, borderColor: P[2], backgroundColor: P[2], tension: .25, pointRadius: 0, borderRadius: 3 }] : [])] } });
    PT.chart('a2', { type: 'doughnut', data: { labels: data.by_category.map(c => c.category), datasets: [{ data: data.by_category.map(c => c.revenue), backgroundColor: P }] } });
  };
  pg.addEventListener('change', e => { if (e.target.id === 'per') { period = e.target.value; drawSP(); } });
  window.addEventListener('themechange', drawSP); PT.$('#go').onclick = run; run();

  /* ---------- Forecast ---------- */
  async function forecast() {
    const el = PT.$('#fc');
    el.innerHTML = `<div class="card"><div class="toolbar"><select id="fm">${meds.map(m => `<option value="${m.id}">${esc(m.name)} ${esc(m.strength)}</option>`).join('')}</select><select id="fh"><option value="14">14 days</option><option value="30" selected>30 days</option><option value="60">60 days</option></select></div><div id="fb"></div></div><div class="card mt"><h2>Forecast overview — all medicines</h2><div id="fo"></div></div>`;
    const one = PT.guard(async () => {
      const f = await PT.api(`/analytics/forecast/${PT.$('#fm').value}?horizon=${PT.$('#fh').value}`), b = PT.$('#fb');
      if (f.status !== 'ok') { b.innerHTML = `<div class="banner">${esc(f.message)}</div>`; return; }
      const m = f.metrics;
      b.innerHTML = `<div class="grid g4">${kpi('Expected demand', num(f.expected_demand_total), 'teal', 'Next ' + f.forecast.length + ' days')}${kpi('Current sellable stock', num(f.current_sellable_stock))}${kpi('Projected shortage', num(f.projected_shortage_units), f.projected_shortage_units ? 'crit' : 'ok', f.projected_stockout_date ? 'Stock-out ~' + f.projected_stockout_date : 'No stock-out in horizon')}${kpi('Recommended stock level', num(f.recommended_stock_level))}</div>
        <div class="chart-box tall mt"><canvas id="fch"></canvas></div><div class="flex mt"><span>Method: <b>${esc(f.method)}</b></span><span>Hold-out MAE: <b>${m.mae}</b></span><span>WAPE: <b>${m.wape == null ? '—' : (m.wape * 100).toFixed(1) + '%'}</b></span><span>Confidence: ${pill(m.confidence === 'high' ? 'ok' : m.confidence === 'medium' ? 'warn' : 'critical', m.confidence)}</span><span class="muted">${f.history_days} days of history</span></div>
        <div class="note-box">Models compared on the last ${m.holdout_days} days: ${Object.entries(m.compared).map(([k, v]) => `${esc(k)} (MAE ${v.mae})`).join(' · ')}. The band is an ~80% interval from hold-out errors. ${f.seasonality.weekday_index ? 'Weekday index (Mon→Sun): ' + f.seasonality.weekday_index.join(', ') + '. ' : ''}${esc(f.seasonality.note)}</div>`;
      const labels = [...f.history.slice(-45).map(h => h.date), ...f.forecast.map(x => x.date)], hl = f.history.slice(-45).length, pad = n => Array(n).fill(null);
      PT.chart('fch', { type: 'line', data: { labels: labels.map(l => l.slice(5)), datasets: [{ label: 'Actual', data: [...f.history.slice(-45).map(h => h.qty), ...pad(f.forecast.length)], borderColor: P[1], pointRadius: 0, tension: .2 }, { label: 'Forecast', data: [...pad(hl), ...f.forecast.map(x => x.qty)], borderColor: P[0], borderDash: [5, 4], pointRadius: 0, tension: .2 }, { label: 'Upper', data: [...pad(hl), ...f.forecast.map(x => x.high)], borderColor: 'transparent', backgroundColor: 'rgba(19,168,158,.15)', pointRadius: 0, fill: '+1' }, { label: 'Lower', data: [...pad(hl), ...f.forecast.map(x => x.low)], borderColor: 'transparent', pointRadius: 0 }] }, options: { plugins: { legend: { display: true, position: 'bottom', labels: { filter: i => !['Upper', 'Lower'].includes(i.text) } } } } });
    });
    pg.addEventListener('change', e => e.target.closest('#fm,#fh') && one()); one();
    const o = await PT.api('/analytics/forecast?horizon=30');
    PT.table(PT.$('#fo'), { rows: o, pageSize: 12, columns: [{ key: 'medicine', label: 'Medicine' }, { key: 'status', label: 'Forecast', render: r => r.status === 'ok' ? pill('ok', 'Available') : `<span class="muted" title="${esc(r.message)}">Insufficient data</span>` }, { key: 'expected_demand', label: '30-day demand', cls: 'r', render: r => r.expected_demand ?? '—' }, { key: 'current_stock', label: 'Stock', cls: 'r' }, { key: 'shortage_units', label: 'Shortage', cls: 'r', render: r => r.shortage_units == null ? '—' : (r.shortage_units ? `<b style="color:var(--crit)">${r.shortage_units}</b>` : 0) }, { key: 'stockout_date', label: 'Stock-out', render: r => r.stockout_date || '—' }, { key: 'confidence', label: 'Confidence', render: r => r.confidence || '—' }] });
  }

  /* ---------- PTIS ---------- */
  async function ptis() {
    const el = PT.$('#pt'), r = await PT.api('/analytics/ptis');
    el.innerHTML = `<div class="grid g-2-1"><div class="card"><div class="flex"><div><div class="muted">PharmaTrack Intelligence Score</div><div class="score-big">${r.overall ?? '—'}<span style="font-size:20px;color:var(--muted)">/100</span></div><div class="muted">${r.coverage}% of weight has data · as of ${r.as_of}</div></div></div>
      ${r.components.map(c => `<div class="mt"><div class="flex"><b style="flex:1">${esc(c.label)}</b><span class="muted">weight ${Math.round(c.weight * 100)}%</span><b>${c.score ?? 'n/a'}</b></div><div class="bar"><i style="width:${c.score || 0}%;background:${c.score == null ? 'transparent' : c.score >= 80 ? 'var(--ok)' : c.score >= 60 ? 'var(--warn)' : 'var(--crit)'}"></i></div><div class="muted" style="font-size:12px">${esc(c.detail)}</div></div>`).join('')}
      <div class="note-box">${esc(r.note)}${isAdmin ? ' Weights and targets are configurable in Administration → Settings.' : ''}</div></div>
      <div class="grid" style="align-content:start"><div class="card"><h2>Improvement suggestions</h2>${r.suggestions.length ? `<ul class="list">${r.suggestions.map(s => `<li><div><b>${esc(s.parameter)}</b> <span class="muted">(${s.score})</span><div>${esc(s.suggestion)}</div></div></li>`).join('')}</ul>` : '<p class="muted">No parameter is below 80 — nothing to flag.</p>'}</div>
      <div class="card"><h2>Monthly history</h2><div class="chart-box"><canvas id="ph"></canvas></div>${isAdmin ? '<button class="btn sec sm mt" id="bf">Recompute last 6 month-ends</button>' : ''}</div></div></div>`;
    const draw = () => PT.chart('ph', { type: 'line', data: { labels: r.history.map(h => h.period), datasets: [{ label: 'PTIS', data: r.history.map(h => h.overall), borderColor: P[0], backgroundColor: 'rgba(19,168,158,.15)', fill: true, tension: .3 }] }, options: { scales: { y: { min: 0, max: 100 } } } });
    draw(); window.addEventListener('themechange', draw);
    const bf = PT.$('#bf'); if (bf) bf.onclick = PT.guard(async () => { await PT.api('/analytics/ptis/backfill?months=6', { method: 'POST' }); PT.toast('History recomputed from the stock ledger'); ptis(); });
  }
});
