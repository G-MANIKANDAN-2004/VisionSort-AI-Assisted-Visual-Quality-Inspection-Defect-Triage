import {api, requireAuth, API_BASE, escapeHtml, token} from '../shared/api.js';
import {initSharedShell} from '../shared/shell.js?v=12';

const $ = (selector, root=document) => root.querySelector(selector);
const esc = escapeHtml;
const params = new URLSearchParams(location.search);
let inspectionId = params.get('id');
let inspection = null;
let product = null;
let quality = null;
let imageDimensions = null;

document.querySelector('.results-top-grid')?.setAttribute('hidden', '');
document.querySelector('.results-mid-grid')?.setAttribute('hidden', '');

if (!token()) {
  requireAuth();
} else {
  initSharedShell({helpTitle:'Inspection Results',helpBody:'Review the source image, AI findings, quality checks, and recorded verification.'}).hydrate().catch(()=>{});
  init().catch(showFatal);
}

async function init() {
  wireShell();
  setStatus('Loading inspection result…');
  if (!inspectionId) {
    try {
      const recent = await api('/api/inspections?limit=1');
      if (Array.isArray(recent) && recent.length) {
        inspectionId = String(recent[0].id);
        history.replaceState(null, '', `?id=${encodeURIComponent(inspectionId)}`);
      }
    } catch {
      // Fall through to showEmpty if latest lookup fails
    }
  }
  if (!inspectionId) { showEmpty(); return; }
  const [record, products] = await Promise.all([
    api(`/api/inspections/${encodeURIComponent(inspectionId)}`),
    api('/api/products')
  ]);
  inspection = record;
  product = products.find(item => item.id === record.product_id) || null;
  renderRecord();
  setStatus('Inspection result loaded');
  loadImageQuality().catch(() => setQualityUnavailable());
}

function showEmpty() {
  $('#completion-title').textContent = 'No inspection results yet';
  $('#completion-subtitle').textContent = 'Run an image inspection to see its result here.';
  $('#last-updated').textContent = 'No inspection records';
  document.querySelectorAll('.image-card img').forEach(image => image.hidden = true);
  document.querySelector('.results-top-grid')?.setAttribute('hidden', '');
  document.querySelector('.results-mid-grid')?.setAttribute('hidden', '');
  $('#multi-view-results')?.setAttribute('hidden', '');
  document.querySelectorAll('.action-bar button').forEach(button => button.disabled = true);
}

function setStatus(text, isError=false) {
  const status = $('#last-updated');
  if (status) { status.textContent = text; status.classList.toggle('error', isError); }
}

function showFatal(error) {
  setStatus(error.message || 'Could not load inspection', true);
  const title = $('#completion-title');
  const subtitle = $('#completion-subtitle');
  if (title) title.textContent = 'Inspection result unavailable';
  if (subtitle) subtitle.textContent = error.message || 'The result could not be loaded from the API.';
  const banner = $('#completion-banner');
  banner?.classList.add('is-fail');
  $('#sample-tag')?.removeAttribute('hidden');
  const tag = $('#sample-tag');
  if (tag) tag.textContent = 'Check API connection';
  document.querySelectorAll('.action-bar button').forEach(button => button.disabled = true);
}

function renderRecord() {
  document.querySelector('.results-top-grid')?.removeAttribute('hidden');
  document.querySelector('.results-mid-grid')?.removeAttribute('hidden');
  const firstView = inspection.images?.[0] || null;
  const predictions = firstView?.predictions || inspection.predictions || [];
  const verdict = normalizeVerdict(inspection.verdict);
  const latestReview = [...(inspection.reviews || [])].sort((a,b) => new Date(b.created_at)-new Date(a.created_at))[0];
  const finalVerdict = normalizeVerdict(latestReview?.final_verdict || verdict);
  const originalUrl = imageUrl(firstView?.image_url || inspection.image_url);
  const annotatedUrl = imageUrl(firstView?.annotated_url || inspection.annotated_url) || originalUrl;
  const original = $('#original-img');
  const annotated = $('#annotated-img');
  original.src = originalUrl;
  original.alt = `Original image for inspection ${inspection.id}`;
  annotated.src = annotatedUrl;
  annotated.alt = `AI annotated image for inspection ${inspection.id}`;
  original.addEventListener('load', () => {
    imageDimensions = {width: original.naturalWidth, height: original.naturalHeight};
    renderLocation(predictions[0]);
    drawDefectCrop(predictions[0]);
  }, {once:true});
  original.addEventListener('error', () => { original.alt = 'Original image could not be loaded'; }, {once:true});

  $('#completion-title').textContent = 'Inspection Completed';
  $('#completion-subtitle').textContent = inspection.simulated
    ? 'Inspection saved. No trained defect model is installed for this category, so defect detection requires human review.'
    : inspection.images?.length > 1
      ? `${inspection.images.length} views analysed independently · overall ${verdict.replace('_', ' ')} · per-view findings are shown below`
      : `${predictions.length} visible finding${predictions.length===1?'':'s'} recorded · trained model result`;
  $('#sample-tag').hidden = !inspection.simulated;
  $('#sample-tag').textContent = 'Detection model unavailable';
  setVerdict(finalVerdict);
  $('#detail-id').textContent = `VIS-${String(inspection.id).padStart(6,'0')}`;
  $('#detail-time').textContent = formatDate(inspection.created_at);
  const prodLabel = inspection.product_name || inspection.product_type || product?.name || `Product #${inspection.product_id}`;
  $('#detail-product').textContent = inspection.product_type && inspection.product_name && inspection.product_type !== inspection.product_name
    ? `${inspection.product_name} (${inspection.product_type})`
    : prodLabel;
  $('#detail-category').textContent = inspection.category_confidence != null
    ? `${inspection.detected_category} (${Math.round(inspection.category_confidence * 100)}%)`
    : inspection.detected_category || product?.category || 'Not recorded';
  if ($('#detail-material')) $('#detail-material').textContent = inspection.material || product?.material || 'Not specified';
  const aiMeta = inspection.matching?.processing?.product_identification || {};
  if ($('#detail-shape')) $('#detail-shape').textContent = inspection.shape_structure || aiMeta.shape_structure || '—';
  if ($('#detail-usage')) $('#detail-usage').textContent = inspection.usage || aiMeta.usage || '—';
  if ($('#detail-characteristics')) $('#detail-characteristics').textContent = inspection.characteristics || aiMeta.characteristics || '—';
  const conditionVal = inspection.condition || (finalVerdict === 'PASS' ? 'GOOD' : finalVerdict === 'FAIL' ? 'DEFECTIVE' : 'UNCERTAIN');
  if ($('#detail-condition')) $('#detail-condition').textContent = conditionVal;
  if ($('#detail-suitability')) $('#detail-suitability').textContent = inspection.suitability || inspection.matching?.processing?.suitability || '—';
  const refStatus = inspection.matching?.reference_comparison_status || 'not_performed';
  const refLabels = {
    matched: 'Matched Approved Reference',
    matched_pending: 'Compared vs. Pending Reference',
    auto_created: 'Auto-Created Pending Reference',
    unverified: 'Unverified / Partial Match',
    not_performed: 'Reference Not Used (Independent AI Analysis)',
  };
  if ($('#detail-ref-status')) $('#detail-ref-status').textContent = refLabels[refStatus] || refStatus;
  $('#detail-model').textContent = inspection.model_version?.startsWith('openclip')
    ? 'VisionSort Visual AI (OpenCLIP + OpenCV)'
    : inspection.model_version?.startsWith('gemini')
    ? 'VisionSort Gemini Vision AI'
    : inspection.model_version?.startsWith('yolo')
    ? 'VisionSort YOLO Detector'
    : 'VisionSort';
  $('#detail-mode').textContent = inspection.model_version || 'Not recorded';
  $('#detail-review').textContent = latestReview ? `${latestReview.final_verdict} · ${formatDate(latestReview.created_at)}` : 'Pending';
  $('#detail-batch') && ($('#detail-batch').textContent = 'Not recorded');
  renderPredictions(predictions);
  renderLocation(predictions[0]);
  $('#sum-prediction').textContent = verdict === 'PASS' ? '✓ No critical defect' : verdict === 'FAIL' ? '× Defective' : '◷ Needs review';
  $('#sum-prediction').className = `pred-pill ${verdict}`;
  $('#sum-count').textContent = predictions.length;
  const highest = predictions.reduce((max,p) => Math.max(max, Number(p.confidence)||0), 0);
  $('#sum-confidence').textContent = predictions.length ? `${Math.round(highest*100)}%` : '—';
  $('#sum-decision').textContent = finalVerdict;
  $('#sum-decision').className = `verdict-pill-sm ${finalVerdict}`;
  if (latestReview) {
    $('#review-status').hidden = false;
    $('#review-status').textContent = `Human review: ${latestReview.final_verdict}${latestReview.reason ? ` · ${latestReview.reason}` : ''}`;
  }
  $('#override-form [name="final_verdict"]').value = verdict;
  renderMultiViews();
  wireActions();
}

function renderMultiViews() {
  const views = inspection.images || [];
  const section = $('#multi-view-results');
  const gallery = $('#multi-view-gallery');
  const match = inspection.matching?.selected_reference || inspection.matching?.best_match || inspection.matching?.closest_candidate;
  if (!section || !gallery) return;
  const refs = new Map((match?.per_view || []).map((item) => [item.view_name, item]));
  const mismatch = inspection.matching?.selected_product_matches === false ? '<p><strong>Selected product differs from the closest visual match.</strong></p>' : '';
  const processing = inspection.matching?.processing || {};
  const statusText = (value) => ({completed: 'Completed', matched: 'Matched', matched_pending: 'Matched (Pending Verification)', auto_created: 'Auto-created (Pending Verification)', auto_created_pending: 'Auto-created (Pending Verification)', unverified: 'Needs verification', unavailable: 'Unavailable', not_performed: 'Not performed', partial: 'Partially available'}[value] || value || 'Not recorded');
  const stages = `<div class="inspection-stage-summary"><p><strong>Product identification:</strong> ${esc(statusText(processing.product_identification?.status))} · ${esc(processing.product_identification?.category || inspection.detected_category || 'Unknown category')}${processing.product_identification?.usage ? ` · <strong>Usage:</strong> ${esc(processing.product_identification.usage)}` : ''}</p><p><strong>Reference matching:</strong> ${esc(statusText(processing.reference_matching))}</p><p><strong>Reference comparison:</strong> ${esc(statusText(processing.reference_comparison))}${inspection.matching?.auto_created_reference ? ' · Saved auto-generated Pending Verification references for future comparisons.' : ''}</p><p><strong>Defect detection:</strong> ${esc(statusText(processing.defect_detection))}</p></div>`;
  const cards = views.map((view) => {
    const reference = refs.get(view.view_name);
    const findings = view.detection_error
      ? `Inspection error: ${esc(view.detection_error)}. This view needs review.`
      : (view.predictions || []).length
      ? view.predictions.map((item) => `${esc(item.label)} (${Math.round(Number(item.confidence) * 100)}%)`).join(', ')
      : view.simulated ? 'Not evaluated: trained defect model unavailable' : 'No defect detected';
    return `<article class="angle-result-card" style="border:1px solid #e8e6f0;border-radius:14px;padding:14px;min-width:0"><h3 style="margin:0 0 10px;text-transform:capitalize">${esc(view.view_name)} · ${esc(view.verdict.replace('_', ' '))}</h3><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px"><figure style="margin:0"><img style="width:100%;height:210px;object-fit:contain;background:#f7f7fa;border-radius:8px" src="${reference ? esc(imageUrl(reference.image_url)) : ''}" alt="${reference ? `${esc(view.view_name)} original reference` : ''}" ${reference ? '' : 'hidden'}>${reference ? `<figcaption>Original ${esc(view.view_name)} reference</figcaption>` : '<figcaption>No matching original view</figcaption>'}</figure><figure style="margin:0"><img style="width:100%;height:210px;object-fit:contain;background:#f7f7fa;border-radius:8px" src="${esc(imageUrl(view.image_url))}" alt="Uploaded ${esc(view.view_name)} view"><figcaption>Uploaded ${esc(view.view_name)} view</figcaption></figure></div><p style="margin:10px 0 0"><strong>Defects:</strong> ${findings}</p></article>`;
  }).join('');
  section.hidden = false;
  const comparisonStatus = inspection.matching?.reference_comparison_status;
  section.querySelector('.card-heading h2').textContent = comparisonStatus === 'not_performed'
    ? 'Combined multi-angle inspection'
    : 'Combined multi-angle comparison';
  section.querySelector('.card-heading small').textContent = comparisonStatus === 'auto_created'
    ? `No prior reference existed. Created Pending Verification reference view(s) for ${product?.name || inspection.product_name || 'this product'}. Approve in Product Management to verify.`
    : comparisonStatus === 'not_performed'
    ? 'No matching original reference was available. Reference comparison was not performed; uploaded views were inspected independently.'
    : match
    ? `${inspection.matching?.selected_reference_confident ? 'Reference match' : comparisonStatus === 'matched_pending' ? 'Pending reference comparison' : 'Reference comparison'}: ${match.product_code ? `${match.product_code} · ` : ''}${match.product_name}${match.component_name ? ` · ${match.component_name}` : ''} · ${Math.round(match.similarity * 100)}% average view similarity`
    : (inspection.matching?.message || 'No matching original references are available.');
  gallery.innerHTML = `${mismatch}${stages}<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px">${cards}</div><p><strong>Overall inspection:</strong> ${esc(inspection.verdict.replace('_', ' '))} · each uploaded angle was evaluated separately.</p>`;
}

function normalizeVerdict(value) {
  return ['PASS','FAIL','NEEDS_REVIEW'].includes(value) ? value : 'NEEDS_REVIEW';
}

function imageUrl(path) {
  if (!path) return '';
  return /^https?:\/\//i.test(path) ? path : `${API_BASE}${path.startsWith('/') ? '' : '/'}${path}`;
}

function formatDate(value) {
  if (!value) return 'Not recorded';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Not recorded' : date.toLocaleString([], {dateStyle:'medium',timeStyle:'short'});
}

function setVerdict(verdict) {
  const card = $('#decision-card');
  card.classList.remove('PASS','FAIL','NEEDS_REVIEW');
  card.classList.add(verdict);
  $('#completion-banner').classList.toggle('is-fail', verdict !== 'PASS');
  $('#verdict-icon').textContent = verdict === 'PASS' ? '✓' : verdict === 'FAIL' ? '×' : '!';
  $('#verdict-text').textContent = verdict === 'NEEDS_REVIEW' ? 'REVIEW' : verdict;
  $('#verdict-note').textContent = verdict === 'PASS'
    ? 'No critical finding exceeded the configured acceptance criteria.'
    : verdict === 'FAIL'
      ? 'One or more findings met the product profile failure rules.'
      : 'This inspection needs a human decision before the product can be verified.';
}

function renderPredictions(predictions) {
  const host = $('#prediction-tabs');
  host.innerHTML = '';
  if (!predictions.length) {
    $('#defect-name').textContent = inspection?.simulated ? 'Not evaluated' : 'No defect detected';
    $('#defect-confidence').textContent = '—';
    $('#defect-severity').textContent = 'None';
    $('#defect-severity').className = 'sev-pill';
    $('#crop-empty').hidden = false;
    $('#crop-empty').textContent = inspection?.simulated ? 'No trained model available' : 'No detected defect';
    return;
  }
  $('#crop-empty').hidden = true;
  $('#defect-name').textContent = predictions[0].label;
  $('#defect-confidence').textContent = `${Number(predictions[0].confidence).toFixed(2)} (${Math.round(predictions[0].confidence*100)}%)`;
  const severityOf = (pred) => {
    const thr = product?.conf_threshold ?? 0.6;
    const crit = (product?.critical_labels || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
    const area = (Number(pred.w) || 0) * (Number(pred.h) || 0);
    if (crit.includes((pred.label || '').toLowerCase()) || (pred.confidence >= Math.max(0.75, thr) && area >= 0.04)) return 'High';
    return pred.confidence >= thr ? 'Medium' : 'Low';
  };
  const tier = severityOf(predictions[0]);
  $('#defect-severity').textContent = tier;
  $('#defect-severity').className = `sev-pill ${tier === 'High' ? 'High' : tier === 'Medium' ? 'Medium' : ''}`;
  host.hidden = predictions.length < 2;
  predictions.forEach((prediction,index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `pred-tab${index===0?' active':''}`;
    button.textContent = `${index+1}`;
    button.title = `${prediction.label} · ${Math.round(prediction.confidence*100)}%`;
    button.addEventListener('click', () => {
      host.querySelector('.active')?.classList.remove('active');
      button.classList.add('active');
      $('#defect-name').textContent = prediction.label;
      $('#defect-confidence').textContent = `${Number(prediction.confidence).toFixed(2)} (${Math.round(prediction.confidence*100)}%)`;
      const confidenceTier = severityOf(prediction);
      $('#defect-severity').textContent = confidenceTier;
      $('#defect-severity').className = `sev-pill ${confidenceTier === 'High' ? 'High' : confidenceTier === 'Medium' ? 'Medium' : ''}`;
      renderLocation(prediction);
      drawDefectCrop(prediction);
    });
    host.append(button);
  });
}

function renderLocation(prediction) {
  if (!prediction) {
    $('#bbox-coords').textContent = 'No bounding box available';
    $('#bbox-area').textContent = '—';
    return;
  }
  const vals = [prediction.x,prediction.y,prediction.w,prediction.h].map(n => Number(n)||0);
  let text = vals.map(n => n.toFixed(3)).join(', ');
  if (imageDimensions) text += ` · ${Math.round(vals[0]*imageDimensions.width)}, ${Math.round(vals[1]*imageDimensions.height)}, ${Math.round(vals[2]*imageDimensions.width)}, ${Math.round(vals[3]*imageDimensions.height)} px`;
  $('#bbox-coords').textContent = `(${text})`;
  $('#bbox-area').textContent = `${(Math.max(0,vals[2])*Math.max(0,vals[3])*100).toFixed(2)}% of image`;
}

function drawDefectCrop(prediction) {
  const canvas = $('#defect-crop');
  const ctx = canvas.getContext('2d');
  const image = $('#original-img');
  if (!prediction || !image.complete || !image.naturalWidth) {
    ctx.clearRect(0,0,canvas.width,canvas.height);
    return;
  }
  const x = Math.max(0, prediction.x * image.naturalWidth);
  const y = Math.max(0, prediction.y * image.naturalHeight);
  const w = Math.max(1, prediction.w * image.naturalWidth);
  const h = Math.max(1, prediction.h * image.naturalHeight);
  const padX = w*.35, padY = h*.35;
  const sx = Math.max(0,x-padX), sy = Math.max(0,y-padY);
  const sw = Math.min(image.naturalWidth-sx,w+padX*2), sh = Math.min(image.naturalHeight-sy,h+padY*2);
  ctx.clearRect(0,0,canvas.width,canvas.height);
  ctx.drawImage(image,sx,sy,sw,sh,0,0,canvas.width,canvas.height);
}

async function loadImageQuality() {
  const response = await fetch(imageUrl(inspection.image_url), {headers: localStorage.getItem('visionsort_token') ? {Authorization:`Bearer ${localStorage.getItem('visionsort_token')}`} : {}});
  if (!response.ok) throw new Error('Image unavailable');
  const blob = await response.blob();
  const file = new File([blob], `inspection-${inspection.id}.jpg`, {type:blob.type || 'image/jpeg'});
  const form = new FormData();
  form.append('file',file);
  quality = await api('/api/inspections/quality',{method:'POST',body:form});
  $('#q-resolution').textContent = `${quality.width} × ${quality.height}`;
  $('#q-brightness').textContent = `${quality.brightness} / 255`;
  $('#q-sharpness').textContent = `${quality.sharpness}`;
  $('#q-contrast').textContent = 'Not measured';
  $('#q-noise').textContent = 'Not measured';
  $('#quality-score').textContent = quality.ok ? 'Ready' : 'Review';
  $('#quality-ring').style.setProperty('--q-angle', quality.ok ? '300deg' : '120deg');
  $('#quality-ring').classList.toggle('quality-review',!quality.ok);
}

function setQualityUnavailable() {
  ['q-resolution','q-brightness','q-sharpness','q-contrast','q-noise'].forEach(id => { const el=$(`#${id}`); if(el) el.textContent='Unavailable'; });
  $('#quality-score').textContent = '—';
  $('#quality-ring').style.setProperty('--q-angle','0deg');
}

function wireActions() {
  $('#btn-confirm').onclick = () => saveReview('CONFIRMED',inspection.verdict,'Inspector confirmed AI result');
  $('#btn-review').onclick = () => saveReview('OVERRIDDEN','NEEDS_REVIEW','Inspector requested further review');
  $('#btn-correct').onclick = () => { $('#override-form').hidden = false; $('#override-form [name="reason"]').focus(); };
  $('#cancel-override').onclick = () => { $('#override-form').hidden = true; };
  $('#override-form').onsubmit = async event => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await saveReview('OVERRIDDEN',data.get('final_verdict'),data.get('reason'));
  };
  $('#btn-download').onclick = () => { $('#download-menu').hidden = !$('#download-menu').hidden; };
  $('#dl-annotated').onclick = () => downloadImage(inspection.annotated_url || inspection.image_url,`visionsort-${inspection.id}-annotated.jpg`);
  $('#dl-original')?.addEventListener('click', () => downloadImage(inspection.image_url,`visionsort-${inspection.id}-original.jpg`));
  $('#dl-json').onclick = () => downloadJson();
  const delBtn = $('#btn-delete');
  if (delBtn) {
    delBtn.onclick = async () => {
      if (!confirm('Delete this inspection record and all stored images permanently?')) return;
      delBtn.disabled = true;
      try {
        await api(`/api/inspections/${inspection.id}`, { method: 'DELETE' });
        location.href = '../inspection-history/';
      } catch (err) {
        showMessage(err.message || 'Could not delete inspection.', true);
        delBtn.disabled = false;
      }
    };
  }
  document.addEventListener('click', event => { if (!event.target.closest('.download-wrap')) $('#download-menu').hidden = true; });
}

async function saveReview(decision,finalVerdict,reason) {
  const message = $('#review-msg');
  message.textContent = 'Saving review…';
  message.className = 'message';
  document.querySelectorAll('.action-bar button').forEach(button => button.disabled=true);
  try {
    const updated = await api(`/api/inspections/${inspection.id}/review`,{method:'POST',body:JSON.stringify({decision,final_verdict:finalVerdict,reason})});
    inspection = updated;
    $('#override-form').hidden = true;
    renderRecord();
    message.textContent = 'Review saved to the inspection record.';
    message.className = 'message success';
    setStatus('Review saved');
  } catch(error) {
    message.textContent = error.message;
    message.className = 'message error';
    document.querySelectorAll('.action-bar button').forEach(button => button.disabled=false);
  }
}

async function downloadImage(path,filename) {
  try {
    const response = await fetch(imageUrl(path),{headers:localStorage.getItem('visionsort_token')?{Authorization:`Bearer ${localStorage.getItem('visionsort_token')}`}:{}});
    if (!response.ok) throw new Error('Could not download this image.');
    const objectUrl = URL.createObjectURL(await response.blob());
    const link = Object.assign(document.createElement('a'),{href:objectUrl,download:filename});
    link.click();
    URL.revokeObjectURL(objectUrl);
  } catch(error) { showMessage(error.message,true); }
}

function downloadJson() {
  const report = {inspection,product,quality,downloaded_at:new Date().toISOString()};
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
  const link=Object.assign(document.createElement('a'),{href:url,download:`visionsort-${inspection.id}-report.json`});
  link.click(); URL.revokeObjectURL(url);
}

function showMessage(text,error=false) {
  const node=$('#review-msg'); node.textContent=text; node.className=error?'message error':'message success';
}

function wireShell() {
  document.querySelectorAll('[data-expand]').forEach(button=>button.addEventListener('click',()=>{
    const image=$(`#${button.dataset.expand}-img`);
    if(image?.requestFullscreen) image.requestFullscreen();
  }));
  $('#lightbox-close')?.addEventListener('click',()=>$('#lightbox').hidden=true);
}




