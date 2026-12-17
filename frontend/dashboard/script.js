import { api, escapeHtml } from '../shared/api.js';
import { initSharedShell } from '../shared/shell.js?v=12';

const $ = (selector) => document.querySelector(selector);
const safe = escapeHtml;
let summary = null, inspections = [], products = [], currentRange = '7';

const shell = initSharedShell({
  helpTitle: 'Dashboard guide',
  helpBody: 'Metrics come from VisionSort records. Detection accuracy appears only after a labeled model evaluation is added.',
  helpLinkHref: '../inspection-history/',
  helpLinkText: 'View inspection history',
  onSearch: () => renderRecent(),
});
shell.hydrate().catch(() => {});

const standardCategories = [
  ['Steel & Metal', /(steel|metal|iron)/i], ['Electronics', /(electronic|pcb|circuit)/i],
  ['Agriculture', /(agri|plant|crop|green|leaf)/i], ['Plastics', /(plastic|polymer|bottle|packag)/i],
  ['Textiles', /(textile|fabric|cloth|weav)/i], ['Other Materials', /.*/],
];
const colors = ['#6739ee', '#f1398a', '#ff9d0c', '#10a6da', '#b9bfd0'];

function message(text, isError = false) {
  const node = $('#data-status');
  node.textContent = text;
  node.classList.toggle('error', isError);
}
function localDay(date) { return new Date(date.getFullYear(), date.getMonth(), date.getDate()); }
function mondayOf(date) { const d = localDay(date); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d; }
function periodItems() {
  if (currentRange === 'all') return inspections;
  const now = new Date(), start = currentRange === '7' ? mondayOf(now) : new Date(now.getFullYear(), now.getMonth(), now.getDate() - 29);
  return inspections.filter((item) => new Date(item.created_at) >= start);
}
function productFor(id) { return products.find((p) => p.id === id); }
function verdictCounts(items) { const counts = { PASS: 0, FAIL: 0, NEEDS_REVIEW: 0 }; items.forEach((x) => { counts[x.verdict] = (counts[x.verdict] || 0) + 1; }); return counts; }

function updateMetrics() {
  const verified = inspections.filter((x) => Array.isArray(x.reviews) && x.reviews.length > 0).length;
  $('#metric-total').textContent = Number(summary?.total || 0).toLocaleString();
  $('#metric-verified').textContent = verified.toLocaleString();
  $('#metric-failed').textContent = Number(summary?.by_verdict?.FAIL || 0).toLocaleString();
  $('#metric-accuracy').textContent = 'Not measured';
}

function trendSvg(items) {
  const today = localDay(new Date()), num = 7, buckets = [];
  if (currentRange !== '7') {
    const span = currentRange === '30' ? 30 : Math.max(1, Math.floor((today - new Date(Math.min(...items.map((x) => new Date(x.created_at).getTime()), today.getTime()))) / 86400000) + 1);
    const first = new Date(today);
    first.setDate(first.getDate() - span + 1);
    for (let i = 0; i < num; i++) { const d = new Date(first); d.setDate(d.getDate() + Math.floor(i * span / num)); buckets.push({ date: d, count: 0, label: d.toLocaleString(undefined, { month: 'short', day: 'numeric' }) }); }
    items.forEach((item) => { const dt = localDay(new Date(item.created_at)), offset = Math.floor((dt - first) / 86400000); if (offset >= 0 && offset < span) { const bin = Math.min(6, Math.floor(offset / span * 7)); buckets[bin].count++; } });
  } else {
    const first = mondayOf(today);
    for (let i = 0; i < num; i++) { const d = new Date(first); d.setDate(d.getDate() + i); buckets.push({ date: d, count: 0, label: d.toLocaleString(undefined, { weekday: 'short' }) }); }
    items.forEach((item) => { const dt = localDay(new Date(item.created_at)), bucket = buckets.find((b) => b.date.getTime() === dt.getTime()); if (bucket) bucket.count++; });
  }
  const max = Math.max(4, ...buckets.map((x) => x.count)), left = 42, right = 490, top = 14, bottom = 142, w = right - left, h = bottom - top;
  const points = buckets.map((b, i) => ({ x: left + (w * i / (num - 1)), y: bottom - (b.count / max * h), ...b }));
  const poly = points.map((p) => `${p.x},${p.y}`).join(' '), area = `${left},${bottom} ${poly} ${right},${bottom}`;
  const grid = [0, .25, .5, .75, 1].map((r) => { const y = bottom - r * h; return `<line class="gridline" x1="${left}" y1="${y}" x2="${right}" y2="${y}"/><text x="34" y="${y + 3}" text-anchor="end">${Math.round(max * r)}</text>`; }).join('');
  const marks = points.map((p) => `<circle class="point" cx="${p.x}" cy="${p.y}" r="4"><title>${p.label}: ${p.count} inspections</title></circle><text x="${p.x}" y="162" text-anchor="middle">${p.label}</text>`).join('');
  return `<svg class="trend-svg" viewBox="0 0 510 174" role="img" aria-label="Inspection activity trend"><defs><linearGradient id="trendFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#754bf1" stop-opacity=".25"/><stop offset="1" stop-color="#754bf1" stop-opacity=".02"/></linearGradient></defs>${grid}<polygon class="area" points="${area}"/><polyline class="line" points="${poly}"/>${marks}</svg>`;
}

function defectStats(items) {
  const map = {};
  items.forEach((item) => (item.predictions || []).forEach((p) => { map[p.label] = (map[p.label] || 0) + 1; }));
  const all = Object.entries(map).sort((a, b) => b[1] - a[1]);
  if (all.length <= 5) return all;
  const top = all.slice(0, 4), other = all.slice(4).reduce((n, item) => n + item[1], 0);
  return [...top, ['Other', other]];
}

function renderDefects(items) {
  const entries = defectStats(items), total = entries.reduce((sum, x) => sum + x[1], 0), donut = $('#defect-donut'), legend = $('#defect-legend');
  $('#defect-donut b').textContent = total.toLocaleString();
  if (!total) { donut.style.background = 'conic-gradient(#e9ebf3 0 100%)'; legend.innerHTML = '<li class="empty-state">No detection records in this period.</li>'; return; }
  let cursor = 0;
  const stops = entries.map(([, count], i) => { const begin = cursor; cursor += count / total * 100; return `${colors[i]} ${begin}% ${cursor}%`; });
  donut.style.background = `conic-gradient(${stops.join(',')})`;
  legend.innerHTML = entries.map(([label, count], i) => `<li style="--swatch:${colors[i]}"><i></i><span>${safe(label)}</span><b>${Math.round(count / total * 100)}%</b></li>`).join('');
}

function renderSummary(items) {
  const counts = verdictCounts(items), total = items.length, pass = total ? counts.PASS / total * 100 : 0;
  $('#pass-rate').textContent = total ? `${pass.toFixed(1)}%` : '—';
  $('#pass-ring').style.setProperty('--pass-angle', `${pass * 3.6}deg`);
  const states = [['PASS', 'Passed', '#18b96b'], ['FAIL', 'Failed', '#ed3547'], ['NEEDS_REVIEW', 'Needs Review', '#f2a315']];
  $('#summary-legend').innerHTML = states.map(([key, label, color]) => `<li style="--swatch:${color}"><i></i><span>${label}</span><b>${counts[key] || 0}</b></li>`).join('');
}

function renderCategories(items) {
  const productCounts = {};
  items.forEach((i) => { productCounts[i.product_id] = (productCounts[i.product_id] || 0) + 1; });
  const byCategory = {};
  products.forEach((p) => { const category = p.category || 'Other Materials'; byCategory[category] = (byCategory[category] || 0) + (productCounts[p.id] || 0); });
  const raw = Object.entries(byCategory).map(([category, count]) => ({ category, count }));
  const rows = standardCategories.map(([label, pattern]) => ({ label, count: raw.reduce((n, row) => n + (pattern.test(row.category) ? row.count : 0), 0) }));
  const known = standardCategories.slice(0, -1).map((x) => x[1]);
  rows[rows.length - 1].count = raw.reduce((n, row) => n + (!known.some((rx) => rx.test(row.category)) ? row.count : 0), 0);
  const max = Math.max(1, ...rows.map((x) => x.count));
  $('#category-bars').innerHTML = rows.map((x) => `<div class="category-row"><span>${x.label}</span><span class="category-track"><i style="width:${Math.max(x.count ? 2 : 0, x.count / max * 100)}%"></i></span><b>${x.count}</b></div>`).join('');
}

function timeAgo(value) {
  const mins = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 60000));
  if (mins < 1) return 'Just now';
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs} hr${hrs === 1 ? '' : 's'} ago`;
  return `${Math.floor(hrs / 24)} day${hrs < 48 ? '' : 's'} ago`;
}

function renderRecent() {
  const q = $('#search').value.trim().toLowerCase();
  const list = [...periodItems()].filter((x) => {
    const p = productFor(x.product_id);
    return !q || [x.id, p?.name, p?.category, x.verdict, ...(x.predictions || []).map((d) => d.label)].join(' ').toLowerCase().includes(q);
  }).slice(0, 8);
  $('#recent-rows').innerHTML = list.length
    ? list.map((x) => {
        const p = productFor(x.product_id), defect = (x.predictions || [])[0]?.label || '—';
        return `<tr><td><a class="inspection-id" href="../inspection-results/?id=${x.id}">INS-${String(x.id).padStart(5, '0')}</a></td><td>${safe(p?.name || `Product #${x.product_id}`)}</td><td>${safe(p?.category || '—')}</td><td>${safe(defect)}</td><td><span class="result-badge ${safe(x.verdict)}">${safe(x.verdict.replace('_', ' '))}</span></td><td>${timeAgo(x.created_at)}</td></tr>`;
      }).join('')
    : `<tr><td class="empty-state" colspan="6">No inspections match this period or search.</td></tr>`;
}

function renderCharts() {
  const items = periodItems();
  $('#trend-chart').innerHTML = trendSvg(items);
  renderDefects(items);
  renderSummary(items);
  renderCategories(items);
  renderRecent();
}

async function load() {
  try {
    const [summaryRes, inspectionsRes, productsRes, profileRes] = await Promise.all([
      api('/api/analytics/summary'),
      api('/api/inspections?limit=200'),
      api('/api/products'),
      api('/api/auth/me'),
    ]);
    summary = summaryRes;
    inspections = inspectionsRes;
    products = productsRes;
    if (!Array.isArray(inspections) || !Array.isArray(products)) throw new Error('The dashboard API returned an unexpected response.');
    shell.applyShellData(profileRes, inspections);
    $('#welcome-name').textContent = (profileRes.name || 'Inspector').split(' ')[0];
    $('#last-updated').textContent = 'Updated ' + new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    updateMetrics();
    message('');
    renderCharts();
  } catch (error) {
    message(error.message || 'Unable to load dashboard data.', true);
  }
}

document.querySelectorAll('[data-range]').forEach((select) => select.addEventListener('change', () => {
  currentRange = select.value;
  document.querySelectorAll('[data-range]').forEach((other) => { other.value = currentRange; });
  renderCharts();
}));

load();



