import { API_BASE, api, escapeHtml, logout } from '../shared/api.js';
import { initSharedShell } from '../shared/shell.js?v=12';

const $ = (selector, root = document) => root.querySelector(selector);
const safe = escapeHtml;
const storageKey = (userId) => `visionsort-settings-${userId}`;
let account = null;
let savedLocal = {};
let pendingPhoto = null;
let currentTab = 'profile';
let shellInspections = [];
let otpConfig = { smtp_configured: false, sender_email: null };

const icons = {
  profile: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>',
  lock: '<svg viewBox="0 0 24 24"><rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/></svg>',
  bell: '<svg viewBox="0 0 24 24"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12h4"/></svg>',
  sliders: '<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="7" cy="18" r="2"/></svg>',
  mail: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/></svg>',
  phone: '<svg viewBox="0 0 24 24"><path d="M7 3H4a1 1 0 0 0-1 1c0 9.4 7.6 17 17 17a1 1 0 0 0 1-1v-3l-5-2-2 3a14 14 0 0 1-6-6l3-2z"/></svg>',
  pin: '<svg viewBox="0 0 24 24"><path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></svg>',
  calendar: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/></svg>',
  key: '<svg viewBox="0 0 24 24"><circle cx="8" cy="15" r="5"/><path d="m11.5 11.5 8-8 2 2-2 2 2 2-3 3-2-2-3 3"/></svg>',
  shield: '<svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z"/><path d="m9 12 2 2 4-4"/></svg>',
  devices: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/><rect x="17" y="9" width="5" height="10" rx="1"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="m5 12 4 4L19 6"/></svg>',
  warning: '<svg viewBox="0 0 24 24"><path d="m10.3 3.9-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3.1l-8-14a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4m0 4h.01"/></svg>',
  chart: '<svg viewBox="0 0 24 24"><path d="M4 19V5m0 14h17M8 16v-5m4 5V7m4 9V3m4 13v-7"/></svg>',
  megaphone: '<svg viewBox="0 0 24 24"><path d="M3 11v2a2 2 0 0 0 2 2h3l10 5V4L8 9H5a2 2 0 0 0-2 2Zm5 4 2 6h4l-2-8"/><path d="M21 9v6"/></svg>',
  info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9h.01"/></svg>',
  camera: '<svg viewBox="0 0 24 24"><path d="M4 7h3l2-3h6l2 3h3a2 2 0 0 1 2 2v10H2V9a2 2 0 0 1 2-2Z"/><circle cx="12" cy="13" r="3"/></svg>',
};

const shell = initSharedShell({
  helpTitle: 'Settings & Profile',
  helpBody: 'Update your profile, review account security, and manage local notification preferences.',
  helpLinkHref: '#settings-about',
  helpLinkText: 'About VisionSort',
  onProfileUpdate: (updated) => {
    account = updated;
    if (updated?.avatar_url) {
      delete savedLocal.photo;
      try { localStorage.setItem(storageKey(updated.id), JSON.stringify(savedLocal)); } catch {}
    }
    updateProfilePreview();
  },
});

function photoUrlForProfile() {
  if (account?.avatar_url) {
    const apiRoot = String(API_BASE || '').replace(/\/+$/, '');
    return /^https?:\/\//i.test(account.avatar_url)
      ? account.avatar_url
      : `${apiRoot}${account.avatar_url.startsWith('/') ? '' : '/'}${account.avatar_url}`;
  }
  return pendingPhoto || savedLocal.photo || '';
}

function roleLabel(role) {
  return ({ admin: 'Administrator', supervisor: 'Supervisor', inspector: 'Inspector' })[String(role || '').toLowerCase()] || 'Inspector';
}
function initials(name) { return String(name || 'V').trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase(); }
function readLocal(userId) {
  try { return JSON.parse(localStorage.getItem(storageKey(userId)) || '{}'); } catch { return {}; }
}
function toggleRow(icon, title, description, key, checked, options = {}) {
  const control = options.disabled
    ? `<span class="status-chip">${safe(options.status || 'Not configured')}</span>`
    : `<label class="switch"><input type="checkbox" data-setting="${safe(key)}" ${checked ? 'checked' : ''}><span class="switch-track"></span><span class="sr-only">${safe(title)}</span></label>`;
  return `<div class="setting-row"><span class="setting-row-icon">${icons[icon]}</span><div class="setting-row-copy"><b>${safe(title)}</b><small>${safe(description)}</small></div>${control}</div>`;
}

function render() {
  const local = savedLocal;
  const name = account.name || '';
  const photoUrl = photoUrlForProfile();
  const image = photoUrl ? `<img src="${safe(photoUrl)}" alt="Profile photo">` : `<span>${safe(initials(name))}</span>`;
  $('#page').innerHTML = `
    <main class="content settings-page">
      <div class="settings-layout">
        <aside class="profile-card panel">
          <div class="profile-cover"><span></span><span></span></div>
          <div class="profile-photo-wrap"><div class="profile-photo" id="profile-photo">${image}</div><label for="photo-input" class="photo-change" title="Change or edit photo" aria-label="Change or edit profile photo">${icons.camera}</label><input id="photo-input" type="file" accept="image/png,image/jpeg,image/webp" hidden></div>
          <div class="profile-identity"><h2 id="summary-name">${safe(name)}</h2><span class="role-badge" id="summary-role">${safe(roleLabel(account.role))}</span><p>${icons.mail}<span id="summary-email">${safe(account.email || '')}</span></p><p>${icons.phone}<span id="summary-phone">${safe(local.phone || 'Add phone number')}</span></p><p>${icons.pin}<span id="summary-location">${safe(local.location || 'Add your location')}</span></p><p>${icons.calendar}<span>VisionSort account</span></p></div>
          <nav class="settings-local-nav" aria-label="Settings sections">
            <button class="local-nav-link active" type="button" data-target="profile-information">${icons.profile}<span>Profile Information</span><b>›</b></button>
            <button class="local-nav-link" type="button" data-target="security-settings">${icons.lock}<span>Security &amp; Password</span></button>
            <button class="local-nav-link" type="button" data-target="notification-settings">${icons.bell}<span>Notifications</span></button>
            <button class="local-nav-link" type="button" data-target="preference-settings">${icons.sliders}<span>Preferences</span></button>
            <button class="local-nav-link" type="button" data-target="settings-about">${icons.info}<span>About VisionSort</span></button>
          </nav>
        </aside>

        <div class="settings-main-column">
          <nav class="settings-tabs panel" aria-label="Settings categories">
            <button class="settings-tab active" type="button" data-target="profile-information">${icons.profile}<span>Profile Information</span></button>
            <button class="settings-tab" type="button" data-target="security-settings">${icons.lock}<span>Security &amp; Password</span></button>
            <button class="settings-tab" type="button" data-target="notification-settings">${icons.bell}<span>Notifications</span></button>
            <button class="settings-tab" type="button" data-target="preference-settings">${icons.sliders}<span>Preferences</span></button>
          </nav>

          <section class="settings-panel panel" id="profile-information">
            <div class="section-heading"><span class="section-icon">${icons.profile}</span><div><h2>Personal Information</h2><p>Update your personal details and profile information.</p></div></div>
            <div class="profile-edit-grid">
              <div class="edit-photo"><div class="edit-photo-image" id="edit-photo-image">${image}<label for="photo-input" title="Edit photo">✎</label></div><div class="edit-photo-actions"><label class="button button-outline change-photo-button" for="photo-input">✎ &nbsp; ${photoUrl ? 'Change / Edit Photo' : 'Upload Photo'}</label><button class="button button-outline remove-photo-button" id="remove-photo-btn" type="button" ${photoUrl ? '' : 'hidden'}>Remove</button></div><small>JPG, PNG, WebP (Max 5 MB)</small></div>
              <div class="form-grid">
                <label class="settings-field"><span>Full Name <i>*</i></span><div class="field-wrap">${icons.profile}<input id="full-name" name="name" required maxlength="100" value="${safe(name)}" autocomplete="name"></div></label>
                <label class="settings-field"><span>Job Role</span><div class="field-wrap">${icons.devices}<input value="${safe(roleLabel(account.role))}" readonly></div></label>
                <label class="settings-field"><span>Email Address <i>*</i></span><div class="field-wrap">${icons.mail}<input value="${safe(account.email || '')}" readonly type="email"></div></label>
                <label class="settings-field"><span>Department</span><div class="field-wrap">${icons.sliders}<input id="department" value="${safe(local.department || '')}" placeholder="e.g. Quality Inspection"></div></label>
                <label class="settings-field"><span>Phone Number</span><div class="field-wrap">${icons.phone}<input id="phone" type="tel" value="${safe(local.phone || '')}" placeholder="Add phone number" autocomplete="tel"></div></label>
                <label class="settings-field"><span>Location</span><div class="field-wrap">${icons.pin}<input id="location" value="${safe(local.location || '')}" placeholder="City, region" autocomplete="address-level2"></div></label>
              </div>
            </div>
          </section>

          <div class="settings-bottom-grid">
            <section class="settings-panel panel" id="security-settings">
              <div class="section-heading"><span class="section-icon">${icons.lock}</span><div><h2>Security &amp; Password</h2><p>Keep your account secure with email OTP verification.</p></div></div>
              <button class="setting-row action-row" id="toggle-pw-update" type="button"><span class="setting-row-icon">${icons.key}</span><span class="setting-row-copy"><b>Update Password</b><small>Verify with an OTP sent to ${safe(account.email || 'your registered email')}</small></span><b class="row-chevron">›</b></button>
              <div class="pw-otp-box" id="pw-otp-box" hidden>
                <div class="pw-otp-actions">
                  <button class="button button-primary" id="request-pw-otp" type="button">Send Verification OTP</button>
                  <button class="button button-outline" id="cancel-pw-update" type="button">Close</button>
                </div>
                <div class="pw-otp-fields" id="pw-otp-fields" hidden>
                  <label class="settings-field"><span>6-Digit Email OTP</span><div class="field-wrap">${icons.lock}<input id="pw-otp-code" type="text" inputmode="numeric" maxlength="6" placeholder="Enter 6-digit OTP"></div></label>
                  <label class="settings-field"><span>New Password</span><div class="field-wrap">${icons.key}<input id="pw-new" type="password" minlength="8" placeholder="Min 8 chars, upper, lower, number"></div></label>
                  <label class="settings-field"><span>Confirm New Password</span><div class="field-wrap">${icons.key}<input id="pw-confirm" type="password" minlength="8" placeholder="Confirm new password"></div></label>
                  <button class="button button-primary" id="verify-pw-otp" type="button">Verify OTP &amp; Update Password</button>
                </div>
                <p class="pw-otp-msg" id="pw-otp-msg" role="status"></p>
              </div>
              <div class="setting-row"><span class="setting-row-icon">${icons.shield}</span><span class="setting-row-copy"><b>Email OTP Verification</b><small>${otpConfig.smtp_configured ? `Sending via ${safe(otpConfig.sender_email || 'configured email')} (${otpConfig.delivery === 'gmail_api' ? 'Gmail API' : 'SMTP'})` : 'Configure Gmail API credentials in .env.'}</small></span><span class="status-chip ${otpConfig.smtp_configured ? 'active' : ''}">${otpConfig.gmail_configured ? 'Gmail API Ready' : otpConfig.smtp_configured ? 'SMTP Ready' : 'Email Required'}</span></div>
              <button class="setting-row action-row signout-row" id="signout-device" type="button"><span class="setting-row-icon">${icons.devices}</span><span class="setting-row-copy"><b>Current Session</b><small>Sign out of this device</small></span><b class="row-chevron">›</b></button>
            </section>
            <section class="settings-panel panel" id="notification-settings">
              <div class="section-heading"><span class="section-icon">${icons.bell}</span><div><h2>Notification Preferences</h2><p>Choose which in-app updates you want to receive.</p></div></div>
              ${toggleRow('check', 'Inspection Completion', 'Show a notice when an inspection is finished.', 'inspectionCompletion', local.notifications?.inspectionCompletion ?? true)}
              ${toggleRow('warning', 'Defect Alerts', 'Show alerts for inspections that need review.', 'defectAlerts', local.notifications?.defectAlerts ?? true)}
              ${toggleRow('chart', 'Reports & Summaries', 'Include report updates in your activity notices.', 'reports', local.notifications?.reports ?? false)}
              ${toggleRow('megaphone', 'System Updates', 'Show VisionSort product announcements.', 'systemUpdates', local.notifications?.systemUpdates ?? true)}
            </section>
          </div>

          <div class="settings-bottom-grid secondary-settings-grid">
            <section class="settings-panel panel" id="preference-settings">
              <div class="section-heading"><span class="section-icon">${icons.sliders}</span><div><h2>Preferences</h2><p>Choose how VisionSort appears on this device.</p></div></div>
              <label class="settings-field preference-field"><span>Date Format</span><div class="field-wrap">${icons.calendar}<select id="date-format"><option value="short" ${local.dateFormat === 'short' ? 'selected' : ''}>Dec 12, 2026</option><option value="day-first" ${local.dateFormat === 'day-first' ? 'selected' : ''}>12 Dec 2026</option><option value="iso" ${local.dateFormat === 'iso' ? 'selected' : ''}>2026-12-12</option></select></div></label>
              <div class="setting-row"> <span class="setting-row-icon">${icons.info}</span><span class="setting-row-copy"><b>Appearance</b><small>VisionSort light theme</small></span><span class="status-chip">Default</span></div>
              <p class="local-note">Your profile name and photo are saved to your VisionSort account. Contact details and notification preferences are stored in this browser.</p>
            </section>
            <section class="settings-panel panel about-panel" id="settings-about">
              <div class="section-heading"><span class="section-icon">${icons.info}</span><div><h2>About VisionSort</h2><p>AI-assisted visual quality inspection.</p></div></div>
              <div class="about-mark">V</div><b>VisionSort</b><p>Inspect, classify and verify images across products and materials.</p><span class="status-chip">Account: ${safe(roleLabel(account.role))}</span>
            </section>
          </div>

          <div class="settings-savebar"><p class="save-message" id="save-message" role="status" aria-live="polite"></p><button class="button button-outline" id="discard-changes" type="button">Discard Changes</button><button class="button button-primary" id="save-changes" type="button">${icons.check} Save Changes</button></div>
        </div>
      </div>
    </main>`;
  bindControls();
  updateProfilePreview();
}

function collectLocalSettings() {
  const notifications = {};
  document.querySelectorAll('[data-setting]').forEach((input) => { notifications[input.dataset.setting] = input.checked; });
  return {
    phone: $('#phone').value.trim(),
    location: $('#location').value.trim(),
    department: $('#department').value.trim(),
    dateFormat: $('#date-format').value,
    notifications,
    photo: pendingPhoto ?? savedLocal.photo ?? null,
  };
}

function updateProfilePreview() {
  const name = $('#full-name').value.trim() || account.name || 'VisionSort User';
  const role = roleLabel(account.role);
  $('#summary-name').textContent = name;
  $('#summary-role').textContent = role;
  $('#summary-email').textContent = account.email || '';
  $('#summary-phone').textContent = $('#phone').value.trim() || 'Add phone number';
  $('#summary-location').textContent = $('#location').value.trim() || 'Add your location';
  const photoUrl = photoUrlForProfile();
  const avatar = photoUrl ? `<img src="${safe(photoUrl)}" alt="Profile photo">` : `<span>${safe(initials(name))}</span>`;
  $('#profile-photo').innerHTML = avatar;
  $('#edit-photo-image').innerHTML = `${avatar}<label for="photo-input" title="Edit photo">✎</label>`;
  const changeLabel = $('.change-photo-button');
  if (changeLabel) changeLabel.innerHTML = `✎ &nbsp; ${photoUrl ? 'Change / Edit Photo' : 'Upload Photo'}`;
  const removeBtn = $('#remove-photo-btn');
  if (removeBtn) removeBtn.hidden = !photoUrl;
}

function focusSection(id) {
  currentTab = id;
  document.querySelectorAll('[data-target]').forEach((button) => button.classList.toggle('active', button.dataset.target === id));
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function bindControls() {
  document.querySelectorAll('[data-target]').forEach((button) => button.addEventListener('click', () => focusSection(button.dataset.target)));
  $('#full-name').addEventListener('input', updateProfilePreview);
  $('#phone').addEventListener('input', updateProfilePreview);
  $('#location').addEventListener('input', updateProfilePreview);
  $('#photo-input').addEventListener('change', loadPhoto);
  $('#remove-photo-btn')?.addEventListener('click', removePhoto);
  $('#save-changes').addEventListener('click', saveChanges);
  $('#discard-changes').addEventListener('click', discardChanges);
  $('#signout-device').addEventListener('click', logout);
  $('#toggle-pw-update')?.addEventListener('click', () => {
    const box = $('#pw-otp-box');
    if (box) box.hidden = !box.hidden;
  });
  $('#cancel-pw-update')?.addEventListener('click', () => {
    const box = $('#pw-otp-box');
    if (box) box.hidden = true;
  });
  $('#request-pw-otp')?.addEventListener('click', async () => {
    const btn = $('#request-pw-otp'), note = $('#pw-otp-msg');
    btn.disabled = true; note.classList.remove('error'); note.textContent = 'Sending OTP…';
    try {
      const res = await api('/api/auth/change-password/request-otp', { method: 'POST' });
      $('#pw-otp-fields').hidden = false;
      note.textContent = res.message || 'Verification OTP sent to your registered email.';
    } catch (err) {
      note.classList.add('error');
      note.textContent = err.message || 'Could not send OTP.';
    } finally { btn.disabled = false; }
  });
  $('#verify-pw-otp')?.addEventListener('click', async () => {
    const btn = $('#verify-pw-otp'), note = $('#pw-otp-msg');
    const otp = $('#pw-otp-code').value.trim(), pwd = $('#pw-new').value, conf = $('#pw-confirm').value;
    note.classList.remove('error');
    if (!/^\d{6}$/.test(otp)) { note.classList.add('error'); note.textContent = 'Enter the 6-digit OTP.'; return; }
    if (pwd !== conf) { note.classList.add('error'); note.textContent = 'New passwords do not match.'; return; }
    if (!/[A-Z]/.test(pwd) || !/[a-z]/.test(pwd) || !/[0-9]/.test(pwd) || pwd.length < 8) {
      note.classList.add('error'); note.textContent = 'Use at least 8 characters with uppercase, lowercase, and a number.'; return;
    }
    btn.disabled = true; note.textContent = 'Updating password…';
    try {
      const res = await api('/api/auth/change-password/verify-otp', { method: 'POST', body: JSON.stringify({ otp, new_password: pwd }) });
      note.textContent = res.message || 'Password updated successfully.';
      $('#pw-otp-code').value = ''; $('#pw-new').value = ''; $('#pw-confirm').value = '';
      $('#pw-otp-fields').hidden = true;
    } catch (err) {
      note.classList.add('error');
      note.textContent = err.message || 'Could not update password.';
    } finally { btn.disabled = false; }
  });
}

async function resizeImageDataUrl(file) {
  const image = new Image();
  image.src = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
  await image.decode();
  const canvas = document.createElement('canvas');
  const scale = Math.min(1, 512 / Math.max(image.naturalWidth, image.naturalHeight));
  canvas.width = Math.round(image.naturalWidth * scale);
  canvas.height = Math.round(image.naturalHeight * scale);
  canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', .82);
}

async function loadPhoto(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) {
    $('#save-message').textContent = 'Choose a JPG, PNG, or WebP image under 5 MB.';
    $('#save-message').classList.add('error');
    return;
  }
  const msg = $('#save-message');
  msg.classList.remove('error');
  msg.textContent = 'Uploading profile photo…';
  try {
    if (account?.id) {
      try {
        const form = new FormData();
        form.append('file', file);
        account = await api('/api/auth/profile/photo', { method: 'POST', body: form });
        pendingPhoto = null;
        delete savedLocal.photo;
        try { localStorage.setItem(storageKey(account.id), JSON.stringify(savedLocal)); } catch {}
        shell.applyShellData(account, shellInspections);
        shell.broadcastProfileSync?.();
        updateProfilePreview();
        msg.textContent = 'Profile photo saved to your VisionSort account.';
        return;
      } catch (uploadErr) {
        if (!/404/.test(String(uploadErr?.message || ''))) throw uploadErr;
        pendingPhoto = await resizeImageDataUrl(file);
        savedLocal.photo = pendingPhoto;
        try { localStorage.setItem(storageKey(account.id), JSON.stringify(savedLocal)); } catch {}
        shell.applyShellData(account, shellInspections);
        shell.broadcastProfileSync?.();
        updateProfilePreview();
        msg.textContent = 'Photo updated in your browser. Restart the VisionSort backend server to save it to your account database.';
        return;
      }
    }
    pendingPhoto = await resizeImageDataUrl(file);
    savedLocal.photo = pendingPhoto;
    shell.applyShellData(account, shellInspections);
    updateProfilePreview();
    msg.textContent = 'Photo preview ready.';
  } catch (err) {
    msg.classList.add('error');
    msg.textContent = err?.message || 'Could not upload profile photo. Choose a JPG, PNG, or WebP photo.';
  } finally {
    event.target.value = '';
  }
}

async function removePhoto() {
  const msg = $('#save-message');
  msg.classList.remove('error');
  msg.textContent = 'Removing profile photo…';
  try {
    if (account?.id) {
      try {
        account = await api('/api/auth/profile/photo', { method: 'DELETE' });
      } catch (delErr) {
        if (!/404/.test(String(delErr?.message || ''))) throw delErr;
        account = { ...account, avatar_url: '' };
      }
    }
    pendingPhoto = null;
    delete savedLocal.photo;
    if (account?.id) {
      try { localStorage.setItem(storageKey(account.id), JSON.stringify(savedLocal)); } catch {}
    }
    shell.applyShellData(account, shellInspections);
    shell.broadcastProfileSync?.();
    updateProfilePreview();
    msg.textContent = 'Profile photo removed.';
  } catch (err) {
    msg.classList.add('error');
    msg.textContent = err?.message || 'Could not remove profile photo.';
  }
}

async function saveChanges() {
  const save = $('#save-changes');
  if (!account?.id) { $('#save-message').textContent = 'Connect to the VisionSort backend to save account changes.'; $('#save-message').classList.add('error'); return; }
  const name = $('#full-name').value.trim();
  if (!name) { $('#full-name').focus(); $('#save-message').textContent = 'Enter your full name.'; return; }
  save.disabled = true;
  const message = $('#save-message'); message.textContent = 'Saving changes…'; message.classList.remove('error');
  const local = collectLocalSettings();
  let profileSaved = false;
  try {
    if (name !== account.name) {
      account = await api('/api/auth/profile', { method: 'PATCH', body: JSON.stringify({ name }) });
      profileSaved = true;
    }
    localStorage.setItem(storageKey(account.id), JSON.stringify(local));
    savedLocal = local;
    pendingPhoto = null;
    shell.applyShellData(account, shellInspections);
    shell.broadcastProfileSync?.();
    $('#save-message').textContent = profileSaved ? 'Profile and preferences saved.' : 'Preferences saved on this device.';
    updateProfilePreview();
  } catch (error) {
    message.textContent = `Could not save your account name: ${error.message}. Your other settings were not changed.`;
    message.classList.add('error');
  } finally { save.disabled = false; }
}

function discardChanges() {
  pendingPhoto = null;
  savedLocal = readLocal(account.id);
  render();
}

async function dataUrlToFile(dataUrl) {
  const res = await fetch(dataUrl);
  const blob = await res.blob();
  return new File([blob], 'profile-photo.jpg', { type: blob.type || 'image/jpeg' });
}

async function boot() {
  // Paint the complete page before waiting for authenticated API requests. This
  // keeps the reference UI visible even when the backend is temporarily offline.
  account = { id: null, name: 'Loading profile…', email: '', role: 'inspector' };
  savedLocal = {};
  render();
  try {
    const [{ profile, inspections }, otpRes] = await Promise.all([
      shell.hydrate(),
      api('/api/auth/otp/config', { auth: false }).catch(() => ({ smtp_configured: false, sender_email: null })),
    ]);
    if (!profile) throw new Error('Unable to load your account profile. Check that the backend is running and your session is valid.');
    account = profile;
    shellInspections = inspections || [];
    otpConfig = otpRes || otpConfig;
    savedLocal = readLocal(account.id);
    if (!account.avatar_url && savedLocal.photo) {
      try {
        const form = new FormData();
        form.append('file', await dataUrlToFile(savedLocal.photo));
        account = await api('/api/auth/profile/photo', { method: 'POST', body: form });
        delete savedLocal.photo;
        try { localStorage.setItem(storageKey(account.id), JSON.stringify(savedLocal)); } catch {}
        shell.applyShellData(account, shellInspections);
        shell.broadcastProfileSync?.();
      } catch {
        shell.applyShellData(account, shellInspections);
      }
    }
    render();
  } catch (error) {
    const message = $('#save-message');
    if (message) { message.textContent = `${error.message} The settings layout is available, but account details and saving need the backend.`; message.classList.add('error'); }
    const save = $('#save-changes'); if (save) save.disabled = true;
  }
}

boot();
