PT.init({ page: 'expiry', title: 'Expiry Risk Dashboard', subtitle: 'Exposure, estimated and realized losses are shown separately' }).then(async pg => {
  const { esc, pill, money, num, kpi } = PT, clin = PT.user.role !== 'inventory_staff';
  const d = await PT.api('/analytics/expiry-risk'); const bc = d.by_class;
  pg.innerHTML = `<div class="grid g4">${kpi('Exposure: at-risk stock (cost)', money(d.exposure.at_risk_value), 'warn', `${num(d.exposure.at_risk_units)} units in ${d.risk_classes.join(' + ')} classes`)}
    ${kpi('Expired / recalled still on hand', money(d.exposure.expired_or_recalled_value_on_hand), d.exposure.expired_or_recalled_units_on_hand ? 'crit' : 'ok', num(d.exposure.expired_or_recalled_units_on_hand) + ' units — must not be sold')}
    ${kpi('Estimated future loss', money(d.estimated_future_loss.value), 'warn', 'Projected unsold at expiry (estimate)')}${kpi('Realized loss (write-offs)', money(d.realized_loss.value), 'crit', num(d.realized_loss.units) + ' units written off')}</div>
  <div class="grid g3 mt"><div class="card"><h2>Stock value by expiry class</h2><div class="chart-box"><canvas id="c1"></canvas></div></div>
    <div class="card"><h2>Realized loss by month</h2><div class="chart-box"><canvas id="c2"></canvas></div></div>
    <div class="card"><h2>Thresholds</h2><ul class="list"><li>${pill('critical')} ≤ ${d.thresholds.critical_days} days</li><li>${pill('warning')} ${d.thresholds.critical_days + 1}–${d.thresholds.warning_days} days</li><li>${pill('upcoming')} ${d.thresholds.warning_days + 1}–${d.thresholds.upcoming_days} days</li><li>${pill('safe')} &gt; ${d.thresholds.upcoming_days} days</li></ul>
    <div class="muted" style="font-size:12px">Configurable by administrators (Administration → Settings).</div></div></div>
  <div class="card mt"><h2>Batches requiring attention</h2><div id="t"></div><div class="note-box"><b>How to read this:</b> <i>Exposure</i> is the purchase cost of stock that is near expiry — it is not a loss yet. <i>Estimated loss</i> = units that, at recent average demand, are unlikely to be sold before expiry × purchase cost. <i>Realized loss</i> is only what has been written off. ${esc(d.disclaimer)}</div></div>`;
  PT.table(PT.$('#t'), {
    rows: d.batches, searchPlaceholder: 'Search medicine or batch…', columns: [{ key: 'medicine', label: 'Medicine', render: r => `<b>${esc(r.medicine)}</b> <span class="muted">${esc(r.strength)}</span>` }, { key: 'batch_number', label: 'Batch' }, { key: 'supplier', label: 'Supplier' },
      { key: 'expiry_date', label: 'Expiry' }, { key: 'days_to_expiry', label: 'Days', cls: 'r' }, { key: 'class', label: 'Class', render: r => pill(r.class) }, { key: 'quantity', label: 'Qty', cls: 'r' },
      { key: 'exposure_value', label: 'Exposure', cls: 'r', render: r => money(r.exposure_value) }, { key: 'estimated_unsold_units', label: 'Est. unsold', cls: 'r', render: r => r.estimated_unsold_units == null ? '—' : r.estimated_unsold_units },
      { key: 'estimated_loss', label: 'Est. loss', cls: 'r', render: r => r.estimated_loss == null ? '—' : money(r.estimated_loss) },
      { label: '', sort: false, render: r => clin && (r.class === 'expired' || r.class === 'recalled') ? '<button class="btn danger sm" data-act="wo">Write off</button>' : '' }],
    onAction: (act, r) => PT.formModal({ title: 'Write off stock', intro: `Write off ${r.quantity} units (${money(r.exposure_value)} at cost).`, fields: [{ name: 'reason', label: 'Reason / disposal reference', required: true }], submit: 'Write off', onSubmit: async v => { await PT.api(`/batches/${r.batch_id}/write-off`, { method: 'POST', body: v }); PT.toast('Written off'); location.reload(); } }),
  });
  const draw = () => {
    const ks = ['expired', 'critical', 'warning', 'upcoming', 'safe'];
    PT.chart('c1', { type: 'bar', data: { labels: ks.map(PT.label), datasets: [{ label: 'Cost value ₹', data: ks.map(k => bc[k].exposure), backgroundColor: ['#d6364b', '#e8590c', '#e8890c', '#2f7fd1', '#1e9e5a'], borderRadius: 4 }] } });
    PT.chart('c2', { type: 'bar', data: { labels: d.realized_loss.monthly.map(m => m.month), datasets: [{ label: 'Loss ₹', data: d.realized_loss.monthly.map(m => m.value), backgroundColor: '#d6364b', borderRadius: 4 }] } });
  };
  draw(); window.addEventListener('themechange', draw);
});
