import { API_BASE, api, escapeHtml } from '../shared/api.js';
import { initSharedShell } from '../shared/shell.js?v=12';

const $ = (selector) => document.querySelector(selector);
const safe = escapeHtml;
const shell = initSharedShell({
  helpTitle: 'Product management',
  helpBody: 'Manage product profiles, inspection thresholds, and defect labels. Changes are saved to your VisionSort workspace.',
  helpLinkHref: '#inventory',
  helpLinkText: 'Open product inventory',
  onSearch: (value) => {
    $('#table-search').value = value;
    state.page = 1;
    renderTable();
  },
});

const state = { products: [], inspections: [], summary: null, profile: null, canEdit: false, canDelete: false, range: 30, page: 1, pageSize: 5, selected: new Set(), selectedProductId: null, query: '', category: '', threshold: '', status: '' };
const categoryVisuals = [
  { test: /(steel|metal|iron)/i, name: 'Steel / Metal', icon: '◈', image: '../image-inspection/assets/gear.jpg' },
  { test: /(electronic|pcb|circuit|board)/i, name: 'Electronics', icon: '▦', image: '../image-inspection/assets/pcb.jpg' },
  { test: /(plastic|polymer|bottle|packag)/i, name: 'Plastic', icon: '⬡', image: '../image-inspection/assets/bottle.jpg' },
  { test: /(textile|fabric|cloth|weav)/i, name: 'Textiles', icon: '▤', image: '../image-inspection/assets/fabric.jpg' },
  { test: /(agri|plant|crop|green|leaf|wood)/i, name: 'Agriculture', icon: '❧', image: 'https://images.unsplash.com/photo-1500382017468-9049fed747ef?auto=format&fit=crop&w=640&q=84' },
];
const fallbackCategory = { name: 'Other Materials', icon: '⬡', image: '' };

function categoryVisual(category) { return categoryVisuals.find((item) => item.test.test(category || '')) || fallbackCategory; }
function inspectionsFor(productId) {
  return state.inspections
    .filter((item) => Number(item.product_id) === Number(productId))
    .sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
}
function effectiveVerdict(inspection) {
  const reviews = Array.isArray(inspection?.reviews) ? inspection.reviews : [];
  if (reviews.length) {
    const latestReview = [...reviews].sort((a, b) => new Date(b.created_at) - new Date(a.created_at))[0];
    if (latestReview?.final_verdict) return latestReview.final_verdict;
  }
  return inspection?.verdict || 'NEEDS_REVIEW';
}
function productInspectionSummary(productId) {
  const recent = inspectionsFor(productId);
  const approvedCount = recent.filter((item) => effectiveVerdict(item) === 'PASS').length;
  const failedCount = recent.filter((item) => effectiveVerdict(item) === 'FAIL').length;
  const reviewCount = recent.filter((item) => effectiveVerdict(item) === 'NEEDS_REVIEW').length;
  const latest = recent[0] || null;
  const latestVerdict = latest ? effectiveVerdict(latest) : null;
  let statusKey = 'none';
  let statusLabel = 'Not Inspected';
  if (latestVerdict === 'PASS') {
    statusKey = 'approved';
    statusLabel = 'Approved';
  } else if (latestVerdict === 'FAIL') {
    statusKey = 'failed';
    statusLabel = 'Defective';
  } else if (latestVerdict === 'NEEDS_REVIEW') {
    statusKey = 'review';
    statusLabel = 'Needs Review';
  }
  return { recent, totalScans: recent.length, approvedCount, failedCount, reviewCount, latest, latestVerdict, statusKey, statusLabel };
}
function defectCount(items) {
  return items.reduce((total, item) => total + allDefectsForInspection(item).length, 0);
}
function allDefectsForInspection(item) {
  if (!item) return [];
  const fromViews = (item.images || []).flatMap((view) =>
    (view.predictions || []).map((pred) => ({ ...pred, view_name: view.view_name }))
  );
  if (fromViews.length) return fromViews;
  return (item.predictions || []).map((pred) => ({ ...pred, view_name: 'front' }));
}
function defectSeverityLabel(product, pred) {
  const critical = String(product?.critical_labels || '').split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
  const label = String(pred?.label || '').toLowerCase();
  const conf = Number(pred?.confidence || 0);
  if (critical.includes(label) || conf >= 0.85) return 'High';
  if (conf >= Number(product?.conf_threshold ?? 0.6)) return 'Medium';
  return 'Low';
}
function setNotice(message, error = false) {
  const node = $('#page-message');
  node.textContent = message;
  node.classList.toggle('error', error);
}
function categories() {
  const names = [...new Set(state.products.map((item) => categoryVisual(item.category).name))];
  return [...categoryVisuals.map((item) => item.name).filter((name) => names.includes(name)), ...names.filter((name) => !categoryVisuals.some((item) => item.name === name))];
}

function renderOverview() {
  const activeCategories = categories();
  const productCategories = [...categoryVisuals.map((item) => item.name), ...activeCategories.filter((name) => !categoryVisuals.some((item) => item.name === name))];
  const total = Number(state.summary?.total || 0);
  const fails = Number(state.summary?.by_verdict?.FAIL || 0);
  const review = Number(state.summary?.by_verdict?.NEEDS_REVIEW || 0);
  const rate = total ? ((fails + review) / total * 100) : 0;
  $('#total-products').textContent = state.products.length.toLocaleString();
  $('#total-categories').textContent = activeCategories.length.toLocaleString();
  $('#total-inspections').textContent = total.toLocaleString();
  $('#defect-rate').textContent = total ? `${rate.toFixed(2)}%` : '—';
  $('#defect-caption').textContent = total ? `${fails.toLocaleString()} failed · ${review.toLocaleString()} need review` : 'No inspection results yet';
  $('#activity-total').textContent = total.toLocaleString();

  const profileRows = state.products.slice(0, 3).map((product) => {
    const visual = categoryVisual(product.category);
    return `<div class="profile-line"><i class="status-dot"></i><span>${safe(product.name)} <small>${safe(product.category)}</small></span><b>${Math.round(product.conf_threshold * 100)}% threshold</b></div>`;
  }).join('');
  $('#profile-list').innerHTML = profileRows || '<span class="loading">No product profiles created yet.</span>';

  const today = new Date();
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = new Date(today.getFullYear(), today.getMonth(), today.getDate() - (6 - index));
    const count = state.inspections.filter((item) => new Date(item.created_at).toDateString() === date.toDateString()).length;
    return { date, count };
  });
  const max = Math.max(1, ...days.map((day) => day.count));
  $('#activity-bars').innerHTML = days.map((day) => `<i title="${day.date.toLocaleDateString()}: ${day.count} inspections" style="height:${Math.max(8, day.count / max * 100)}%"></i>`).join('');

  const counts = new Map();
  state.products.forEach((product) => counts.set(categoryVisual(product.category).name, (counts.get(categoryVisual(product.category).name) || 0) + 1));
  const visualByName = (name) => categoryVisuals.find((visual) => visual.name === name) || fallbackCategory;
  const imageRoot = new URL('./', location.href);
  $('#category-grid').innerHTML = productCategories.length ? productCategories.map((name) => {
    const visual = visualByName(name), count = counts.get(name) || 0;
    const image = visual.image.startsWith('http') ? visual.image : visual.image ? new URL(visual.image, imageRoot).href : '';
    const style = image ? ` style="background-image:linear-gradient(0deg,#151a3824,#151a3808),url('${safe(image)}')"` : '';
    return `<button class="category-card${state.category === name ? ' selected' : ''}" type="button" data-category="${safe(name)}" aria-pressed="${state.category === name}"><div class="category-image"${style}><span>${visual.icon}</span></div><b>${safe(name)}</b><small>${count} ${count === 1 ? 'profile' : 'profiles'}</small></button>`;
  }).join('') : '<div class="category-empty">Product category cards will appear here when product profiles are added.</div>';

  renderTrend();
  renderDefects();
}

function renderTrend() {
  const today = new Date();
  const span = state.range;
  const first = new Date(today.getFullYear(), today.getMonth(), today.getDate() - span + 1);
  const buckets = Array.from({ length: 7 }, (_, index) => {
    const date = new Date(first.getFullYear(), first.getMonth(), first.getDate() + Math.floor(index * span / 7));
    return { date, count: 0 };
  });
  state.inspections.forEach((inspection) => {
    const date = new Date(inspection.created_at);
    const offset = Math.floor((new Date(date.getFullYear(), date.getMonth(), date.getDate()) - first) / 86400000);
    if (offset >= 0 && offset < span) buckets[Math.min(6, Math.floor(offset / span * 7))].count++;
  });
  const max = Math.max(4, ...buckets.map((bucket) => bucket.count));
  const width = 420, height = 142, left = 34, right = 412, top = 10, bottom = 112;
  const points = buckets.map((bucket, index) => ({ x: left + (right - left) * index / 6, y: bottom - bucket.count / max * (bottom - top), ...bucket }));
  const line = points.map((point) => `${point.x},${point.y}`).join(' ');
  const area = `${left},${bottom} ${line} ${right},${bottom}`;
  const grid = [0, .25, .5, .75, 1].map((ratio) => {
    const y = bottom - ratio * (bottom - top);
    return `<line class="chart-grid" x1="${left}" x2="${right}" y1="${y}" y2="${y}"/><text class="chart-label" x="27" y="${y + 3}" text-anchor="end">${Math.round(max * ratio)}</text>`;
  }).join('');
  const labels = points.map((point) => `<text class="chart-label" x="${point.x}" y="133" text-anchor="middle">${point.date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</text><circle class="chart-dot" cx="${point.x}" cy="${point.y}" r="3.5"><title>${point.count} inspections</title></circle>`).join('');
  $('#trend-chart').innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Daily inspection counts for the last ${span} days"><defs><linearGradient id="pm-fill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#754bf1" stop-opacity=".23"/><stop offset="1" stop-color="#754bf1" stop-opacity=".015"/></linearGradient></defs>${grid}<polygon class="chart-area" points="${area}"/><polyline class="chart-line" points="${line}"/>${labels}</svg>`;
}

function renderDefects() {
  const entries = Object.entries(state.summary?.defects_by_label || {}).sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((sum, [, count]) => sum + Number(count), 0);
  $('#defect-count').textContent = total.toLocaleString();
  if (!total) {
    $('#defect-donut').style.background = 'conic-gradient(#ececf4 0 100%)';
    $('#defect-legend').innerHTML = '<li class="loading">No defect findings recorded.</li>';
    return;
  }
  const colors = ['#ed4652', '#ffb22d', '#0f9fe3', '#8a4df3', '#26b66c', '#8490aa'];
  let cursor = 0;
  const segments = entries.map(([, count], index) => {
    const start = cursor; cursor += Number(count) / total * 100;
    return `${colors[index % colors.length]} ${start}% ${cursor}%`;
  });
  $('#defect-donut').style.background = `conic-gradient(${segments.join(',')})`;
  $('#defect-legend').innerHTML = entries.slice(0, 5).map(([label, count], index) => `<li style="--defect-color:${colors[index % colors.length]}"><i></i><span title="${safe(label)}">${safe(label)}</span><b>${Math.round(count / total * 100)}%</b></li>`).join('');
}

function filteredProducts() {
  const query = `${state.query} ${$('#table-search').value}`.trim().toLowerCase();
  return state.products.filter((product) => {
    const summaryInfo = productInspectionSummary(product.id);
    const latest = summaryInfo.latest;
    const category = categoryVisual((latest?.detected_category && latest.detected_category !== 'UNKNOWN') ? latest.detected_category : product.category).name;
    const searchable = [
      product.id, product.product_code, product.name, product.category, product.subcategory,
      product.product_type, product.material, product.defect_labels, product.critical_labels,
      latest?.product_name, latest?.detected_category, latest?.material, latest?.characteristics,
    ].filter(Boolean).join(' ').toLowerCase();
    const statusMatch = !state.status
      || (state.status === 'approved' ? summaryInfo.approvedCount > 0
        : state.status === 'processed' ? summaryInfo.totalScans > 0
        : summaryInfo.statusKey === state.status);
    return (!query || searchable.includes(query))
      && (!$('#category-filter').value || category === $('#category-filter').value)
      && (!state.threshold || (state.threshold === 'strict' ? product.conf_threshold >= .75 : product.conf_threshold < .75))
      && statusMatch;
  });
}

function updateFilters() {
  const current = $('#category-filter').value;
  const names = categories();
  $('#category-filter').innerHTML = '<option value="">All Categories</option>' + names.map((name) => `<option value="${safe(name)}">${safe(name)}</option>`).join('');
  if (names.includes(current)) $('#category-filter').value = current;
}

function updateSelectionControls(shown = [], list = filteredProducts()) {
  const pageCheckedCount = shown.filter((item) => state.selected.has(item.id)).length;
  const selectAllPage = $('#select-all');
  if (selectAllPage) {
    selectAllPage.disabled = !state.canDelete || shown.length === 0;
    selectAllPage.checked = shown.length > 0 && pageCheckedCount === shown.length;
    selectAllPage.indeterminate = pageCheckedCount > 0 && pageCheckedCount < shown.length;
  }
  const allCheckedCount = list.filter((item) => state.selected.has(item.id)).length;
  const selectAllFiltered = $('#select-all-filtered');
  if (selectAllFiltered) {
    selectAllFiltered.disabled = !state.canDelete || list.length === 0;
    selectAllFiltered.checked = list.length > 0 && allCheckedCount === list.length;
    selectAllFiltered.indeterminate = allCheckedCount > 0 && allCheckedCount < list.length;
  }
  const countEl = $('#selection-count');
  if (countEl) countEl.textContent = `${state.selected.size} selected${list.length ? ` (${list.length} total)` : ''}`;
  const clearBtn = $('#clear-selection-btn');
  if (clearBtn) clearBtn.hidden = state.selected.size === 0;
  const bulkBtn = $('#bulk-delete');
  if (bulkBtn) {
    bulkBtn.disabled = !state.canDelete || state.selected.size === 0;
    const span = bulkBtn.querySelector('span');
    if (span) span.textContent = state.selected.size ? `Delete Selected (${state.selected.size})` : 'Delete Selected';
  }
}

function renderTable() {
  const list = filteredProducts();
  const pages = Math.max(1, Math.ceil(list.length / state.pageSize));
  state.page = Math.min(state.page, pages);
  const start = (state.page - 1) * state.pageSize;
  const shown = list.slice(start, start + state.pageSize);
  const rows = shown.map((product) => {
    const summaryInfo = productInspectionSummary(product.id);
    const recent = summaryInfo.recent;
    const latest = summaryInfo.latest;
    const countDefects = defectCount(recent);
    const rate = recent.length ? (recent.filter((item) => ['FAIL', 'NEEDS_REVIEW'].includes(effectiveVerdict(item))).length / recent.length * 100) : null;
    const displayName = latest?.product_name || product.name;
    const displayCategory = (latest?.detected_category && latest.detected_category !== 'UNKNOWN') ? latest.detected_category : product.category;
    const visual = categoryVisual(displayCategory);
    const thumbPath = latest?.image_url || latest?.annotated_url;
    const thumbHref = thumbPath ? (/^https?:\/\//i.test(thumbPath) ? thumbPath : new URL(thumbPath, API_BASE).href) : '';
    const isActiveDetail = Number(state.selectedProductId) === Number(product.id);
    const isChecked = state.selected.has(product.id);
    return `<tr class="product-row${isActiveDetail ? ' selected' : ''}${isChecked ? ' checked-row' : ''}" data-product-id="${product.id}"><td><input class="row-select" type="checkbox" value="${product.id}" aria-label="Select ${safe(displayName)}" ${isChecked ? 'checked' : ''} ${state.canDelete ? '' : 'disabled'}></td><td class="product-id">${safe(product.product_code || `VS-P-${String(product.id).padStart(4, '0')}`)}</td><td><div class="product-name"><span class="product-thumb">${thumbHref ? `<img loading="lazy" src="${safe(thumbHref)}" alt="">` : visual.icon}</span>${safe(displayName)}</div></td><td><span class="category-pill"><i></i>${safe(displayCategory)}</span></td><td><span class="status-badge ${summaryInfo.statusKey}">${safe(summaryInfo.statusLabel)}</span></td><td>${recent.length.toLocaleString()} (${summaryInfo.approvedCount.toLocaleString()})</td><td>${countDefects.toLocaleString()}</td><td><span class="rate-pill${rate !== null && rate >= 20 ? ' high' : ''}">${rate === null ? '—' : `${rate.toFixed(1)}%`}</span></td><td class="threshold-cell">${Math.round(product.conf_threshold * 100)}%</td><td class="defect-label-cell" title="${safe(product.defect_labels || 'No defect labels')}">${safe(product.defect_labels || '—')}</td><td><div class="row-actions"><button class="icon-action" type="button" data-action="details" data-id="${product.id}" title="View product details" aria-label="View details for ${safe(displayName)}">◉</button><button class="icon-action" type="button" data-action="view" data-id="${product.id}" title="Manage original reference images" aria-label="Manage references for ${safe(displayName)}">⌕</button>${state.canEdit ? `<button class="icon-action" type="button" data-action="edit" data-id="${product.id}" title="Edit product" aria-label="Edit ${safe(displayName)}">✎</button><button class="icon-action" type="button" data-action="duplicate" data-id="${product.id}" title="Duplicate product" aria-label="Duplicate ${safe(displayName)}">▣</button>` : ''}${state.canDelete ? `<button class="icon-action delete row-delete-btn" type="button" data-action="delete" data-id="${product.id}" title="Delete product" aria-label="Delete ${safe(displayName)}">⌫ Delete</button>` : ''}</div></td></tr>`;
  }).join('');
  $('#product-rows').innerHTML = rows || `<tr><td colspan="11" class="empty-cell">${state.products.length ? 'No products match these filters.' : 'No product profiles yet. Add a product to get started.'}</td></tr>`;
  $('#result-count').textContent = list.length ? `Showing ${start + 1}–${Math.min(start + state.pageSize, list.length)} of ${list.length} products` : 'Showing 0 products';
  $('#page-number').textContent = `${state.page} / ${pages}`;
  $('#previous-page').disabled = state.page <= 1;
  $('#next-page').disabled = state.page >= pages;
  updateSelectionControls(shown, list);
  if (state.selectedProductId && !state.products.some((item) => Number(item.id) === Number(state.selectedProductId))) {
    closeProductDetails();
  }
}

async function showProductDetails(product) {
  const panel = $('#product-detail-panel');
  if (!panel || !product) return;
  state.selectedProductId = product.id;
  renderTable();

  const summaryInfo = productInspectionSummary(product.id);
  const latest = summaryInfo.latest;
  const displayName = latest?.product_name || product.name;
  const displayCategory = (latest?.detected_category && latest.detected_category !== 'UNKNOWN') ? latest.detected_category : (product.category || 'Uncategorized');
  const displayType = latest?.product_type || product.product_type || displayName;
  const displayMaterial = latest?.material || product.material || '';
  const visual = categoryVisual(displayCategory);
  const latestThumb = latest?.image_url || latest?.annotated_url;
  const thumbHost = $('#detail-thumb');
  if (latestThumb) {
    const imgUrl = /^https?:\/\//i.test(latestThumb) ? latestThumb : new URL(latestThumb, API_BASE).href;
    thumbHost.innerHTML = `<img src="${safe(imgUrl)}" alt="${safe(displayName)}">`;
  } else {
    thumbHost.textContent = visual.icon;
  }

  const confPct = latest?.category_confidence ? ` (${Math.round(Number(latest.category_confidence) * 100)}%)` : '';
  $('#detail-code').textContent = product.product_code || `VS-P-${String(product.id).padStart(4, '0')}`;
  $('#detail-category-pill').textContent = `${displayCategory}${confPct}`;
  const statusBadge = $('#detail-status-badge');
  statusBadge.textContent = summaryInfo.statusLabel;
  statusBadge.className = `status-badge ${summaryInfo.statusKey}`;

  $('#detail-name').textContent = displayName;
  $('#detail-subtitle').textContent = [
    displayType || 'Product profile',
    product.subcategory || displayCategory,
    displayMaterial ? `Material: ${displayMaterial}` : '',
    latest?.condition ? `Condition: ${latest.condition}` : '',
  ].filter(Boolean).join(' · ');

  const latestLink = latest
    ? `<a href="../inspection-results/?id=${latest.id}">VIS-${String(latest.id).padStart(6, '0')} (${safe(summaryInfo.latestVerdict)}) →</a>`
    : 'No inspections yet';
  const latestDate = latest?.created_at
    ? new Date(latest.created_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
    : '—';
  const refStatusText = latest?.matching?.reference_comparison_message || latest?.matching?.reference_comparison_status || '—';

  $('#detail-grid').innerHTML = [
    ['AI Product Name', safe(displayName)],
    ['Product Type', safe(displayType || 'Not specified')],
    ['Category', safe(`${displayCategory}${confPct}${product.subcategory ? ` / ${product.subcategory}` : ''}`)],
    ['Material', safe(displayMaterial || 'Not specified')],
    ['Product Condition', safe(latest?.condition || 'Not inspected')],
    ['Inspection Status', safe(`${summaryInfo.statusLabel} (${summaryInfo.approvedCount} approved / ${summaryInfo.totalScans} total)`)],
    ['Latest Inspection', latestLink],
    ['Last Inspected', safe(latestDate)],
    ['Shape & Structure', safe(latest?.shape_structure || '—')],
    ['Possible Usage', safe(latest?.usage || '—')],
    ['Suitability', safe(latest?.suitability || '—')],
    ['Reference Comparison', safe(refStatusText)],
    ['Manufacturer / Model', safe([product.manufacturer, product.model_number].filter(Boolean).join(' · ') || 'Not specified')],
    ['Confidence & Fail Rule', safe(`${Math.round(product.conf_threshold * 100)}% threshold · Fail ≥ ${product.fail_count}`)],
    ['Defect Labels', safe(product.defect_labels || 'None configured')],
    ['Critical Labels', safe(product.critical_labels || 'None configured')],
  ].map(([label, value]) => `<div class="detail-item"><small>${label}</small><strong>${value}</strong></div>`).join('');

  const analysisText = [latest?.view_consistency, latest?.characteristics].filter(Boolean).join(' ').trim();
  const analysisBox = $('#detail-ai-analysis');
  if (analysisBox) {
    analysisBox.innerHTML = `<small>AI Analysis &amp; Characteristics</small><p>${safe(analysisText || (latest ? 'AI analysis completed without additional notes.' : 'Run an inspection on this product to populate full AI analysis and characteristics.'))}</p>`;
  }

  const viewsHost = $('#detail-uploaded-views');
  if (viewsHost) {
    const viewItems = latest?.images?.length
      ? latest.images
      : (latest?.image_url ? [{ view_name: 'front', image_url: latest.image_url, annotated_url: latest.annotated_url, verdict: summaryInfo.latestVerdict }] : []);
    viewsHost.innerHTML = viewItems.length
      ? viewItems.map((view) => {
          const origUrl = view.image_url ? new URL(view.image_url, API_BASE).href : '';
          const annUrl = view.annotated_url ? new URL(view.annotated_url, API_BASE).href : origUrl;
          return `<article class="inspection-view-card"><div class="inspection-view-head"><span>${safe(String(view.view_name || 'front').toUpperCase())} VIEW</span><span>${safe(view.verdict || summaryInfo.latestVerdict || '')}</span></div><div class="inspection-view-pair"><figure><img src="${safe(origUrl)}" alt="Original ${safe(view.view_name)} image"><figcaption>Original Uploaded</figcaption></figure><figure><img src="${safe(annUrl)}" alt="Annotated ${safe(view.view_name)} image"><figcaption>AI Annotated Result</figcaption></figure></div></article>`;
        }).join('')
      : '<span class="loading">No Run Inspection images stored for this product yet.</span>';
  }

  const defectsHost = $('#detail-defects-list');
  if (defectsHost) {
    const defects = allDefectsForInspection(latest);
    if (!latest) {
      defectsHost.innerHTML = '<span class="loading">Run an inspection to view defect detection results.</span>';
    } else if (!defects.length) {
      defectsHost.innerHTML = `<div class="defect-finding-card"><div class="defect-finding-top"><span>No visible defects detected</span><span class="sev-pill Low">${safe(latest.condition || 'GOOD')}</span></div><div class="defect-finding-meta">Verdict: ${safe(summaryInfo.latestVerdict)} · Model: ${safe(latest.model_version || 'VisionSort AI')}</div></div>`;
    } else {
      defectsHost.innerHTML = defects.map((det) => {
        const sev = defectSeverityLabel(product, det);
        const pct = `${Math.round(Number(det.confidence || 0) * 100)}%`;
        const bbox = [det.x, det.y, det.w, det.h].map((v) => Math.round(Number(v || 0))).join(', ');
        return `<div class="defect-finding-card"><div class="defect-finding-top"><span>${safe(det.label)}</span><span class="sev-pill ${sev}">${safe(sev)}</span></div><div class="defect-finding-meta">View: <b>${safe(det.view_name || 'front')}</b> · Confidence: <b>${pct}</b><br>Bounding Box (x, y, w, h): (${bbox})</div></div>`;
      }).join('');
    }
  }

  $('#detail-edit-btn').hidden = !state.canEdit;
  $('#detail-delete-btn').hidden = !state.canDelete;
  $('#detail-refs-btn').onclick = () => openReferenceManager(product).catch((err) => setNotice(err.message || 'Could not load reference images.', true));
  $('#detail-edit-btn').onclick = () => openForm(product);
  $('#detail-delete-btn').onclick = () => deleteProduct(product);

  panel.hidden = false;
  panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

  const refsHost = $('#detail-refs-list');
  refsHost.innerHTML = '<span class="loading">Loading registered references…</span>';
  try {
    const references = await api(`/api/products/${product.id}/reference-images`);
    if (!latestThumb && references[0]?.image_url) {
      thumbHost.innerHTML = `<img src="${safe(new URL(references[0].image_url, API_BASE).href)}" alt="${safe(product.name)}">`;
    }
    refsHost.innerHTML = references.length
      ? references.map((item) => `<figure><img src="${safe(new URL(item.image_url, API_BASE).href)}" alt="${safe(item.view_name)} reference"><figcaption>${safe(item.image_scope)}${item.component_name ? ` · ${safe(item.component_name)}` : ''} · ${safe(item.view_name)} · <b>${item.verified ? 'Approved' : 'Pending Verification'}</b></figcaption>${state.canEdit ? `<div style="display:flex;gap:6px;margin-top:6px;justify-content:center;flex-wrap:wrap">${!item.verified ? `<button class="button button-primary" style="padding:4px 8px;font-size:11px" type="button" data-verify-ref="${item.id}">Approve Reference</button>` : ''}<button class="ref-delete-btn" type="button" data-delete-ref="${item.id}" title="Delete reference image">Delete</button></div>` : ''}</figure>`).join('')
      : '<span class="loading">No original reference images registered for this product yet.</span>';
    refsHost.querySelectorAll('[data-verify-ref]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await api(`/api/products/${product.id}/reference-images/${btn.dataset.verifyRef}/verify`, { method: 'PATCH' });
          setNotice('Reference image approved for future matching.');
          await showProductDetails(product);
        } catch (err) {
          setNotice(err.message || 'Could not approve reference image.', true);
        }
      });
    });
    refsHost.querySelectorAll('[data-delete-ref]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!confirm('Delete this reference image from storage and database?')) return;
        try {
          await api(`/api/products/${product.id}/reference-images/${btn.dataset.deleteRef}`, { method: 'DELETE' });
          setNotice('Reference image deleted.');
          await showProductDetails(product);
        } catch (err) {
          setNotice(err.message || 'Could not delete reference image.', true);
        }
      });
    });
  } catch {
    refsHost.innerHTML = '<span class="loading">Could not load reference images.</span>';
  }
}

function closeProductDetails() {
  state.selectedProductId = null;
  const panel = $('#product-detail-panel');
  if (panel) panel.hidden = true;
  document.querySelectorAll('#product-rows tr.selected').forEach((row) => row.classList.remove('selected'));
}

function refresh() {
  updateFilters();
  renderOverview();
  renderTable();
}

async function load() {
  $('#refresh-button').disabled = true;
  try {
    const results = await Promise.allSettled([
      api('/api/products'),
      api('/api/analytics/summary'),
      api('/api/inspections?limit=200'),
    ]);
    const failure = results.find((result) => result.status === 'rejected');
    if (failure) throw failure.reason;
    [state.products, state.summary, state.inspections] = results.map((result) => result.value);
    if (!Array.isArray(state.products) || !Array.isArray(state.inspections)) throw new Error('The product API returned an unexpected response.');
    const profile = await api('/api/auth/me');
    state.profile = profile;
    shell.applyShellData(profile, state.inspections);
    const role = (profile.role || '').toLowerCase();
    state.canEdit = ['admin', 'supervisor'].includes(role);
    state.canDelete = ['admin', 'supervisor', 'inspector'].includes(role);
    $('#add-product').hidden = !state.canEdit;
    $('#import-button').hidden = !state.canEdit;
    $('#bulk-delete').hidden = !state.canDelete;
    refresh();
    setNotice('Product data loaded from your VisionSort workspace.');
  } catch (error) {
    setNotice(error.message || 'Unable to load product data.', true);
    $('#product-rows').innerHTML = `<tr><td colspan="11" class="empty-cell">${safe(error.message || 'Unable to load product data.')}</td></tr>`;
    $('#category-grid').innerHTML = '<div class="category-empty">Categories could not be loaded.</div>';
  } finally {
    $('#refresh-button').disabled = false;
  }
}

function openForm(product = null) {
  const form = $('#product-form');
  form.reset();
  $('#dialog-message').textContent = '';
  $('#dialog-title').textContent = product ? 'Edit Product' : 'Add Product';
  form.elements.id.value = product?.id || '';
  form.elements.name.value = product?.name || '';
  form.elements.product_code.value = product?.product_code || '';
  form.elements.category.value = product?.category || '';
  form.elements.subcategory.value = product?.subcategory || '';
  form.elements.product_type.value = product?.product_type || '';
  form.elements.manufacturer.value = product?.manufacturer || '';
  form.elements.model_number.value = product?.model_number || '';
  form.elements.material.value = product?.material || '';
  form.elements.parent_product_id.value = product?.parent_product_id || '';
  form.elements.defect_labels.value = product?.defect_labels || '';
  form.elements.critical_labels.value = product?.critical_labels || '';
  form.elements.conf_threshold.value = product?.conf_threshold ?? .6;
  form.elements.fail_count.value = product?.fail_count ?? 2;
  $('#save-product').textContent = product ? 'Save Changes' : 'Save Product';
  $('#product-dialog').showModal();
}

async function openReferenceManager(product) {
  let dialog = $('#reference-dialog');
  if (!dialog) {
    dialog = document.createElement('dialog');
    dialog.id = 'reference-dialog';
    dialog.className = 'product-dialog';
    dialog.innerHTML = `<form id="reference-form"><div class="dialog-heading"><div><h2 id="reference-title">Reference images</h2><p>Register actual product images by category, angle, and component.</p></div><button type="button" class="close-dialog" id="reference-close">×</button></div><div id="reference-list" class="reference-list"></div><label class="form-field">Image scope<select name="image_scope"><option value="external">External product view</option><option value="internal">Internal component</option></select></label><label class="form-field" id="component-name-field" hidden>Component name<input name="component_name" maxlength="120" placeholder="Motherboard, processor, RAM, battery"></label><label class="form-field">View or angle<select name="view_name"><option>front</option><option>back</option><option>side</option><option>left</option><option>right</option><option>top</option><option>bottom</option><option>detail</option></select></label><label class="form-field">Original reference image<input name="file" type="file" accept="image/jpeg,image/png,image/webp" required></label><p class="dialog-message" id="reference-message" role="status"></p><div class="dialog-actions"><button class="button button-outline" type="button" id="reference-done">Done</button><button class="button button-primary" id="reference-upload" type="submit">Store Reference</button></div></form>`;
    document.body.append(dialog);
    $('#reference-close', dialog).onclick = () => dialog.close();
    $('#reference-done', dialog).onclick = () => dialog.close();
    $('#reference-form [name="image_scope"]', dialog).onchange = (event) => {
      const internal = event.target.value === 'internal';
      $('#component-name-field', dialog).hidden = !internal;
      $('#reference-form [name="component_name"]', dialog).required = internal;
    };
    $('#reference-form', dialog).onsubmit = async (event) => {
      event.preventDefault();
      const form = event.currentTarget, file = form.elements.file.files[0];
      if (!file) return;
      const data = new FormData();
      data.append('file', file); data.append('view_name', form.elements.view_name.value);
      data.append('image_scope', form.elements.image_scope.value);
      data.append('component_name', form.elements.component_name.value);
      $('#reference-upload', dialog).disabled = true;
      try {
        await api(`/api/products/${dialog.dataset.productId}/reference-images`, { method: 'POST', body: data });
        form.reset(); $('#component-name-field', dialog).hidden = true; form.elements.component_name.required = false;
        $('#reference-message', dialog).textContent = 'Reference image stored.';
        await loadReferenceList(dialog);
      } catch (error) { $('#reference-message', dialog).textContent = error.message; }
      finally { $('#reference-upload', dialog).disabled = false; }
    };
  }
  dialog.dataset.productId = product.id;
  const referenceForm = $('#reference-form', dialog);
  referenceForm.reset();
  $('#component-name-field', dialog).hidden = true;
  referenceForm.elements.component_name.required = false;
  $('#reference-title', dialog).textContent = `References · ${product.product_code ? `${product.product_code} · ` : ''}${product.name}`;
  $('#reference-message', dialog).textContent = state.canEdit ? '' : 'Reference uploads require supervisor or admin access.';
  $('#reference-form [name="view_name"]', dialog).disabled = !state.canEdit;
  $('#reference-form [name="image_scope"]', dialog).disabled = !state.canEdit;
  $('#reference-form [name="component_name"]', dialog).disabled = !state.canEdit;
  $('#reference-form [name="file"]', dialog).disabled = !state.canEdit;
  $('#reference-upload', dialog).hidden = !state.canEdit;
  await loadReferenceList(dialog);
  dialog.showModal();
}

async function loadReferenceList(dialog) {
  const pid = dialog.dataset.productId;
  const references = await api(`/api/products/${pid}/reference-images`);
  const listEl = $('#reference-list', dialog);
  listEl.innerHTML = references.length
    ? references.map((item) => `<figure><img src="${safe(new URL(item.image_url, API_BASE).href)}" alt="${safe(item.view_name)} reference"><figcaption>${safe(item.image_scope)}${item.component_name ? ` · ${safe(item.component_name)}` : ''} · ${safe(item.view_name)} · <b>${item.verified ? 'Approved' : 'Pending Verification'}</b></figcaption>${state.canEdit ? `<div style="display:flex;gap:6px;margin-top:6px;justify-content:center;flex-wrap:wrap">${!item.verified ? `<button class="button button-primary" style="padding:4px 8px;font-size:11px" type="button" data-verify-ref="${item.id}">Approve</button>` : ''}<button class="ref-delete-btn" type="button" data-delete-ref="${item.id}">Delete</button></div>` : ''}</figure>`).join('')
    : '<p>No original references are registered for this product yet.</p>';
  listEl.querySelectorAll('[data-verify-ref]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        await api(`/api/products/${pid}/reference-images/${btn.dataset.verifyRef}/verify`, { method: 'PATCH' });
        $('#reference-message', dialog).textContent = 'Reference image approved.';
        await loadReferenceList(dialog);
      } catch (err) {
        $('#reference-message', dialog).textContent = err.message || 'Could not approve reference image.';
      }
    });
  });
  listEl.querySelectorAll('[data-delete-ref]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm('Delete this reference image?')) return;
      try {
        await api(`/api/products/${pid}/reference-images/${btn.dataset.deleteRef}`, { method: 'DELETE' });
        $('#reference-message', dialog).textContent = 'Reference image deleted.';
        await loadReferenceList(dialog);
      } catch (err) {
        $('#reference-message', dialog).textContent = err.message || 'Could not delete reference image.';
      }
    });
  });
}

function productPayload(formData) {
  return {
    name: String(formData.get('name') || '').trim(),
    product_code: String(formData.get('product_code') || '').trim().toUpperCase() || null,
    category: String(formData.get('category') || '').trim(),
    subcategory: String(formData.get('subcategory') || '').trim(),
    product_type: String(formData.get('product_type') || '').trim(),
    manufacturer: String(formData.get('manufacturer') || '').trim(),
    model_number: String(formData.get('model_number') || '').trim(),
    material: String(formData.get('material') || '').trim(),
    parent_product_id: formData.get('parent_product_id') ? Number(formData.get('parent_product_id')) : null,
    defect_labels: String(formData.get('defect_labels') || '').trim(),
    critical_labels: String(formData.get('critical_labels') || '').trim(),
    conf_threshold: Number(formData.get('conf_threshold')),
    fail_count: Number(formData.get('fail_count')),
  };
}

function confirmCloseProductDialog() {
  if (!confirm('Are you sure you want to cancel?')) return;
  $('#dialog-message').textContent = '';
  $('#product-dialog').close('cancel');
}

async function saveProduct(event) {
  event.preventDefault();
  if (event.submitter?.value === 'cancel') {
    confirmCloseProductDialog();
    return;
  }
  if (!$('#product-form').reportValidity()) return;
  const form = $('#product-form'), id = form.elements.id.value, button = $('#save-product');
  button.disabled = true;
  try {
    await api(id ? `/api/products/${id}` : '/api/products', { method: id ? 'PUT' : 'POST', body: JSON.stringify(productPayload(new FormData(form))) });
    $('#product-dialog').close();
    setNotice(id ? 'Product profile updated.' : 'Product profile created.');
    await load();
  } catch (error) {
    $('#dialog-message').textContent = error.message || 'Could not save this product.';
  } finally {
    button.disabled = false;
  }
}

async function deleteProduct(product) {
  if (!confirm(`Delete “${product.name}”? This product profile will be removed.`)) return;
  try {
    await api(`/api/products/${product.id}`, { method: 'DELETE' });
    state.selected.delete(product.id);
    setNotice(`${product.name} deleted.`);
    await load();
  } catch (error) { setNotice(error.message || 'Could not delete this product.', true); }
}

function downloadCsv() {
  const headers = ['id', 'product_code', 'name', 'category', 'subcategory', 'product_type', 'manufacturer', 'model_number', 'material', 'parent_product_id', 'defect_labels', 'critical_labels', 'conf_threshold', 'fail_count'];
  const quote = (value) => `"${String(value ?? '').replaceAll('"', '""')}"`;
  const csv = [headers.join(','), ...state.products.map((product) => headers.map((key) => quote(product[key])).join(','))].join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a'); link.href = url; link.download = 'visionsort-products.csv'; link.click(); URL.revokeObjectURL(url);
}

function parseCsv(text) {
  const rows = []; let row = [], cell = '', quoted = false;
  for (let index = 0; index < text.length; index++) {
    const char = text[index], next = text[index + 1];
    if (char === '"' && quoted && next === '"') { cell += '"'; index++; }
    else if (char === '"') quoted = !quoted;
    else if (char === ',' && !quoted) { row.push(cell); cell = ''; }
    else if ((char === '\n' || char === '\r') && !quoted) {
      if (char === '\r' && next === '\n') index++;
      row.push(cell); if (row.some((value) => value.trim())) rows.push(row); row = []; cell = '';
    } else cell += char;
  }
  row.push(cell); if (row.some((value) => value.trim())) rows.push(row);
  if (rows.length < 2) throw new Error('CSV must include a header row and at least one product.');
  const headers = rows.shift().map((value) => value.trim().toLowerCase().replace(/[\s-]+/g, '_'));
  return rows.map((values) => Object.fromEntries(headers.map((header, index) => [header, values[index] || ''])));
}

async function importCsv(file) {
  try {
    const rows = parseCsv(await file.text());
    let imported = 0, failures = [];
    for (const row of rows) {
      try {
        await api('/api/products', { method: 'POST', body: JSON.stringify({
          name: String(row.name || row.product_name || '').trim(),
          product_code: String(row.product_code || row.sku || '').trim().toUpperCase() || null,
          category: String(row.category || '').trim(),
          subcategory: String(row.subcategory || '').trim(),
          product_type: String(row.product_type || '').trim(),
          manufacturer: String(row.manufacturer || '').trim(),
          model_number: String(row.model_number || '').trim(),
          material: String(row.material || '').trim(),
          parent_product_id: row.parent_product_id ? Number(row.parent_product_id) : null,
          defect_labels: String(row.defect_labels || '').trim(),
          critical_labels: String(row.critical_labels || '').trim(),
          conf_threshold: Number(row.conf_threshold || .6),
          fail_count: Number(row.fail_count || 2),
        }) });
        imported++;
      } catch (error) { failures.push(error.message); }
    }
    setNotice(`${imported} product${imported === 1 ? '' : 's'} imported.${failures.length ? ` ${failures.length} row(s) skipped: ${failures[0]}` : ''}`, failures.length > 0 && imported === 0);
    await load();
  } catch (error) { setNotice(error.message, true); }
  finally { $('#import-file').value = ''; }
}

$('#add-product').addEventListener('click', () => openForm());
$('#cancel-dialog').addEventListener('click', confirmCloseProductDialog);
$('#close-dialog').addEventListener('click', confirmCloseProductDialog);
$('#product-dialog').addEventListener('cancel', (event) => {
  event.preventDefault();
  confirmCloseProductDialog();
});
$('#detail-close-btn').addEventListener('click', closeProductDetails);
$('#product-form').addEventListener('submit', saveProduct);
$('#export-button').addEventListener('click', downloadCsv);
$('#import-button').addEventListener('click', () => $('#import-file').click());
$('#import-file').addEventListener('change', (event) => { if (event.target.files[0]) importCsv(event.target.files[0]); });
$('#refresh-button').addEventListener('click', load);
$('#table-search').addEventListener('input', () => { $('#search').value = $('#table-search').value; state.page = 1; renderTable(); });
$('#status-filter').addEventListener('change', (event) => { state.status = event.target.value; state.page = 1; renderTable(); });
$('#category-filter').addEventListener('change', (event) => { state.category = event.target.value; state.page = 1; renderOverview(); renderTable(); });
$('#threshold-filter').addEventListener('change', (event) => { state.threshold = event.target.value; state.page = 1; renderTable(); });
$('#trend-range').addEventListener('change', (event) => { state.range = Number(event.target.value); renderTrend(); });
$('#page-size').addEventListener('change', (event) => { state.pageSize = Number(event.target.value); state.page = 1; renderTable(); });
$('#previous-page').addEventListener('click', () => { state.page--; renderTable(); });
$('#next-page').addEventListener('click', () => { state.page++; renderTable(); });
$('#select-all').addEventListener('change', (event) => {
  if (!state.canDelete) return;
  const visible = filteredProducts().slice((state.page - 1) * state.pageSize, state.page * state.pageSize);
  visible.forEach((product) => event.target.checked ? state.selected.add(product.id) : state.selected.delete(product.id));
  renderTable();
});
$('#select-all-filtered')?.addEventListener('change', (event) => {
  if (!state.canDelete) return;
  filteredProducts().forEach((product) => event.target.checked ? state.selected.add(product.id) : state.selected.delete(product.id));
  renderTable();
});
$('#clear-selection-btn')?.addEventListener('click', () => {
  state.selected.clear();
  renderTable();
});
$('#product-rows').addEventListener('change', (event) => {
  if (!event.target.matches('.row-select')) return;
  const id = Number(event.target.value);
  event.target.checked ? state.selected.add(id) : state.selected.delete(id);
  renderTable();
});
$('#product-rows').addEventListener('click', async (event) => {
  if (event.target.closest('input[type="checkbox"]')) return;
  const button = event.target.closest('[data-action]');
  if (button) {
    const product = state.products.find((item) => item.id === Number(button.dataset.id));
    if (!product) return;
    if (button.dataset.action === 'details') showProductDetails(product);
    if (button.dataset.action === 'edit') openForm(product);
    if (button.dataset.action === 'delete') deleteProduct(product);
    if (button.dataset.action === 'view') {
      openReferenceManager(product).catch((error) => setNotice(error.message || 'Could not load reference images.', true));
    }
    if (button.dataset.action === 'duplicate') openForm({ ...product, id: '', name: `${product.name} copy` });
    return;
  }
  const row = event.target.closest('tr[data-product-id]');
  if (!row) return;
  const product = state.products.find((item) => item.id === Number(row.dataset.productId));
  if (product) showProductDetails(product);
});
$('#bulk-delete').addEventListener('click', async () => {
  const selected = state.products.filter((product) => state.selected.has(product.id));
  if (!selected.length || !confirm(`Delete ${selected.length} selected product profile(s) and their associated inspections/images?`)) return;
  const ids = selected.map((product) => product.id);
  let deleted = 0;
  const errors = [];
  try {
    const res = await api('/api/products/bulk-delete', { method: 'POST', body: JSON.stringify({ ids }) });
    const removed = res?.deleted_ids || ids;
    deleted = res?.deleted ?? removed.length;
    removed.forEach((id) => state.selected.delete(id));
  } catch (bulkError) {
    for (const product of selected) {
      try { await api(`/api/products/${product.id}`, { method: 'DELETE' }); state.selected.delete(product.id); deleted++; }
      catch (error) { errors.push(error.message || bulkError.message); }
    }
  }
  setNotice(`${deleted} product profile(s) deleted.${errors.length ? ` ${errors.length} failed: ${errors[0]}` : ''}`, errors.length > 0 && deleted === 0);
  await load();
});
$('#category-grid').addEventListener('click', (event) => {
  const card = event.target.closest('[data-category]'); if (!card) return;
  state.category = state.category === card.dataset.category ? '' : card.dataset.category;
  $('#category-filter').value = state.category;
  state.page = 1; renderOverview(); renderTable();
  $('#inventory').scrollIntoView({ behavior: 'smooth', block: 'start' });
});

shell.hydrate().catch(() => {});
load();
