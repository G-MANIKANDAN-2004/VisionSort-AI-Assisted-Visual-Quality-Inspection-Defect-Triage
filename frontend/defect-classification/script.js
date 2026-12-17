import {api, API_BASE, escapeHtml} from '../shared/api.js';
import {initSharedShell} from '../shared/shell.js?v=12';

const $ = (selector) => document.querySelector(selector);
const safe = escapeHtml;
let inspectionId = new URLSearchParams(location.search).get('id');
let inspection = null;
let product = null;
let quality = null;
let sourceUrl = '';
let annotatedUrl = '';
let original = new Image();
let originalScale = 1;
let annotatedScale = 1;
let imageSwapped = false;

const shell = initSharedShell({
  helpTitle:'Defect Classification',
  helpBody:'Review the model predictions, inspection images, profile thresholds and image-quality measurements.',
  helpLinkHref:'../inspection-history/',
  helpLinkText:'View inspection history →',
});

function fileUrl(path){if(!path)return '';return /^https?:\/\//i.test(path)?path:`${API_BASE}${path.startsWith('/')?'':'/'}${path}`}

async function init(){
  try{
    let record;
    if(inspectionId){record=await api(`/api/inspections/${encodeURIComponent(inspectionId)}`)}
    else{
      const latest=await api('/api/inspections?limit=1');
      if(!latest.length){showEmpty();return}
      record=latest[0];inspectionId=String(record.id);
      history.replaceState(null,'',`${location.pathname}?id=${encodeURIComponent(inspectionId)}`);
    }
    inspection=record;
    const profiles=await api('/api/products');
    product=profiles.find((item)=>item.id===record.product_id)||null;
    sourceUrl=fileUrl(record.image_url);annotatedUrl=fileUrl(record.annotated_url)||sourceUrl;
    renderRecord();
    loadQuality().catch(qualityUnavailable);
  }catch(error){showError(error.message||'Could not load this inspection.')}
}

function showEmpty(){
  $('#inspection-id').textContent='No inspection selected';$('#inspection-date').textContent='';
  $('#classification-status').textContent='NO DATA';$('#classification-status').closest('.classification-result').classList.add('NEEDS_REVIEW');
  $('#prediction-list').innerHTML='<p class="prediction-empty">No inspection records are available yet. Run an image inspection first.</p>';
  $('#original-empty').hidden=false;$('#annotated-empty').hidden=false;
  $('#override-classification').disabled=true;$('#mark-review').disabled=true;$('#download-report').disabled=true;$('#save-proceed').disabled=true;
}

function showError(message){
  $('#classification-status').textContent='UNAVAILABLE';
  $('#classification-status').closest('.classification-result').classList.add('NEEDS_REVIEW');
  $('#prediction-list').innerHTML=`<p class="prediction-empty">${safe(message)}</p>`;
  $('#page-message').textContent=message;$('#page-message').classList.add('error');
}

function renderRecord(){
  const findings=[...(inspection.predictions||[])].sort((a,b)=>b.confidence-a.confidence);
  const verdict=inspection.verdict||'NEEDS_REVIEW';
  const first=findings[0]||null;
  $('#inspection-id').textContent=`VS-${String(inspection.id).padStart(7,'0')}`;
  $('#inspection-date').textContent=formatDate(inspection.created_at);
  $('#classification-result').classList.remove('PASS','FAIL','NEEDS_REVIEW');
  $('#classification-result').classList.add(verdict);
  $('#classification-status').textContent=verdict==='FAIL'?'DEFECTIVE':verdict==='PASS'?'ACCEPTED':'NEEDS REVIEW';
  const tiles=document.querySelectorAll('.result-tile');
  $('#defect-type').textContent=first?.label||'No defect';
  const threshold=product?.conf_threshold??.6;
  const criticalLabels=(product?.critical_labels||'').split(',').map((x)=>x.trim().toLowerCase()).filter(Boolean);
  const isCritical=Boolean(first&&criticalLabels.includes(first.label.toLowerCase()));
  $('#severity-value').textContent=isCritical?'Critical':first?(first.confidence>=threshold?'Threshold met':'Review'):'—';
  $('#confidence-value').textContent=first?`${(first.confidence*100).toFixed(1)}%`:'—';
  $('#recommended-action').textContent=verdict==='FAIL'?'Reject / Rework':verdict==='PASS'?'Accept':'Human Review';
  tiles[1].classList.toggle('warning',Boolean(first&&first.confidence<threshold));
  $('#product-type').textContent=product?.name||`Product #${inspection.product_id}`;
  $('#defect-category').textContent=product?.category||'Not recorded';
  renderFindingDetails(first);
  renderPredictions(findings);
  renderModel(findings);
  loadImages();
  wirePage();
}

function formatDate(value){if(!value)return 'Date not recorded';const date=new Date(value);return Number.isNaN(date.getTime())?'Date not recorded':date.toLocaleString([],{day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'})}

function renderFindingDetails(finding){
  if(!finding){$('#defect-location').textContent='No detected location';$('#bounding-box').textContent='—';$('#affected-area').textContent='—';return}
  const width=original.naturalWidth,height=original.naturalHeight;
  $('#defect-location').textContent=`x ${(finding.x*100).toFixed(1)}%, y ${(finding.y*100).toFixed(1)}%`;
  $('#bounding-box').textContent=width&&height?`(${Math.round(finding.x*width)}, ${Math.round(finding.y*height)}, ${Math.round(finding.w*width)}, ${Math.round(finding.h*height)})`:`(${[finding.x,finding.y,finding.w,finding.h].map((x)=>Number(x).toFixed(3)).join(', ')})`;
  $('#affected-area').textContent=`${(finding.w*finding.h*100).toFixed(2)}%`;
  drawFindingPreviews(finding);
}

function renderPredictions(findings){
  const host=$('#prediction-list');
  if(!findings.length){host.innerHTML='<p class="prediction-empty">The model returned no defect predictions for this image.</p>';return}
  host.innerHTML=findings.map((item,index)=>`<div class="prediction-row"><span class="prediction-rank">${index+1}</span><b class="prediction-label">${safe(item.label)}</b><span class="prediction-track"><i style="--confidence:${Math.max(0,Math.min(100,item.confidence*100))}%"></i></span><strong class="prediction-confidence">${(item.confidence*100).toFixed(1)}%</strong></div>`).join('');
}

function renderModel(findings){
  const version=inspection.model_version||'Not recorded';
  $('#model-name').textContent=version.startsWith('yolo:')?'VisionSort YOLO':version.startsWith('openclip')?'VisionSort Visual AI (OpenCLIP + OpenCV)':version.startsWith('gemini')?'VisionSort Gemini Vision AI':inspection.simulated?'VisionSort simulated detector':'VisionSort detector';
  $('#model-version').textContent=version;
  const empty=$('#prediction-list').querySelector('.prediction-empty');
  if(empty&&findings.length)empty.remove();
}

function loadImages(){
  original=new Image();original.crossOrigin='anonymous';
  original.onload=()=>{renderFindingDetails(inspection.predictions?.[0]||null)};
  original.onerror=()=>{showMessage('The original inspection image could not be loaded.',true)};
  original.src=sourceUrl;
  const originalImg=$('#original-image');originalImg.crossOrigin='anonymous';originalImg.src=sourceUrl;originalImg.alt=`Original image for inspection ${inspection.id}`;
  const annotatedImg=$('#annotated-image');annotatedImg.crossOrigin='anonymous';annotatedImg.src=annotatedUrl;annotatedImg.alt=`Annotated detection result for inspection ${inspection.id}`;
  $('#original-empty').hidden=true;$('#annotated-empty').hidden=!inspection.annotated_url;
  if(!inspection.annotated_url)$('#annotated-empty').textContent='Annotated image is not available';
}

function drawFindingPreviews(finding){
  const cropCanvas=$('#defect-crop'),heatCanvas=$('#defect-heatmap');
  const contexts=[cropCanvas.getContext('2d'),heatCanvas.getContext('2d')];
  contexts.forEach((ctx)=>{ctx.clearRect(0,0,ctx.canvas.width,ctx.canvas.height);ctx.fillStyle='#aeb8c7';ctx.fillRect(0,0,ctx.canvas.width,ctx.canvas.height)});
  if(!finding||!original.complete||!original.naturalWidth)return;
  const iw=original.naturalWidth,ih=original.naturalHeight;
  const x=Math.max(0,finding.x*iw),y=Math.max(0,finding.y*ih),w=Math.max(1,finding.w*iw),h=Math.max(1,finding.h*ih);
  const padX=w*.55,padY=h*.55,sx=Math.max(0,x-padX),sy=Math.max(0,y-padY),sw=Math.min(iw-sx,w+padX*2),sh=Math.min(ih-sy,h+padY*2);
  contexts.forEach((ctx)=>ctx.drawImage(original,sx,sy,sw,sh,0,0,ctx.canvas.width,ctx.canvas.height));
  const ctx=contexts[1],cx=ctx.canvas.width*.54,cy=ctx.canvas.height*.49;
  ctx.globalCompositeOperation='screen';const glow=ctx.createRadialGradient(cx,cy,2,cx,cy,ctx.canvas.width*.48);glow.addColorStop(0,'rgba(255,28,34,.96)');glow.addColorStop(.25,'rgba(255,226,0,.84)');glow.addColorStop(.56,'rgba(12,85,255,.6)');glow.addColorStop(1,'rgba(8,12,40,.05)');ctx.fillStyle=glow;ctx.fillRect(0,0,ctx.canvas.width,ctx.canvas.height);ctx.globalCompositeOperation='source-over';
}

async function loadQuality(){
  const response=await fetch(sourceUrl,{headers:localStorage.getItem('visionsort_token')?{Authorization:`Bearer ${localStorage.getItem('visionsort_token')}`}:{}});
  if(!response.ok)throw new Error('Image-quality measurements are unavailable.');
  const blob=await response.blob(),form=new FormData();
  form.append('file',new File([blob],`inspection-${inspection.id}.jpg`,{type:blob.type||'image/jpeg'}));
  quality=await api('/api/inspections/quality',{method:'POST',body:form});
  $('#quality-resolution').textContent=`${quality.width} × ${quality.height}`;
  $('#quality-brightness').textContent=quality.ok?`Good (${quality.brightness}/255)`:`Review (${quality.brightness}/255)`;
  $('#quality-sharpness').textContent=String(quality.sharpness);
  $('#quality-score').textContent=quality.ok?'Good':'Review';
  $('#quality-ring').style.setProperty('--angle',quality.ok?'331deg':'130deg');
  $('#quality-ring').classList.toggle('needs-review',!quality.ok);
}

function qualityUnavailable(){
  $('#quality-score').textContent='—';
  ['quality-resolution','quality-brightness','quality-sharpness'].forEach((id)=>$(`#${id}`).textContent='Unavailable');
}

function wirePage(){
  document.querySelectorAll('[data-fit]').forEach((button)=>button.onclick=()=>{const side=button.dataset.fit;const img=$(`#${side}-image`);const current=side==='original'?originalScale:annotatedScale;const next=Math.min(2.5,current+.25);if(side==='original')originalScale=next;else annotatedScale=next;img.style.transform=`scale(${next})`});
  document.querySelectorAll('[data-reset]').forEach((button)=>button.onclick=()=>{const side=button.dataset.reset;if(side==='original')originalScale=1;else annotatedScale=1;$(`#${side}-image`).style.transform='scale(1)'});
  document.querySelectorAll('[data-fullscreen]').forEach((button)=>button.onclick=()=>$(`#${button.dataset.fullscreen}-viewer`).requestFullscreen?.());
  $('#swap-images').onclick=()=>{
    imageSwapped=!imageSwapped;const grid=$('.comparison-grid');grid.classList.toggle('comparison-reversed',imageSwapped);
    $('#swap-images').setAttribute('aria-pressed',String(imageSwapped));
  };
  $('#override-classification').onclick=()=>{$('#override-form').hidden=false;$('#override-form [name="final_verdict"]').value=inspection.verdict;};
  $('#cancel-override').onclick=()=>$('#override-form').hidden=true;
  $('#override-form').onsubmit=async(event)=>{event.preventDefault();const form=new FormData(event.currentTarget);await saveReview('OVERRIDDEN',form.get('final_verdict'),form.get('reason'))};
  $('#mark-review').onclick=()=>saveReview('OVERRIDDEN','NEEDS_REVIEW','Marked for human review from classification page');
  $('#download-report').onclick=downloadReport;
  $('#save-proceed').onclick=async()=>{const okay=await saveReview('CONFIRMED',inspection.verdict,'Classification confirmed');if(okay)location.href=`../inspection-results/?id=${inspection.id}`};
}

async function saveReview(decision,finalVerdict,reason){
  showMessage('Saving classification decision…');
  document.querySelectorAll('.footer-actions button,.override-form button').forEach((button)=>button.disabled=true);
  try{
    inspection=await api(`/api/inspections/${inspection.id}/review`,{method:'POST',body:JSON.stringify({decision,final_verdict:finalVerdict,reason})});
    $('#classification-status').textContent=finalVerdict==='FAIL'?'DEFECTIVE':finalVerdict==='PASS'?'ACCEPTED':'NEEDS REVIEW';
    $('#override-form').hidden=true;showMessage('Decision saved to the inspection record.');return true;
  }catch(error){showMessage(error.message,true);return false}
  finally{document.querySelectorAll('.footer-actions button,.override-form button').forEach((button)=>button.disabled=false)}
}

function downloadReport(){
  if(!inspection)return;
  const report={inspection,product,quality,exported_at:new Date().toISOString()};
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
  const link=Object.assign(document.createElement('a'),{href:url,download:`visionsort-classification-${inspection.id}.json`});link.click();URL.revokeObjectURL(url);
}

function showMessage(text,error=false){const node=$('#page-message');node.textContent=text;node.classList.toggle('error',error)}

shell.hydrate().catch(()=>{});
init();


