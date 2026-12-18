PT.init({ page: 'dashboard', title: 'Dashboard', subtitle: 'Live overview calculated from your database' }).then(async pg => {
  const { kpi, money, num, esc, pill } = PT;
  let d;
  try { d = await PT.api('/dashboard'); } catch (e) { pg.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  const k = d.kpis;
  pg.innerHTML = `<div class="grid g4">
    ${kpi('Total medicines', num(k.total_medicines), 'teal')}${kpi('Total stock (units)', num(k.total_stock_units))}${kpi('Inventory value (cost)', money(k.inventory_value))}${kpi('Pending purchase orders', num(k.pending_purchase_orders))}
    ${kpi('Approaching expiry (batches)', num(k.expiring_soon_batches), 'warn', 'Critical + warning + upcoming')}${kpi('Expired batches in stock', num(k.expired_batches), k.expired_batches ? 'crit' : 'ok')}
    ${kpi('Low stock', num(k.low_stock), 'warn')}${kpi('Out of stock', num(k.out_of_stock), k.out_of_stock ? 'crit' : 'ok')}
    ${kpi('Revenue (this month)', money(k.monthly_revenue), 'ok')}${kpi('Purchases (this month)', money(k.monthly_purchases))}
    ${kpi('Expiry exposure (estimate)', money(k.expiry_exposure), 'warn', 'Cost of at-risk stock — not a realized loss')}${kpi('Realized expiry losses', money(k.realized_expiry_loss), 'crit', 'Recorded write-offs')}
  </div>
  <div class="grid g-2-1 mt"><div class="card"><h2>Daily sales — last 30 days</h2><div class="chart-box"><canvas id="c1"></canvas></div></div>
    <div class="card"><h2>Critical notifications</h2><ul class="list" id="crit"></ul><a href="alerts.html" class="btn sec sm mt">View all alerts</a></div></div>
  <div class="grid g3 mt"><div class="card"><h2>Monthly revenue</h2><div class="chart-box"><canvas id="c2"></canvas></div></div>
    <div class="card"><h2>Expiry risk distribution (batches)</h2><div class="chart-box"><canvas id="c3"></canvas></div></div>
    <div class="card"><h2>Stock availability</h2><div class="chart-box"><canvas id="c4"></canvas></div></div></div>
  <div class="grid g3 mt"><div class="card"><h2>Stock by category (units)</h2><div class="chart-box"><canvas id="c5"></canvas></div></div>
    <div class="card"><h2>Supplier performance score</h2><div class="chart-box"><canvas id="c6"></canvas></div></div>
    <div class="card"><h2>Top-selling (30 days, units)</h2><div class="chart-box"><canvas id="c7"></canvas></div></div></div>
  <div class="card mt"><h2>Recent activity</h2><ul class="list" id="act"></ul></div>`;
  PT.$('#crit').innerHTML = d.critical_alerts.length ? d.critical_alerts.map(a => `<li>${pill('critical', 'Critical')}<span>${esc(a.title)}</span></li>`).join('') : '<li class="muted">No critical alerts 🎉</li>';
  PT.$('#act').innerHTML = d.recent_activity.map(a => `<li><b>${esc(a.user)}</b><span>${esc(a.action)}</span><span class="muted">${esc(a.entity)}</span><span class="sp" style="flex:1"></span><span class="muted">${esc(a.at.replace('T', ' ').slice(0, 16))}</span></li>`).join('') || '<li class="muted">No activity yet</li>';
  const c = d.charts, P = PT.PALETTE;
  const draw = () => {
    PT.chart('c1', { type: 'line', data: { labels: c.daily_sales.labels.map(x => x.slice(5)), datasets: [{ label: 'Revenue ₹', data: c.daily_sales.values, borderColor: P[0], backgroundColor: 'rgba(19,168,158,.15)', fill: true, tension: .3, pointRadius: 0 }] } });
    PT.chart('c2', { type: 'bar', data: { labels: c.monthly_revenue.labels, datasets: [{ label: 'Revenue ₹', data: c.monthly_revenue.values, backgroundColor: P[1], borderRadius: 4 }] } });
    PT.chart('c3', { type: 'doughnut', data: { labels: c.expiry_risk.labels, datasets: [{ data: c.expiry_risk.values, backgroundColor: ['#d6364b', '#e8590c', '#e8890c', '#2f7fd1', '#1e9e5a'] }] } });
    PT.chart('c4', { type: 'doughnut', data: { labels: c.stock_availability.labels, datasets: [{ data: c.stock_availability.values, backgroundColor: ['#1e9e5a', '#e8890c', '#d6364b'] }] } });
    PT.chart('c5', { type: 'pie', data: { labels: c.category_distribution.labels, datasets: [{ data: c.category_distribution.values, backgroundColor: P }] } });
    PT.chart('c6', { type: 'bar', data: { labels: c.supplier_performance.labels, datasets: [{ label: 'Score /100', data: c.supplier_performance.values, backgroundColor: P[0], borderRadius: 4 }] }, options: { indexAxis: 'y', scales: { x: { max: 100 } } } });
    PT.chart('c7', { type: 'bar', data: { labels: c.top_selling.labels, datasets: [{ label: 'Units', data: c.top_selling.values, backgroundColor: P[4], borderRadius: 4 }] }, options: { indexAxis: 'y' } });
  };
  draw(); window.addEventListener('themechange', draw);
});
