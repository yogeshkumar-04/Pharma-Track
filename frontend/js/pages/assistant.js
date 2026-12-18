PT.init({ page: 'assistant', title: 'AI Pharmacy Assistant', subtitle: 'Answers come from verified database queries · read-only · no medical advice' }).then(pg => {
  const { esc } = PT, ex = ['Which medicines expire next month?', 'Which medicines are currently out of stock?', 'Which medicines need restocking?', 'Which supplier has the best delivery performance?', "What are this month's total sales?", 'Which medicines have the highest profit?', 'How much inventory value is at expiry risk?'];
  pg.innerHTML = `<div class="card"><div class="chat" id="chat"><div class="msg a">Hi! Ask me about expiry, stock, restocking, suppliers, sales and profit. I can only read your pharmacy data — I can't change stock or give medical advice.</div></div>
    <div class="chips">${ex.map(q => `<span class="chip" data-q="${esc(q)}">${esc(q)}</span>`).join('')}</div><form class="flex" id="f"><input id="q" placeholder="Ask a question…" maxlength="500" style="flex:1" autocomplete="off"><button class="btn">Ask</button></form></div>`;
  const chat = PT.$('#chat');
  const add = (cls, html) => { const d = document.createElement('div'); d.className = 'msg ' + cls; d.innerHTML = html; chat.appendChild(d); chat.scrollTop = chat.scrollHeight; return d; };
  async function ask(q) {
    add('u', esc(q)); const w = add('a', '<span class="muted">Checking the database…</span>');
    try {
      const r = await PT.api('/assistant', { method: 'POST', body: { question: q } });
      let t = ''; if (r.table) t = `<div class="tbl-wrap" style="margin-top:8px;background:var(--card)"><table><thead><tr>${r.table.columns.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${r.table.rows.map(row => `<tr>${row.map(v => `<td>${esc(v ?? '—')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
      w.innerHTML = `${esc(r.answer)}${t}<div class="muted" style="font-size:11px;margin-top:6px">Source: ${esc(r.source)}</div>`;
    } catch (e) { w.innerHTML = `<span style="color:var(--crit)">${esc(e.message)}</span>`; }
    chat.scrollTop = chat.scrollHeight;
  }
  PT.$('#f').addEventListener('submit', e => { e.preventDefault(); const v = PT.$('#q').value.trim(); if (v.length > 1) { PT.$('#q').value = ''; ask(v); } });
  pg.addEventListener('click', e => { const c = e.target.closest('[data-q]'); if (c) ask(c.dataset.q); });
});
