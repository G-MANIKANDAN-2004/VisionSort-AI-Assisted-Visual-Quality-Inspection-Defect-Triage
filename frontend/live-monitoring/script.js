import { API_BASE, api, token } from '../shared/api.js';
import { initSharedShell } from '../shared/shell.js?v=12';

const $ = selector => document.querySelector(selector);
const STATION = 'STATION-01';
const shell = initSharedShell({ helpTitle: 'Live Inspection Monitoring', helpBody: 'Connect a browser camera, capture successive product views, then trigger automatic category identification and defect inspection.', helpLinkHref: '../image-inspection/', helpLinkText: 'Open manual image inspection' });
shell.hydrate().catch(() => {});
let stream = null;
let captures = new Map();
let socket = null;
let stationReady = false;

function showMessage(message, error = false) {
  const node = $('#monitor-message');
  node.textContent = message || '';
  node.style.color = error ? '#b42339' : '';
}

function addEvent(message, type = 'info') {
  const feed = $('#event-feed');
  feed.querySelector('.event-empty')?.remove();
  const item = document.createElement('p');
  item.className = `station-event ${type}`;
  const time = document.createElement('time');
  time.textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  item.append(time, document.createTextNode(message));
  feed.prepend(item);
  while (feed.children.length > 8) feed.lastElementChild.remove();
}

function setStep(name) {
  const steps = ['detected', 'captured', 'classified', 'inspected', 'completed'];
  const index = steps.indexOf(name);
  document.querySelectorAll('.process-steps li').forEach((item, i) => {
    item.classList.toggle('done', i <= index);
    item.classList.toggle('active', i === index + 1);
  });
  $('#progress-label').textContent = index < 0 ? 'Station ready for a scan.' : `${steps[index].replace('-', ' ')} step updated.`;
}

function renderCaptures() {
  const list = $('#capture-list');
  if (!captures.size) {
    list.innerHTML = '<div class="capture-empty">Captured camera views will appear here.</div>';
    $('#run-scan').disabled = true;
    return;
  }
  list.innerHTML = '';
  for (const [view, file] of captures) {
    const card = document.createElement('article');
    card.className = 'captured-card';
    const image = document.createElement('img');
    image.src = URL.createObjectURL(file);
    image.alt = `${view} captured view`;
    const label = document.createElement('span');
    label.textContent = `${view} · ${file.name}`;
    const remove = document.createElement('button');
    remove.type = 'button'; remove.textContent = 'Remove'; remove.setAttribute('aria-label', `Remove ${view} capture`);
    remove.addEventListener('click', () => { captures.delete(view); renderCaptures(); });
    card.append(image, label, remove); list.append(card);
  }
  $('#run-scan').disabled = !stationReady;
}

async function connectCamera() {
  if (stream) {
    stream.getTracks().forEach(track => track.stop()); stream = null;
    $('#camera-video').hidden = true; $('#camera-placeholder').hidden = false;
    $('#connect-camera').textContent = 'Connect Camera'; $('#capture-view-btn').disabled = true;
    $('#camera-status').textContent = 'Camera offline'; $('#camera-status').classList.remove('connected');
    showMessage('Browser camera disconnected.');
    return;
  }
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false });
    const video = $('#camera-video'); video.srcObject = stream; video.hidden = false; $('#camera-placeholder').hidden = true;
    $('#connect-camera').textContent = 'Disconnect Camera'; $('#capture-view-btn').disabled = false;
    $('#camera-status').textContent = 'Browser camera connected'; $('#camera-status').classList.add('connected');
    await api(`/api/stations/${STATION}/events`, { method: 'POST', body: { event: 'camera_connected', message: 'Browser camera source connected' } });
    addEvent('Browser camera source connected.');
    showMessage('Camera ready. Capture each angle after presenting that side of the product.');
  } catch (error) { showMessage(error.message || 'Camera access failed. Use localhost or HTTPS and allow camera access.', true); }
}

async function captureView() {
  const video = $('#camera-video');
  if (!stream || !video.videoWidth) return showMessage('Connect the camera and wait for a live frame.', true);
  const canvas = $('#capture-canvas'); canvas.width = video.videoWidth; canvas.height = video.videoHeight;
  canvas.getContext('2d').drawImage(video, 0, 0);
  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.92));
  if (!blob) return showMessage('Could not capture a camera frame.', true);
  const view = $('#capture-view').value;
  captures.set(view, new File([blob], `${view}-${Date.now()}.jpg`, { type: 'image/jpeg' }));
  renderCaptures();
  setStep('captured'); addEvent(`Captured ${view} view.`);
  api(`/api/stations/${STATION}/events`, { method: 'POST', body: { event: 'view_captured', view, message: `Captured ${view} camera view` } }).catch(() => {});
  showMessage(`${view} view captured. Rotate the product or choose another camera angle before capturing again.`);
}

function connectMonitoring() {
  if (!token()) return;
  const wsBase = API_BASE.replace(/^http/, 'ws');
  socket = new WebSocket(`${wsBase}/ws/monitoring/${STATION}?token=${encodeURIComponent(token())}`);
  socket.addEventListener('open', () => { $('#connection-label').textContent = 'Live updates connected'; addEvent('Live station event stream connected.'); });
  socket.addEventListener('message', event => {
    let data; try { data = JSON.parse(event.data); } catch { return; }
    if (data.event === 'connected') return;
    addEvent(data.message || data.event, data.event === 'inspection_blocked' ? 'error' : 'info');
    if (data.state) { $('#station-state').textContent = data.state.replaceAll('_', ' '); $('#process-state').textContent = data.state.replaceAll('_', ' ').toUpperCase(); }
    if (data.event === 'scan_started') setStep('detected');
    if (data.event === 'category_identified') { setStep('classified'); $('#latest-category').textContent = data.product_category || 'Unknown'; }
    if (data.event === 'view_processed') setStep('inspected');
    if (data.event === 'inspection_blocked' || data.event === 'inspection_error') {
      stationReady = true; $('#run-scan').disabled = !captures.size; showMessage(data.message || 'The scan was blocked.', true);
    }
  });
  socket.addEventListener('close', () => { $('#connection-label').textContent = 'Live updates disconnected'; });
  socket.addEventListener('error', () => { $('#connection-label').textContent = 'Live update connection unavailable'; });
}

async function loadStation() {
  await shell.hydrate().catch(() => {});
  const [stations, status] = await Promise.all([api('/api/stations'), api(`/api/stations/${STATION}/status`)]);
  const station = stations.find(item => item.id === STATION) || status;
  stationReady = status.status === 'online';
  $('#station-state').textContent = status.state.replaceAll('_', ' ');
  $('#station-indicator').classList.toggle('online', stationReady);
  $('#nav-station-state').textContent = stationReady ? 'Online' : 'Offline';
  $('#service-state').textContent = status.implementation;
  $('#camera-count').textContent = status.camera_count;
  $('#today-count').textContent = station.inspected_today ?? '—';
  $('#station-mode').textContent = status.mode.replaceAll('-', ' ').toUpperCase();
  $('#connection-label').textContent = 'Station API connected';
  $('#run-scan').disabled = !captures.size || !stationReady;
}

async function triggerScan() {
  if (!captures.size) return showMessage('Capture at least one image view first.', true);
  if (!stationReady) return showMessage('The station backend is offline.', true);
  $('#run-scan').disabled = true; $('#process-state').textContent = 'SCANNING'; $('#station-state').textContent = 'processing';
  showMessage('Sending camera frames to automatic category identification and defect inspection…');
  setStep('captured'); addEvent('Scan trigger sent to backend station.', 'info');
  const form = new FormData();
  const views = [...captures.keys()];
  form.append('image_views', JSON.stringify(views));
  for (const [view, file] of captures) form.append('files', file, `${view}-${file.name}`);
  try {
    const result = await api(`/api/stations/${STATION}/trigger`, { method: 'POST', body: form });
    $('#latest-result').hidden = false;
    $('#result-title').textContent = `${result.detected_category}${result.category_confidence != null ? ` · ${Math.round(result.category_confidence * 100)}%` : ''} — ${result.verdict.replaceAll('_', ' ')}`;
    $('#result-details').textContent = `${result.images.length} captured views · ${result.source_mode} mode · ${result.simulated ? 'simulated defect model' : 'trained defect model'}`;
    $('#result-link').href = `../inspection-results/?id=${result.id}`;
    $('#latest-category').textContent = result.detected_category;
    $('#latest-verdict').textContent = `${result.verdict.replaceAll('_', ' ')} · VIS-${String(result.id).padStart(6, '0')}`;
    $('#today-count').textContent = String(Number($('#today-count').textContent || 0) + 1);
    setStep('completed'); $('#process-state').textContent = 'COMPLETE'; $('#station-state').textContent = 'idle';
    addEvent(`Inspection ${result.id} completed with ${result.verdict.replaceAll('_', ' ')}.`, 'success');
    showMessage('Scan complete. The saved result is ready to review.');
  } catch (error) {
    $('#process-state').textContent = 'NEEDS ATTENTION'; $('#station-state').textContent = 'needs attention';
    showMessage(error.message, true); addEvent(error.message, 'error');
  } finally { $('#run-scan').disabled = !captures.size; }
}

$('#connect-camera').addEventListener('click', connectCamera);
$('#capture-view-btn').addEventListener('click', captureView);
$('#run-scan').addEventListener('click', triggerScan);
$('#clear-captures').addEventListener('click', () => { captures.clear(); renderCaptures(); setStep(''); showMessage('Captured views cleared.'); });
window.addEventListener('beforeunload', () => { stream?.getTracks().forEach(track => track.stop()); socket?.close(); });

loadStation().then(connectMonitoring).catch(error => { showMessage(error.message, true); $('#station-state').textContent = 'offline'; });
