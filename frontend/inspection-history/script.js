import {api, API_BASE, escapeHtml} from '../shared/api.js';
import {initSharedShell} from '../shared/shell.js?v=12';

const $=(selector)=>document.querySelector(selector);
const safe=escapeHtml;
let inspections=[];
let products=[];
let summary=null;
let visibleRows=[];
let page=1;
let pageSize=10;
let globalSearch='';
let appliedFilters={search:'',product:'',defect:'',status:'',from:'',to:''};
let sortKey='id';
let sortDirection='desc';
let selected=new Set();

const shell=initSharedShell({
  helpTitle:'Inspection History',
  helpBody:'Search and filter saved inspection records, then open a result or download the associated image/report.',
  helpLinkHref:'../dashboard/',helpLinkText:'Back to Dashboard →',
  onSearch:(value)=>{globalSearch=value;page=1;renderTable()},
});

function productFor(id){return products.find((item)=>item.id===id)||null}
function fullUrl(path){if(!path)return '';return /^https?:\/\//i.test(path)?path:`${API_BASE}${path.startsWith('/')?'':'/'}${path}`}
function predictionsFor(item){return Array.isArray(item.predictions)?item.predictions:[]}
function primaryPrediction(item){return [...predictionsFor(item)].sort((a,b)=>b.confidence-a.confidence)[0]||null}
function latestReview(item){const reviews=Array.isArray(item?.reviews)?item.reviews:[];if(!reviews.length)return null;return [...reviews].sort((a,b)=>new Date(b.created_at)-new Date(a.created_at))[0]}
function effectiveVerdict(item){return latestReview(item)?.final_verdict||item?.verdict||'NEEDS_REVIEW'}
function code(id){return `VS-INS-${String(id).padStart(5,'0')}`}
function dateTime(value){const date=new Date(value);if(Number.isNaN(date.getTime()))return ['Date not recorded',''];return [date.toLocaleDateString([],{month:'short',day:'2-digit',year:'numeric'}),date.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})]}
function currentDateInput(date){const d=new Date(date.getTime()-date.getTimezoneOffset()*60000);return d.toISOString().slice(0,10)}

async function init(){
  const today=new Date();const start=new Date(today.getFullYear(),today.getMonth(),1);
  $('#date-from').value=currentDateInput(start);$('#date-to').value=currentDateInput(today);
  appliedFilters.from=$('#date-from').value;appliedFilters.to=$('#date-to').value;
  try{
    const [stats,productList,shellData]=await Promise.all([api('/api/analytics/summary'),api('/api/products'),shell.hydrate()]);
    summary=stats;products=productList;inspections=shellData.inspections||[];
    populateFilters();renderMetrics();
    appliedFilters.from='';appliedFilters.to='';
    renderTable();wireControls();
  }catch(error){showError(error.message||'Could not load inspection history.')}
}

function renderMetrics(){
  const verdicts=summary?.by_verdict||{};const total=Number(summary?.total)||0;
  const passed=Number(verdicts.PASS)||0,failed=Number(verdicts.FAIL)||0,review=Number(verdicts.NEEDS_REVIEW)||0;
  const pct=(n)=>total?`${(n/total*100).toFixed(1)}%`: '0.0%';
  $('#metric-total').textContent=total.toLocaleString();
  $('#metric-passed').textContent=passed.toLocaleString();$('#metric-passed-rate').textContent=pct(passed);
  $('#metric-failed').textContent=failed.toLocaleString();$('#metric-failed-rate').textContent=pct(failed);
  $('#metric-review').textContent=review.toLocaleString();$('#metric-review-rate').textContent=pct(review);
  const labels=new Set(Object.keys(summary?.defects_by_label||{}));
  inspections.forEach((item)=>predictionsFor(item).forEach((prediction)=>labels.add(prediction.label)));
  $('#metric-defect-types').textContent=labels.size.toLocaleString();
}

function populateFilters(){
  const productSelect=$('#product-filter');
  productSelect.innerHTML='<option value="">All Products</option>'+products.map((product)=>`<option value="${product.id}">${safe(product.name)} · ${safe(product.category)}</option>`).join('');
  const defects=new Set();inspections.forEach((item)=>predictionsFor(item).forEach((prediction)=>defects.add(prediction.label)));
  $('#defect-filter').innerHTML='<option value="">All Defects</option>'+[...defects].sort((a,b)=>a.localeCompare(b)).map((label)=>`<option value="${safe(label)}">${safe(label)}</option>`).join('');
}

function filteredRecords(){
  const term=[globalSearch,appliedFilters.search].filter(Boolean).join(' ').trim().toLowerCase();
  const from=appliedFilters.from?new Date(`${appliedFilters.from}T00:00:00`):null;
  const to=appliedFilters.to?new Date(`${appliedFilters.to}T23:59:59.999`):null;
  const rows=inspections.filter((item)=>{
    const product=productFor(item.product_id);const findings=predictionsFor(item);const labels=findings.map((p)=>p.label);
    if(appliedFilters.product&&String(item.product_id)!==appliedFilters.product)return false;
    if(appliedFilters.defect&&!labels.includes(appliedFilters.defect))return false;
    if(appliedFilters.status&&effectiveVerdict(item)!==appliedFilters.status)return false;
    const date=new Date(item.created_at);
    if(from&&!Number.isNaN(date.getTime())&&date<from)return false;
    if(to&&!Number.isNaN(date.getTime())&&date>to)return false;
    if(term){const content=[item.id,code(item.id),item.verdict,effectiveVerdict(item),item.product_name,item.detected_category,item.material,product?.name,product?.category,...labels].join(' ').toLowerCase();if(!content.includes(term))return false}
    return true;
  });
  return rows.sort((a,b)=>{
    let left,right;
    if(sortKey==='confidence'){left=primaryPrediction(a)?.confidence||0;right=primaryPrediction(b)?.confidence||0}
    else if(sortKey==='created_at'){left=new Date(a.created_at).getTime()||0;right=new Date(b.created_at).getTime()||0}
    else if(sortKey==='verdict'){left=effectiveVerdict(a);right=effectiveVerdict(b)}
    else{left=Number(a.id)||0;right=Number(b.id)||0}
    const cmp=typeof left==='string'?left.localeCompare(right):left-right;
    return sortDirection==='asc'?cmp:-cmp;
  });
}

function severityFor(item,prediction){
  if(!prediction)return {label:'—',className:''};
  const product=productFor(item.product_id),critical=(product?.critical_labels||'').split(',').map((x)=>x.trim().toLowerCase()).filter(Boolean);
  if(critical.includes(prediction.label.toLowerCase()))return {label:'Critical',className:'high'};
  if(prediction.confidence<(product?.conf_threshold??.6))return {label:'Below threshold',className:'low'};
  return {label:'Threshold met',className:'medium'};
}

function updateSelectionUi(pageRows=null){
  const start=(page-1)*pageSize;
  const shown=pageRows||visibleRows.slice(start,start+pageSize);
  const selectPage=$('#select-page');
  if(selectPage){
    const pageSelectedCount=shown.filter((item)=>selected.has(item.id)).length;
    selectPage.checked=shown.length>0&&pageSelectedCount===shown.length;
    selectPage.indeterminate=pageSelectedCount>0&&pageSelectedCount<shown.length;
  }
  const selectAll=$('#select-all-filtered');
  if(selectAll){
    const allSelectedCount=visibleRows.filter((item)=>selected.has(item.id)).length;
    selectAll.checked=visibleRows.length>0&&allSelectedCount===visibleRows.length;
    selectAll.indeterminate=allSelectedCount>0&&allSelectedCount<visibleRows.length;
    selectAll.disabled=visibleRows.length===0;
  }
  const countEl=$('#selection-count');
  if(countEl)countEl.textContent=`${selected.size} selected${visibleRows.length?` (${visibleRows.length} total)`:''}`;
  const clearBtn=$('#clear-selection-btn');
  if(clearBtn)clearBtn.hidden=selected.size===0;
  const bulkBtn=$('#bulk-delete-inspections');
  if(bulkBtn){
    bulkBtn.disabled=selected.size===0;
    bulkBtn.innerHTML=selected.size?`⌫ &nbsp;Delete Selected (${selected.size})`:'⌫ &nbsp;Delete Selected';
  }
}

function renderTable(){
  const rows=filteredRecords();visibleRows=rows;
  const pages=Math.max(1,Math.ceil(rows.length/pageSize));page=Math.min(page,pages);
  const start=(page-1)*pageSize;const pageRows=rows.slice(start,start+pageSize);
  const tbody=$('#inspection-rows');
  if(!pageRows.length){tbody.innerHTML='<tr><td colspan="10" class="empty-cell">No inspection records match these filters.</td></tr>'}
  else tbody.innerHTML=pageRows.map(renderRow).join('');
  const total=Number(summary?.total)||inspections.length;
  const from=rows.length?start+1:0,to=Math.min(start+pageSize,rows.length);
  $('#showing-label').textContent=`Showing ${from} – ${to} of ${rows.length.toLocaleString()} loaded records · ${total.toLocaleString()} total inspections`;
  renderPages(pages);
  $('#previous-page').disabled=page<=1;$('#next-page').disabled=page>=pages;
  updateSelectionUi(pageRows);
  wireRowActions();
}

function renderRow(item){
  const product=productFor(item.product_id),prediction=primaryPrediction(item),confidence=prediction?Math.max(0,Math.min(1,Number(prediction.confidence)||0)):null;
  const [day,time]=dateTime(item.created_at);const verdict=effectiveVerdict(item);const review=latestReview(item);
  const severity=severityFor(item,prediction);const label=prediction?.label||'None (Good)';
  const thumb=fullUrl(item.image_url);
  const inspectorName=review?'Reviewed':'AI Automated';const initials=review?'RV':'AI';
  const isSelected=selected.has(item.id);
  return `<tr class="${isSelected?'selected':''}" data-id="${item.id}">
    <td class="check-col"><input type="checkbox" class="row-select" aria-label="Select ${code(item.id)}" ${isSelected?'checked':''}></td>
    <td><a class="inspection-link" href="../inspection-results/?id=${item.id}">${code(item.id)}</a></td>
    <td><span class="date-cell">${safe(day)}<small>${safe(time)}</small></span></td>
    <td><span class="product-cell"><span class="product-thumb">${thumb?`<img loading="lazy" src="${safe(thumb)}" alt="">`:'▧'}</span><span class="product-copy"><strong>${safe(item.product_name||product?.name||`Product #${item.product_id}`)}</strong><small>${safe(item.detected_category||product?.category||'Product')}</small></span></span></td>
    <td><span class="defect-cell"><span class="defect-symbol${prediction?'':' good'}">${prediction?'⌁':'✓'}</span>${safe(label)}</span></td>
    <td>${confidence===null?'—':`<span class="confidence-cell"><strong>${(confidence*100).toFixed(1)}%</strong><span class="confidence-track"><i style="--confidence:${confidence*100}%"></i></span></span>`}</td>
    <td>${severity.label==='—'?'—':`<span class="severity-pill ${severity.className}">${safe(severity.label)}</span>`}</td>
    <td><span class="status-pill ${safe(verdict)}"><b>${verdict==='PASS'?'✓':verdict==='FAIL'?'×':'!'}</b>${safe(verdict.replace('_',' '))}</span></td>
    <td><span class="inspector-cell"><span class="inspector-avatar" title="Inspector information not included in record">${safe(initials)}</span>${safe(inspectorName)}</span></td>
    <td><span class="row-actions"><a class="row-action" href="../inspection-results/?id=${item.id}" title="View result" aria-label="View ${code(item.id)}">◉</a><button class="row-action download-original" type="button" title="Download original image" aria-label="Download image for ${code(item.id)}">⇩</button><button class="row-action delete-inspection" type="button" title="Delete inspection" aria-label="Delete ${code(item.id)}">⌫</button><span class="actions-wrap"><button class="row-action menu-toggle-row" type="button" title="More actions" aria-label="More actions for ${code(item.id)}">···</button><span class="row-menu" hidden><button type="button" data-download-report>Download JSON report</button><button type="button" data-download-annotated>Download annotated image</button></span></span></span></td>
  </tr>`;
}

function renderPages(totalPages){
  const host=$('#page-numbers');const nums=new Set([1,totalPages,page-1,page,page+1]);
  host.innerHTML=[...nums].filter((n)=>n>=1&&n<=totalPages).sort((a,b)=>a-b).map((number,index,arr)=>`${index&&number-arr[index-1]>1?'<span class="page-ellipsis">…</span>':''}<button type="button" class="${number===page?'active':''}" data-page="${number}">${number}</button>`).join('');
  host.querySelectorAll('[data-page]').forEach((button)=>button.addEventListener('click',()=>{page=Number(button.dataset.page);renderTable()}));
}

function wireControls(){
  $('#apply-filter').addEventListener('click',()=>{
    appliedFilters={search:$('#filter-search').value.trim(),product:$('#product-filter').value,defect:$('#defect-filter').value,status:$('#status-filter').value,from:$('#date-from').value,to:$('#date-to').value};
    page=1;renderTable();
  });
  $('#filter-search').addEventListener('keydown',(event)=>{if(event.key==='Enter')$('#apply-filter').click()});
  $('#page-size').addEventListener('change',(event)=>{pageSize=Number(event.target.value)||10;page=1;renderTable()});
  $('#previous-page').addEventListener('click',()=>{page=Math.max(1,page-1);renderTable()});
  $('#next-page').addEventListener('click',()=>{page++;renderTable()});
  $('#clear-dates').addEventListener('click',()=>{$('#date-from').value='';$('#date-to').value='';appliedFilters.from='';appliedFilters.to='';page=1;renderTable()});
  $('#select-page').addEventListener('change',(event)=>{const start=(page-1)*pageSize;const rows=visibleRows.slice(start,start+pageSize);rows.forEach((item)=>event.target.checked?selected.add(item.id):selected.delete(item.id));renderTable()});
  $('#select-all-filtered')?.addEventListener('change',(event)=>{visibleRows.forEach((item)=>event.target.checked?selected.add(item.id):selected.delete(item.id));renderTable()});
  $('#clear-selection-btn')?.addEventListener('click',()=>{selected.clear();renderTable()});
  document.querySelectorAll('[data-sort]').forEach((button)=>button.addEventListener('click',()=>{const key=button.dataset.sort;if(sortKey===key)sortDirection=sortDirection==='asc'?'desc':'asc';else{sortKey=key;sortDirection=key==='verdict'?'asc':'desc'}renderTable()}));
  $('#bulk-delete-inspections')?.addEventListener('click',async()=>{
    const ids=[...selected];
    if(!ids.length||!confirm(`Delete ${ids.length} selected inspection(s) and their stored images permanently?`))return;
    let deleted=0;
    try{
      const res=await api('/api/inspections/bulk-delete',{method:'POST',body:JSON.stringify({ids})});
      const removed=new Set(res?.deleted_ids||ids);
      deleted=res?.deleted??removed.size;
      removed.forEach((id)=>selected.delete(id));
      inspections=inspections.filter((x)=>!removed.has(x.id));
    }catch(bulkErr){
      for(const id of ids){
        try{await api(`/api/inspections/${id}`,{method:'DELETE'});selected.delete(id);inspections=inspections.filter((x)=>x.id!==id);deleted++;}
        catch(error){notify(error.message||bulkErr.message||'Delete failed.',true);}
      }
    }
    if(deleted){try{summary=await api('/api/analytics/summary');renderMetrics();}catch{}notify(`${deleted} inspection(s) deleted.`);renderTable();}
  });
}

function wireRowActions(){
  document.querySelectorAll('#inspection-rows tr[data-id]').forEach((row)=>{
    const id=Number(row.dataset.id),item=inspections.find((record)=>record.id===id);
    row.querySelector('.row-select').addEventListener('change',(event)=>{event.target.checked?selected.add(id):selected.delete(id);row.classList.toggle('selected',event.target.checked);updateSelectionUi();});
    row.querySelector('.download-original').addEventListener('click',()=>downloadFile(item.image_url,`${code(id)}-original.jpg`));
    row.querySelector('.delete-inspection')?.addEventListener('click',async()=>{
      if(!confirm(`Delete ${code(id)} and its stored images permanently?`))return;
      try{
        await api(`/api/inspections/${id}`,{method:'DELETE'});
        selected.delete(id);inspections=inspections.filter((record)=>record.id!==id);
        try{summary=await api('/api/analytics/summary');renderMetrics();}catch{}
        renderTable();notify(`${code(id)} deleted.`);
      }catch(error){notify(error.message||'Could not delete inspection.',true);}
    });
    row.querySelector('.menu-toggle-row').addEventListener('click',()=>{const menu=row.querySelector('.row-menu');document.querySelectorAll('.row-menu').forEach((other)=>{if(other!==menu)other.hidden=true});menu.hidden=!menu.hidden});
    row.querySelector('[data-download-report]').addEventListener('click',()=>downloadJson(item));
    row.querySelector('[data-download-annotated]').addEventListener('click',()=>downloadFile(item.annotated_url||item.image_url,`${code(id)}-annotated.jpg`));
  });
}

async function downloadFile(path,name){
  try{const response=await fetch(fullUrl(path),{headers:localStorage.getItem('visionsort_token')?{Authorization:`Bearer ${localStorage.getItem('visionsort_token')}`}:{}});if(!response.ok)throw new Error('The image could not be downloaded.');const url=URL.createObjectURL(await response.blob());const link=Object.assign(document.createElement('a'),{href:url,download:name});link.click();URL.revokeObjectURL(url)}catch(error){notify(error.message,true)}
}
function downloadJson(item){const report={inspection:item,product:productFor(item.product_id),exported_at:new Date().toISOString()};const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));const link=Object.assign(document.createElement('a'),{href:url,download:`${code(item.id)}-report.json`});link.click();URL.revokeObjectURL(url)}
function showError(message){$('#inspection-rows').innerHTML=`<tr><td colspan="10" class="empty-cell">${safe(message)}</td></tr>`;$('#showing-label').textContent='Unable to load inspection records'}
function notify(message,error=false){const node=$('#page-message');node.textContent=message;node.classList.toggle('error',error);setTimeout(()=>{node.textContent=''},3000)}

init();


