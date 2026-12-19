import { API_BASE, api, escapeHtml, setMessage } from '../shared/api.js';
import { initSharedShell } from '../shared/shell.js?v=12';

const $ = (selector) => document.querySelector(selector);
const safe = (value) => escapeHtml(value?.message || value);

const shell = initSharedShell({
  helpTitle: 'Image Inspection guide',
  helpBody: 'Upload or capture a product image, optionally choose a product profile, then run inspection against registered original references.',
  helpLinkHref: '../dashboard/',
  helpLinkText: 'Back to Dashboard →',
});

const DEFAULT_CRITERIA = [
  'Surface crack / scratch',
  'Deformation (shape)',
  'Cap defect (missing / loose)',
  'Contamination / foreign object',
];

let products = [];
let chosenFiles = [];
let viewFileMap = new Map();
let viewStoredMap = new Map();
let categoryConfigs = [];
let sideViewIds = ['side'];
let automaticCategoryConfirmed = false;
let categoryCheckPromise = Promise.resolve();
const pendingUploads = new Set();
let viewPreviewUrls = new Map();
let preprocessEnabled = false;
let cameraStream = null;
let currentMode = 'upload';

const previewEmpty = $('#preview-empty');
const combinedGrid = $('#combined-preview-grid');
const categorySelect = $('#category-select');
const productSelect = $('#product-select');

function currentViewNames() { return ['front', 'back', ...sideViewIds]; }
function viewLabel(view) {
  if (view === 'front') return 'Front View';
  if (view === 'back') return 'Back View';
  const number = view === 'side' ? 1 : Number(view.slice(5)) || 1;
  return `Side View ${number}`;
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return '—';
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function removeSingleView(view) {
  const stored = viewStoredMap.get(view);
  if (stored?.id) {
    api(`/api/uploads/${encodeURIComponent(stored.id)}`, { method: 'DELETE' }).catch(() => {});
  }
  viewStoredMap.delete(view);
  if (viewPreviewUrls.has(view)) URL.revokeObjectURL(viewPreviewUrls.get(view));
  viewPreviewUrls.delete(view);
  viewFileMap.delete(view);
  if (view.startsWith('side-') && sideViewIds.includes(view)) {
    sideViewIds = sideViewIds.filter(item => item !== view);
  }
  syncViewFiles();
  renderViewSlots();
  updateSelectedPreview();
  if (currentViewNames().some(name => hasView(name))) {
    analyzeAllViewsTogether();
  } else {
    resetAiAssistantBox();
  }
}

function resetAiAssistantBox() {
  const box = $('#ai-assistant-box');
  if (box) box.hidden = true;
  $('#ai-product-name').textContent = '—';
  $('#ai-category-type').textContent = '—';
  $('#ai-material').textContent = '—';
  if ($('#ai-shape-structure')) $('#ai-shape-structure').textContent = '—';
  if ($('#ai-usage')) $('#ai-usage').textContent = '—';
  $('#ai-characteristics').textContent = '—';
}

function renderCombinedPreview() {
  const activeViews = currentViewNames().filter(view => hasView(view));
  const countPill = $('#preview-count');
  if (countPill) countPill.textContent = `${activeViews.length} ${activeViews.length === 1 ? 'view' : 'views'}`;

  if (!activeViews.length) {
    if (combinedGrid) {
      combinedGrid.hidden = true;
      combinedGrid.innerHTML = '';
    }
    if (previewEmpty) previewEmpty.hidden = false;
    $('#preview-name').textContent = 'No images uploaded';
    $('#preview-specs').textContent = 'Each uploaded angle appears in its own section above';
    return;
  }

  if (previewEmpty) previewEmpty.hidden = true;
  if (combinedGrid) {
    combinedGrid.hidden = false;
    combinedGrid.innerHTML = activeViews.map((view) => {
      const info = viewDisplayInfo(view);
      const label = viewLabel(view);
      const inputId = `image-${view}`;
      return `
        <article class="preview-tile" data-preview-view="${safe(view)}">
          <div class="preview-tile-head">
            <span>${safe(label)}</span>
            <div class="preview-tile-actions">
              <button type="button" class="tile-btn" data-tile-expand="${safe(view)}" title="Expand ${safe(label)}" aria-label="Expand ${safe(label)}">⛶</button>
              <label class="tile-btn" for="${inputId}" title="Replace ${safe(label)}" aria-label="Replace ${safe(label)}">✎</label>
              <button type="button" class="tile-btn remove" data-tile-remove="${safe(view)}" title="Remove ${safe(label)}" aria-label="Remove ${safe(label)}">×</button>
            </div>
          </div>
          <div class="preview-tile-media" data-tile-expand="${safe(view)}">
            <img src="${safe(info?.src || '')}" alt="${safe(label)} preview">
          </div>
          <div class="preview-tile-foot">${safe(info?.name || label)}${info?.size ? ` · ${formatBytes(info.size)}` : ''}</div>
        </article>`;
    }).join('');

    combinedGrid.querySelectorAll('[data-tile-expand]').forEach((el) => {
      el.addEventListener('click', () => {
        const info = viewDisplayInfo(el.dataset.tileExpand);
        if (!info?.src) return;
        $('#lightbox-img').src = info.src;
        $('#lightbox').hidden = false;
      });
    });
    combinedGrid.querySelectorAll('[data-tile-remove]').forEach((btn) => {
      btn.addEventListener('click', () => removeSingleView(btn.dataset.tileRemove));
    });
  }

  const totalBytes = activeViews.reduce((sum, view) => sum + (viewDisplayInfo(view)?.size || 0), 0);
  $('#preview-name').textContent = activeViews.map(v => viewLabel(v)).join(' · ');
  $('#preview-specs').textContent = `${activeViews.length} angle${activeViews.length === 1 ? '' : 's'} ready${totalBytes ? ` · ${formatBytes(totalBytes)} total` : ''}`;
}

async function analyzeAllViewsTogether() {
  const activeViews = currentViewNames().filter(view => hasView(view));
  const box = $('#ai-assistant-box');
  if (!activeViews.length) {
    resetAiAssistantBox();
    return;
  }
  if (box) box.hidden = false;
  $('#ai-status-badge').textContent = `Analyzing ${activeViews.length} view${activeViews.length === 1 ? '' : 's'}…`;

  const storedIds = {};
  const unstoredFiles = [];
  const unstoredNames = [];
  activeViews.forEach((v) => {
    if (viewStoredMap.has(v)) {
      storedIds[v] = viewStoredMap.get(v).id;
    } else if (viewFileMap.has(v)) {
      unstoredFiles.push(viewFileMap.get(v));
      unstoredNames.push(v);
    }
  });

  const form = new FormData();
  if (Object.keys(storedIds).length) {
    form.append('uploaded_image_ids', JSON.stringify(storedIds));
  }
  if (unstoredFiles.length) {
    unstoredFiles.forEach((file) => form.append('files', file));
    form.append('image_views', JSON.stringify(unstoredNames));
  }

  try {
    const res = await api('/api/inspections/analyze-views', { method: 'POST', body: form, timeoutMs: 75000 });
    const statusEl = $('#category-detection-status');
    const isClassified = res.status === 'classified';
    automaticCategoryConfirmed = isClassified;

    $('#ai-product-name').textContent = res.product_name || (isClassified ? res.product_type : 'Unidentified (verify manually)');
    $('#ai-category-type').textContent = [res.category, res.product_type].filter(Boolean).join(' · ') || 'UNKNOWN';
    $('#ai-material').textContent = res.material_note || res.material || 'Not visually confirmed';
    if ($('#ai-shape-structure')) $('#ai-shape-structure').textContent = res.shape_structure || '—';
    if ($('#ai-usage')) $('#ai-usage').textContent = res.usage || '—';
    $('#ai-characteristics').textContent = [res.view_consistency, res.characteristics || res.details].filter(Boolean).join(' ') || '—';
    $('#ai-status-badge').textContent = isClassified
      ? `${Math.round((res.confidence || 0) * 100)}% match`
      : 'Needs review';

    if (isClassified) {
      const config = categoryConfigs.find(item => item.key === res.category_key || item.name === res.category);
      const detectedLabel = (res.category || '').trim();
      const matchOption = [...categorySelect.options].find((opt) => {
        const val = opt.value.toLowerCase();
        if (val === detectedLabel.toLowerCase() || (config && val === config.name.toLowerCase())) return true;
        return Boolean(config?.key.split('-').some(part => part.length > 3 && val.includes(part)));
      });
      if (matchOption) {
        categorySelect.value = matchOption.value;
      } else if (detectedLabel && detectedLabel !== 'UNKNOWN') {
        const dynamicOpt = document.createElement('option');
        dynamicOpt.value = detectedLabel;
        dynamicOpt.textContent = detectedLabel;
        categorySelect.append(dynamicOpt);
        categorySelect.value = detectedLabel;
      }
      const detectedTokens = `${res.product_name || ''} ${res.product_type || ''}`.toLowerCase();
      const matchedProduct = products.find((item) => {
        const pname = (item.name || '').toLowerCase();
        return pname && (detectedTokens.includes(pname) || pname.includes((res.product_type || '').toLowerCase()));
      });
      populateProductsForCategory(categorySelect.value, matchedProduct ? matchedProduct.id : null);
      if (statusEl) {
        statusEl.textContent = `AI Assistant (${res.view_count} views): ${res.product_name || res.product_type} · ${res.category}${res.material ? ` · ${res.material}` : ''}.`;
      }
    } else if (statusEl) {
      statusEl.textContent = res.message || `Analyzed ${res.view_count} view(s): ${res.characteristics || 'Verification needed.'}`;
    }
  } catch (err) {
    $('#ai-status-badge').textContent = 'Unavailable';
    const statusEl = $('#category-detection-status');
    if (statusEl) statusEl.textContent = err?.message || 'AI Assistant could not analyze these views.';
  }
}

async function runQualityCheck(file) {
  const strip = $('#quality-strip');
  if (!file) {
    strip.hidden = true;
    strip.textContent = '';
    return;
  }
  strip.hidden = false;
  strip.textContent = 'Checking image quality…';
  try {
    const form = new FormData();
    form.append('file', file);
    const q = await api('/api/inspections/quality', { method: 'POST', body: form });
    strip.textContent = `Quality: ${q.width}×${q.height} · Brightness ${q.brightness} · Sharpness ${q.sharpness} · ${q.ok ? 'Ready' : 'Review image quality'}`;
  } catch {
    strip.hidden = true;
  }
}

function hasView(view) {
  return viewFileMap.has(view) || viewStoredMap.has(view);
}

function viewDisplayInfo(view) {
  const stored = viewStoredMap.get(view);
  const file = viewFileMap.get(view);
  if (stored) {
    return {
      name: stored.original_filename || `${view}.jpg`,
      size: stored.file_size || 0,
      src: viewPreviewUrls.get(view) || `${API_BASE}${stored.image_url}`,
      stored,
    };
  }
  if (file) {
    return {
      name: file.name,
      size: file.size,
      src: viewPreviewUrls.get(view) || '',
      stored: null,
    };
  }
  return null;
}

async function persistViewUpload(view, file) {
  const prev = viewStoredMap.get(view);
  if (prev?.id) {
    api(`/api/uploads/${encodeURIComponent(prev.id)}`, { method: 'DELETE' }).catch(() => {});
  }
  const form = new FormData();
  form.append('file', file);
  form.append('view_name', view);
  form.append('run_analysis', 'false');
  const saved = await api('/api/uploads', { method: 'POST', body: form });
  viewStoredMap.set(view, saved);
  if (saved.quality) {
    const q = saved.quality;
    const strip = $('#quality-strip');
    strip.hidden = false;
    strip.textContent = `${viewLabel(view)} saved · Quality: ${q.width}×${q.height} · Brightness ${q.brightness} · Sharpness ${q.sharpness} · ${q.ok ? 'Ready' : 'Review image quality'}`;
  }
  renderViewSlots();
  renderCombinedPreview();
  await analyzeAllViewsTogether();
  return saved;
}

function renderViewSlots() {
  const host = $('#view-slots');
  if (!host) return;
  host.innerHTML = currentViewNames().map((view) => {
    const info = viewDisplayInfo(view);
    const required = view === 'front' || view === 'back';
    const title = viewLabel(view);
    const inputId = `image-${view}`;
    const preview = info
      ? `<img src="${safe(info.src)}" alt="Selected ${safe(title)} preview">`
      : `<span>${safe(title)}<br>Click to select</span>`;
    return `<section class="angle-upload${info ? ' has-file' : ''}"><h3>${safe(title)} ${required ? '<span class="angle-required">Required *</span>' : '<span class="angle-optional">Optional</span>'}</h3><label class="view-preview-box" for="${inputId}" aria-label="Choose ${safe(title)} image">${preview}</label><input id="${inputId}" class="angle-file-input" type="file" accept="image/jpeg,image/png,image/webp" data-view="${safe(view)}" aria-label="Upload ${safe(title)} image"><label class="view-upload-btn" for="${inputId}">${info ? 'Replace' : 'Upload'} ${safe(title)}</label><div class="angle-upload-actions">${info || (!required && sideViewIds.length > 1) ? `<button class="view-remove" type="button" data-remove-view="${safe(view)}" aria-label="Remove ${safe(title)}">Remove</button>` : ''}</div>${info ? `<small class="angle-file-name">${safe(info.name)}${info.stored ? ' ✓' : ''}</small>` : ''}</section>`;
  }).join('') + '<button type="button" class="add-side-view" id="add-side-view" aria-label="Add another Side View">+ Add More</button>';
  host.querySelectorAll('input[data-view]').forEach(input => input.addEventListener('change', () => {
    const image = input.files?.[0];
    if (!image) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(image.type)) {
      input.value = '';
      return setMessage($('#msg'), 'Choose a JPEG, PNG, or WebP image for this view.', true);
    }
    if (image.size > 10 * 1024 * 1024) return setMessage($('#msg'), `${image.name} exceeds the 10 MB upload limit.`, true);
    const view = input.dataset.view;
    if (viewPreviewUrls.has(view)) URL.revokeObjectURL(viewPreviewUrls.get(view));
    viewFileMap.set(view, image);
    viewPreviewUrls.set(view, URL.createObjectURL(image));
    syncViewFiles();
    renderViewSlots();
    updateSelectedPreview();
    setMessage($('#msg'), `Saving ${viewLabel(view)} to backend…`);
    const uploadPromise = persistViewUpload(view, image)
      .then(() => setMessage($('#msg'), `${viewLabel(view)} saved and analyzed.`))
      .catch((err) => setMessage($('#msg'), err.message || 'Backend upload failed.', true))
      .finally(() => pendingUploads.delete(uploadPromise));
    pendingUploads.add(uploadPromise);
    categoryCheckPromise = uploadPromise;
  }));
  host.querySelectorAll('[data-remove-view]').forEach(button => button.addEventListener('click', event => {
    removeSingleView(event.currentTarget.dataset.removeView);
  }));
  host.querySelector('#add-side-view')?.addEventListener('click', () => {
    let number = sideViewIds.length + 1;
    let nextId = `side-${number}`;
    while (sideViewIds.includes(nextId)) nextId = `side-${++number}`;
    sideViewIds.push(nextId);
    renderViewSlots();
  });
  const nextCameraView = currentViewNames().find(view => !hasView(view));
  $('#snap-btn').textContent = nextCameraView ? `Capture ${viewLabel(nextCameraView)}` : 'All Views Captured';
}

function syncViewFiles() {
  const order = currentViewNames().filter(name => hasView(name));
  chosenFiles = order.map(name => viewFileMap.get(name) || viewStoredMap.get(name));
}

function updateSelectedPreview() {
  renderCombinedPreview();
  const firstView = currentViewNames().find(view => hasView(view));
  if (!firstView) {
    $('#quality-strip').hidden = true;
    return;
  }
  if (viewFileMap.get(firstView)) runQualityCheck(viewFileMap.get(firstView));
}

async function autoClassifyFirst(file) {
  if (!file) return;
  const status = $('#category-detection-status');
  if (status) status.textContent = 'Identifying product and category from the uploaded image…';
  const form = new FormData();
  form.append('file', file);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 16000);
  try {
    const prediction = await api('/api/inspections/classify', { method: 'POST', body: form, signal: controller.signal });
    automaticCategoryConfirmed = prediction.status === 'classified';
    if (automaticCategoryConfirmed) {
      const config = categoryConfigs.find(item => item.key === prediction.category_key);
      const categoryProduct = products.find(item => item.category === config?.name || config?.key.split('-').some(part => part.length > 3 && item.category.toLowerCase().includes(part)));
      if (categoryProduct) { categorySelect.value = categoryProduct.category; populateProductsForCategory(categoryProduct.category); }
      const details = [prediction.product_name || prediction.product_type, prediction.category, prediction.material].filter(Boolean).join(' · ');
      if (status) status.textContent = `Identified: ${details} (${Math.round((prediction.confidence || 0) * 100)}% confidence)${prediction.characteristics ? ` — ${prediction.characteristics}` : ''}.`;
    } else if (status) {
      const charText = prediction.characteristics ? ` Visual traits: ${prediction.characteristics}.` : '';
      status.textContent = `${prediction.product_name || prediction.category}${prediction.product_type ? ` · ${prediction.product_type}` : ''}.${charText} ${prediction.message || ''}`;
    }
  } catch (error) {
    automaticCategoryConfirmed = false;
    if (status) status.textContent = `${error.name === 'AbortError' ? 'Identification timed out.' : error.message} Product matching uses registered references or selected profile.`;
  } finally {
    clearTimeout(timer);
  }
}

function beginAutoClassification(file) {
  categoryCheckPromise = autoClassifyFirst(file);
  return categoryCheckPromise;
}

function renderCriteria(product) {
  const raw = (product?.defect_labels || '')
    .split(',')
    .map((label) => label.trim())
    .filter(Boolean);
  const items = raw.length ? raw : DEFAULT_CRITERIA;
  $('#criteria-list').innerHTML = items
    .map((label) => `<li><i>✓</i><span>${safe(label)}</span></li>`)
    .join('');
}

function populateProductsForCategory(category, preferredId = null) {
  const matching = products.filter((p) => (p.category || 'General') === category);
  const list = matching.length ? matching : products;
  productSelect.innerHTML = '<option value="">Identify from reference images</option>' + list
    .map((p) => `<option value="${p.id}">${safe(p.name)}</option>`)
    .join('');
  if (preferredId && list.some((p) => p.id === preferredId)) {
    productSelect.value = String(preferredId);
  }
  const selected = products.find((p) => String(p.id) === productSelect.value);
  renderCriteria(selected);
  const normalized = (category || '').toLowerCase();
  const config = categoryConfigs.find(item => item.key.split('-').some(part => part.length > 3 && normalized.includes(part)));
  syncViewFiles();
  renderViewSlots();
  const modelStatus = $('#model-status');
  if (modelStatus) modelStatus.textContent = config?.model_status || 'Category model selected automatically; simulated fallback is used when weights are not installed.';
}

function populateSetupFromProducts() {
  if (!products.length) {
    categorySelect.innerHTML = '<option value="Plastic products">Bottle &amp; Container</option>';
    productSelect.innerHTML = '<option value="">Plastic Bottle (500 ml)</option>';
    renderCriteria(null);
    renderViewSlots();
    return;
  }
  const categories = [...new Set(products.map((p) => p.category || 'General'))];
  categorySelect.innerHTML = categories
    .map((cat) => `<option value="${safe(cat)}">${safe(cat)}</option>`)
    .join('');
  const initialCat = categories[0];
  categorySelect.value = initialCat;
  populateProductsForCategory(initialCat);
}

function switchMode(mode) {
  currentMode = mode;
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    const isActive = btn.dataset.mode === mode;
    btn.classList.toggle('active', isActive);
    btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
  });

  const isCamera = mode === 'camera';
  $('#pane-upload').hidden = isCamera;
  $('#pane-camera').hidden = !isCamera;
  if (!isCamera) stopCamera();
}

function stopCamera() {
  if (!cameraStream) return;
  cameraStream.getTracks().forEach((track) => track.stop());
  cameraStream = null;
  const video = $('#video');
  if (video) {
    video.srcObject = null;
    video.hidden = true;
  }
  const placeholder = $('#camera-placeholder');
  if (placeholder) placeholder.hidden = false;
  const snapBtn = $('#snap-btn');
  if (snapBtn) snapBtn.disabled = true;
  const camBtn = $('#camera-btn');
  if (camBtn) camBtn.textContent = 'Start Camera';
}

function canvasBlob(blob, applyPreprocess) {
  return new Promise((resolve, reject) => {
    const im = new Image();
    const objectUrl = URL.createObjectURL(blob);
    im.onload = () => {
      URL.revokeObjectURL(objectUrl);
      const scale = applyPreprocess ? Math.min(1, 1600 / Math.max(im.width, im.height)) : 1;
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(im.width * scale));
      canvas.height = Math.max(1, Math.round(im.height * scale));
      const ctx = canvas.getContext('2d');
      if (applyPreprocess) ctx.filter = 'contrast(1.08)';
      ctx.drawImage(im, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((out) => (out ? resolve(out) : reject(new Error('Unable to prepare image'))), 'image/jpeg', 0.92);
    };
    im.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error('Unable to read image'));
    };
    im.src = objectUrl;
  });
}

function renderRecentInspections(inspections) {
  const container = $('#recent-items');
  if (!container) return;
  if (!Array.isArray(inspections) || !inspections.length) {
    container.innerHTML = '<p class="empty-recent">Completed inspections will appear here.</p>';
    return;
  }
  const productById = new Map(products.map((p) => [p.id, p]));
  container.innerHTML = inspections.slice(0, 5).map((item) => {
    const prod = productById.get(item.product_id);
    const rawUrl = item.annotated_url || item.image_url || '';
    const imgUrl = rawUrl ? (/^https?:\/\//i.test(rawUrl) ? rawUrl : `${API_BASE}${rawUrl.startsWith('/') ? '' : '/'}${rawUrl}`) : '';
    const label = item.verdict === 'NEEDS_REVIEW' ? 'REVIEW' : item.verdict;
    return `
      <a class="recent-card" href="../inspection-results/?id=${item.id}">
        ${imgUrl ? `<img src="${safe(imgUrl)}" alt="Inspection #${item.id}">` : ''}
        <div>
          <strong>VIS-${String(item.id).padStart(6, '0')}</strong>
          <p>${safe(item.product_name || prod?.name || item.product_type || `Product #${item.product_id}`)}</p>
          <span class="verdict-pill ${safe(item.verdict)}">${safe(label)}</span>
        </div>
      </a>`;
  }).join('');
}

document.querySelectorAll('.tab-btn').forEach((btn) => {
  btn.addEventListener('click', () => switchMode(btn.dataset.mode));
});

$('#camera-btn').addEventListener('click', async () => {
  if (cameraStream) {
    stopCamera();
    return;
  }
  try {
    cameraStream = await navigator.mediaDevices.getUserMedia({ video: true });
    const video = $('#video');
    video.srcObject = cameraStream;
    video.hidden = false;
    $('#camera-placeholder').hidden = true;
    $('#snap-btn').disabled = false;
    $('#camera-btn').textContent = 'Stop Camera';
  } catch {
    setMessage($('#msg'), 'Camera unavailable. Use image upload instead.', true);
  }
});

$('#snap-btn').addEventListener('click', () => {
  const video = $('#video');
  if (!video.videoWidth) return;
  const canvas = document.createElement('canvas');
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext('2d').drawImage(video, 0, 0);
  canvas.toBlob((blob) => {
    if (!blob) return;
    const file = new File([blob], 'camera-capture.jpg', { type: 'image/jpeg' });
    const target = currentViewNames().find(view => !hasView(view));
    if (!target) return setMessage($('#msg'), 'Add another Side View box or replace an existing view before capturing another.', true);
    viewFileMap.set(target, file);
    if (viewPreviewUrls.has(target)) URL.revokeObjectURL(viewPreviewUrls.get(target));
    viewPreviewUrls.set(target, URL.createObjectURL(file));
    syncViewFiles(); renderViewSlots(); updateSelectedPreview();
    const snapUpload = persistViewUpload(target, file)
      .catch((err) => setMessage($('#msg'), err.message, true))
      .finally(() => pendingUploads.delete(snapUpload));
    pendingUploads.add(snapUpload);
    categoryCheckPromise = snapUpload;
  }, 'image/jpeg', 0.92);
});


$('#lightbox-close').addEventListener('click', () => { $('#lightbox').hidden = true; });
$('#lightbox').addEventListener('click', (event) => {
  if (event.target.id === 'lightbox') $('#lightbox').hidden = true;
});

function clearSelection() {
  for (const stored of viewStoredMap.values()) {
    if (stored?.id) {
      api(`/api/uploads/${encodeURIComponent(stored.id)}`, { method: 'DELETE' }).catch(() => {});
    }
  }
  viewStoredMap.clear();
  chosenFiles = [];
  viewFileMap.clear();
  sideViewIds = ['side'];
  for (const url of viewPreviewUrls.values()) URL.revokeObjectURL(url);
  viewPreviewUrls.clear();
  renderCombinedPreview();
  resetAiAssistantBox();
  $('#quality-strip').hidden = true;
  $('#batch-results').hidden = true;
  $('#batch-results').innerHTML = '';
  setMessage($('#msg'), '');
  renderViewSlots();
}

$('#remove-btn').addEventListener('click', clearSelection);
$('#clear-btn').addEventListener('click', clearSelection);

$('#preprocess-btn').addEventListener('click', () => {
  preprocessEnabled = !preprocessEnabled;
  const btn = $('#preprocess-btn');
  btn.classList.toggle('is-active', preprocessEnabled);
  btn.setAttribute('aria-pressed', preprocessEnabled ? 'true' : 'false');
  setMessage(
    $('#msg'),
    preprocessEnabled
      ? 'Preprocessing enabled: images will be resized (max 1600px) and contrast-enhanced before inspection.'
      : '',
  );
});

categorySelect.addEventListener('change', () => {
  automaticCategoryConfirmed = false;
  populateProductsForCategory(categorySelect.value);
});
productSelect.addEventListener('change', () => {
  automaticCategoryConfirmed = false;
  const selected = products.find((p) => String(p.id) === productSelect.value);
  renderCriteria(selected);
});

$('#inspection-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (pendingUploads.size) await Promise.all([...pendingUploads]);
  await categoryCheckPromise;
  const runBtn = $('#run-btn');
  setMessage($('#msg'), '');
  $('#batch-results').hidden = true;
  $('#batch-results').innerHTML = '';

  if (!hasView('front') || !hasView('back')) {
    setMessage($('#msg'), 'Upload both the Front and Back views before inspection. Side is optional.', true);
    return;
  }
  runBtn.disabled = true;
  try {
    const data = new FormData();
    if (productSelect.value) data.append('product_id', productSelect.value);
    data.append('category_hint', categorySelect.value || '');
    data.append('auto_classify', String(automaticCategoryConfirmed));
    const viewNames = currentViewNames().filter(name => hasView(name));
    data.append('image_views', JSON.stringify(viewNames));
    const storedIds = {};
    viewNames.forEach((name) => {
      if (viewStoredMap.has(name)) storedIds[name] = viewStoredMap.get(name).id;
    });
    if (Object.keys(storedIds).length) {
      data.append('uploaded_image_ids', JSON.stringify(storedIds));
    }
    const useStoredOnly = !preprocessEnabled && viewNames.every(name => viewStoredMap.has(name));
    $('#batch-results').hidden = false;
    $('#batch-results').innerHTML = `<h3>Complete VisionSort Inspection in Progress</h3><p>1. Image Upload &amp; Quality ✓ → 2. AI Product &amp; Material Identification → 3. Optional Reference Matching → 4. Defect Detection &amp; Severity → 5. Report Generation</p><div class="inspection-upload-collage">${viewNames.map(viewName => `<figure><img src="${safe(viewDisplayInfo(viewName)?.src || '')}" alt="${viewLabel(viewName)} inspection upload"><figcaption>${viewLabel(viewName)} · analyzing</figcaption></figure>`).join('')}</div>`;
    if (!useStoredOnly) {
      for (const viewName of viewNames) {
        const original = viewFileMap.get(viewName);
        if (!original) continue;
        if (original.size > 10 * 1024 * 1024) throw new Error(`${original.name} exceeds the 10 MB upload limit.`);
        const uploadBlob = preprocessEnabled ? await canvasBlob(original, true) : original;
        const fieldName = viewName === 'front' ? 'front_image' : viewName === 'back' ? 'back_image' : 'side_images';
        data.append(fieldName, uploadBlob, `${viewName}-${original.name.replace(/\.[^.]+$/, '')}.jpg`);
      }
    }
    const result = await api('/api/inspections/multi-angle', { method: 'POST', body: data, timeoutMs: 120000 });
    const status = result.matching?.reference_comparison_status;
    $('#batch-results').insertAdjacentHTML('beforeend', `<p>${status === 'not_performed' ? 'No reference images matched; uploaded angles were inspected independently. Reference comparison was not performed.' : 'Backend processing complete. Reference images and individual view results are ready.'}</p>`);
    location.href = `../inspection-results/?id=${result.id}`;
  } catch (error) {
    $('#batch-results').hidden = true;
    $('#batch-results').innerHTML = '';
    setMessage($('#msg'), error.message, true);
  } finally {
    runBtn.disabled = false;
  }
});

async function restorePendingUploads() {
  try {
    const savedList = await api('/api/uploads?pending_only=true');
    if (!Array.isArray(savedList) || !savedList.length) return;
    for (const item of savedList) {
      const view = item.view_name || 'front';
      if (view.startsWith('side') && !sideViewIds.includes(view)) {
        sideViewIds.push(view);
      }
      viewStoredMap.set(view, item);
    }
    syncViewFiles();
    renderViewSlots();
    updateSelectedPreview();
    await analyzeAllViewsTogether();
    setMessage($('#msg'), `Restored ${savedList.length} uploaded image(s) from backend storage.`);
  } catch {
    // No pending uploads or API unavailable yet
  }
}

async function init() {
  const [shellRes, productsRes, categoryResult] = await Promise.allSettled([
    shell.hydrate(),
    api('/api/products'),
    api('/api/inspections/categories/config'),
  ]);

  categoryConfigs = categoryResult.status === 'fulfilled' && Array.isArray(categoryResult.value) ? categoryResult.value : [];

  if (productsRes.status === 'fulfilled' && Array.isArray(productsRes.value)) {
    products = productsRes.value;
    populateSetupFromProducts();
  } else {
    populateSetupFromProducts();
  }
  await restorePendingUploads();
  if (viewFileMap.size > 0 && viewStoredMap.size === 0) {
    await analyzeAllViewsTogether();
  }

  const inspections = shellRes.status === 'fulfilled' ? shellRes.value?.inspections : [];
  renderRecentInspections(inspections);

  const lastUpdated = document.getElementById('last-updated');
  if (lastUpdated) {
    lastUpdated.textContent = 'Updated ' + new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }
}

renderViewSlots();
init();


