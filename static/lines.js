// Invoice line items: add rows, fill price from product, and keep totals up to date.
(function () {
  const table = document.getElementById('lines');
  if (!table) return;
  const tmpl = document.getElementById('line-tmpl');
  const priceField = table.dataset.price || 'sell';
  const vatRate = parseFloat(table.dataset.vat || '0');
  const pointValue = parseFloat(table.dataset.pointValue || '0');
  const n = v => parseFloat(v) || 0;
  const f = v => v.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});

  function addRow(pid, qty, price, disc) {
    const row = tmpl.content.firstElementChild.cloneNode(true);
    table.querySelector('tbody').appendChild(row);
    const sel = row.querySelector('select');
    if (pid) sel.value = pid;
    if (qty) row.querySelector('[name=qty]').value = qty;
    if (price !== undefined && price !== null) row.querySelector('[name=price]').value = price;
    else if (pid) fillPrice(row);
    if (disc && row.querySelector('[name=disc]')) row.querySelector('[name=disc]').value = disc;
    showStock(row);
    recalc();
  }
  function fillPrice(row) {
    const opt = row.querySelector('select').selectedOptions[0];
    if (opt && opt.value) row.querySelector('[name=price]').value = opt.dataset[priceField];
  }
  function showStock(row) {
    const opt = row.querySelector('select').selectedOptions[0];
    const cell = row.querySelector('.stock');
    if (cell) cell.textContent = opt && opt.value ? opt.dataset.balance : '';
  }
  function recalc() {
    let sub = 0;
    table.querySelectorAll('tbody tr').forEach(r => {
      const q = n(r.querySelector('[name=qty]').value), p = n(r.querySelector('[name=price]').value);
      const d = r.querySelector('[name=disc]') ? n(r.querySelector('[name=disc]').value) : 0;
      const t = q * p * (1 - d / 100);
      r.querySelector('.lt').textContent = f(t);
      sub += t;
    });
    const disc = n((document.querySelector('[name=discount]') || {}).value);
    const pts = n((document.querySelector('[name=points_redeem]') || {}).value) * pointValue;
    const taxable = Math.max(sub - disc - pts, 0);
    const vat = Math.round(taxable * vatRate) / 100;
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = f(v); };
    set('t-sub', sub); set('t-disc', disc + pts); set('t-vat', vat); set('t-total', taxable + vat);
  }
  table.addEventListener('change', e => {
    const row = e.target.closest('tr');
    if (e.target.tagName === 'SELECT') { fillPrice(row); showStock(row); }
    recalc();
  });
  table.addEventListener('input', recalc);
  table.addEventListener('click', e => {
    if (e.target.classList.contains('rm')) { e.target.closest('tr').remove(); recalc(); }
  });
  document.getElementById('add-line').addEventListener('click', () => addRow());
  document.querySelectorAll('[name=discount],[name=points_redeem]').forEach(el => el.addEventListener('input', recalc));
  const pre = JSON.parse(table.dataset.prefill || '[]');
  if (pre.length) pre.forEach(l => addRow(l.product_id, l.qty, l.price, l.disc)); else addRow();
})();
