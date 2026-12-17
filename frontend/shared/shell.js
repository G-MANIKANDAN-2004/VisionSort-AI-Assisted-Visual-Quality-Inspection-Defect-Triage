import { API_BASE, api, escapeHtml, logout, requireAuth, token } from './api.js';

const THEME_KEY = 'visionsort_theme';
const AVATAR_CACHE_KEY = 'visionsort_avatar_cache';
const PROFILE_SYNC_KEY = 'visionsort_profile_sync';

function getStoredTheme() {
  try {
    return localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

function parseJwtSub() {
  try {
    const raw = token();
    if (!raw || !raw.includes('.')) return '';
    const payload = JSON.parse(atob(raw.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
    return String(payload?.sub || '');
  } catch {
    return '';
  }
}

function readAvatarCache() {
  try {
    const cached = JSON.parse(localStorage.getItem(AVATAR_CACHE_KEY) || 'null');
    if (!cached || !cached.sub) return null;
    const activeSub = parseJwtSub();
    if (activeSub && cached.sub !== activeSub) return null;
    return cached;
  } catch {
    return null;
  }
}

function writeAvatarCache(profile, resolvedSrc = '') {
  if (!profile) return;
  try {
    const sub = parseJwtSub() || String(profile.id || '');
    localStorage.setItem(AVATAR_CACHE_KEY, JSON.stringify({
      sub,
      id: profile.id || null,
      name: profile.name || '',
      role: profile.role || '',
      email: profile.email || '',
      avatar_url: profile.avatar_url || '',
      cachedSrc: resolvedSrc || '',
    }));
  } catch {}
}

function applyDocumentTheme(theme) {
  const mode = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = mode;
  document.documentElement.style.colorScheme = mode;
  if (document.body) document.body.dataset.theme = mode;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', mode === 'dark' ? '#0f172a' : '#eef2f7');
  const toggle = document.getElementById('theme-toggle');
  if (toggle) {
    const nextLabel = mode === 'dark' ? 'Light Mode' : 'Dark Mode';
    const sunSvg = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2m0 14.6v2.2M4.9 4.9l1.6 1.6m11 11 1.6 1.6M2.5 12h2.2m14.6 0h2.2M4.9 19.1l1.6-1.6m11-11 1.6-1.6"/></svg>';
    const moonSvg = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.4 14.8A8.5 8.5 0 0 1 9.2 3.6a8.5 8.5 0 1 0 11.2 11.2Z"/></svg>';
    toggle.setAttribute('aria-pressed', String(mode === 'dark'));
    toggle.setAttribute('aria-label', `Switch to ${nextLabel}`);
    toggle.setAttribute('title', `Switch to ${nextLabel}`);
    toggle.innerHTML = `${mode === 'dark' ? sunSvg : moonSvg}<span>${mode === 'dark' ? 'Light' : 'Dark'}</span>`;
  }
  return mode;
}

applyDocumentTheme(getStoredTheme());


/**
 * Wire up the shared sidebar collapse, mobile menu drawer, search,
 * notification/help/profile popovers, and user/notification API hydration
 * on pages that render the standard `.dashboard-shell` markup.
 */
export function initSharedShell({
  helpTitle = 'VisionSort Guide',
  helpBody = 'Use the navigation menu to move between inspection and review pages.',
  helpLinkHref = '../inspection-history/',
  helpLinkText = 'View inspection history',
  onSearch = null,
  onProfileUpdate = null,
} = {}) {
  requireAuth();

  const shell = document.getElementById('dashboard-shell');

  // Keep the navigation generated from one canonical list so each internal
  // page has identical labels, order, destinations, and active-state behavior.
  const sidebar = document.getElementById('sidebar');
  const currentPage = location.pathname.split('/').filter(Boolean).pop() || 'dashboard';
  const navItems = [
    ['dashboard', 'Dashboard', '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-6v-7h-4v7H4a1 1 0 0 1-1-1z"/></svg>'],
    ['image-inspection', 'Image Inspection', '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8" cy="9" r="1.5"/><path d="m4 17 5-5 3 3 3-4 5 6"/></svg>'],
    ['live-monitoring', 'Live Inspection Monitoring', '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/></svg>'],
    ['inspection-results', 'Inspection Results', '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 4H6a2 2 0 0 0-2 2v14h16V6a2 2 0 0 0-2-2h-2"/><rect x="9" y="2" width="6" height="4" rx="1"/><path d="m8 12 2 2 5-5"/></svg>'],
    ['defect-classification', 'Defect Classification', '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/></svg>'],
    ['inspection-history', 'Inspection History', '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>'],
    ['product-management', 'Product Management', '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/></svg>'],
    ['settings', 'Settings & Profile', '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.6a8 8 0 0 1-1.6.9l-.3 1.8h-2.8l-.3-1.8a8 8 0 0 1-1.6-.9l-1.7.6-1.4-2.4 1.4-1.1a7 7 0 0 1 0-1.9l-1.4-1.1 1.4-2.4 1.7.6a8 8 0 0 1 1.6-.9l.3-1.8h2.8l.3 1.8a8 8 0 0 1 1.6.9l1.7-.6 1.4 2.4-1.4 1.1a7 7 0 0 1-.1 1.8z"/></svg>'],
  ];
  const brand = sidebar?.querySelector('.brand');
  if (brand) {
    brand.href = '../dashboard/';
    brand.setAttribute('aria-label', 'VisionSort Dashboard');
    brand.innerHTML = '<span class="brand-mark" aria-hidden="true">V</span><span>VisionSort</span>';
  }
  const nav = sidebar?.querySelector('.primary-nav');
  if (nav) {
    nav.innerHTML = navItems.map(([slug, label, icon]) =>
      `<a class="nav-link${slug === currentPage ? ' active' : ''}" href="../${slug}/"${slug === currentPage ? ' aria-current="page"' : ''}><span class="nav-icon">${icon}</span><b>${label}</b></a>`
    ).join('');
  }
  if (sidebar) {
    [...sidebar.children].forEach((child) => {
      if (child !== brand && child !== nav) child.remove();
    });
    const signout = document.createElement('button');
    signout.className = 'sidebar-signout';
    signout.type = 'button';
    signout.id = 'logout-button';
    signout.innerHTML = '<span class="nav-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M10 17l5-5-5-5m5 5H3m10-9h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6"/></svg></span><b>Sign out</b>';
    sidebar.append(signout);
  }
  const header = document.querySelector('.topbar');
  const notifications = document.getElementById('notifications');
  if (notifications) {
    const count = notifications.querySelector('#notification-count')?.outerHTML || '<i id="notification-count">0</i>';
    notifications.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12h4"/></svg>' + count;
  }
  if (header) {
    if (!header.querySelector('#menu-toggle')) {
      const toggle = document.createElement('button');
      toggle.className = 'menu-toggle';
      toggle.id = 'menu-toggle';
      toggle.type = 'button';
      toggle.setAttribute('aria-label', 'Open navigation');
      toggle.innerHTML = '<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
      header.prepend(toggle);
    }
    if (!header.querySelector('#search')) {
      const search = document.createElement('label');
      search.className = 'search-box';
      search.innerHTML = '<span aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="10.8" cy="10.8" r="7"/><path d="m16 16 5 5"/></svg></span><input id="search" type="search" placeholder="Search inspections, products…" aria-label="Search inspections and products">';
      header.querySelector('.top-actions')?.before(search);
    }
    const menuToggle = header.querySelector('#menu-toggle');
    if (menuToggle) {
      menuToggle.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
      menuToggle.setAttribute('aria-label', 'Open navigation');
    }
    const searchBox = header.querySelector('.search-box,.global-search');
    if (searchBox) {
      searchBox.classList.remove('global-search');
      searchBox.classList.add('search-box');
      searchBox.querySelector('kbd')?.remove();
      let searchIcon = searchBox.querySelector('span');
      if (!searchIcon) {
        searchIcon = document.createElement('span');
        searchBox.prepend(searchIcon);
      }
      searchIcon.setAttribute('aria-hidden', 'true');
      searchIcon.innerHTML = '<svg viewBox="0 0 24 24"><circle cx="10.8" cy="10.8" r="7"/><path d="m16 16 5 5"/></svg>';
    }
    if (!header.querySelector('#help')) {
      const help = document.createElement('button');
      help.className = 'icon-button';
      help.id = 'help';
      help.type = 'button';
      help.setAttribute('aria-label', 'Help');
      help.textContent = '?';
      header.querySelector('.top-divider')?.before(help);
    }
    if (!header.querySelector('#theme-toggle')) {
      const themeBtn = document.createElement('button');
      themeBtn.className = 'theme-toggle';
      themeBtn.id = 'theme-toggle';
      themeBtn.type = 'button';
      const topActions = header.querySelector('.top-actions');
      const profileBtn = header.querySelector('#profile-menu');
      if (profileBtn && profileBtn.parentElement === topActions) {
        topActions.insertBefore(themeBtn, profileBtn);
      } else {
        topActions?.append(themeBtn);
      }
    }
    applyDocumentTheme(getStoredTheme());
    document.getElementById('theme-toggle')?.addEventListener('click', () => {
      const next = getStoredTheme() === 'dark' ? 'light' : 'dark';
      try { localStorage.setItem(THEME_KEY, next); } catch {}
      applyDocumentTheme(next);
    });
    const profileArrow = header.querySelector('#profile-menu > span:last-child');
    if (profileArrow && profileArrow.id !== 'avatar' && profileArrow.id !== 'user-name') {
      profileArrow.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5"/></svg>';
    }
  }

  shell?.classList.remove('collapsed');

  document.getElementById('menu-toggle')?.addEventListener('click', () => shell?.classList.toggle('menu-open'));
  document.getElementById('menu-backdrop')?.addEventListener('click', () => shell?.classList.remove('menu-open'));

  const searchInput = document.getElementById('search');
  if (onSearch) {
    searchInput?.addEventListener('input', () => onSearch(searchInput.value));
  } else {
    searchInput?.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && searchInput.value.trim()) {
        event.preventDefault();
        location.href = `../inspection-history/?q=${encodeURIComponent(searchInput.value.trim())}`;
      }
    });
  }

  const popover = document.getElementById('header-popover');
  const showPopover = (html) => {
    if (!popover) return;
    popover.innerHTML = html;
    popover.hidden = false;
  };

  let shellProfile = null;
  let shellInspections = [];

  const broadcastProfileSync = () => {
    try { localStorage.setItem(PROFILE_SYNC_KEY, String(Date.now())); } catch {}
  };

  const resolveAvatarSrc = (profile) => {
    const apiRoot = String(API_BASE || '').replace(/\/+$/, '');
    if (profile?.avatar_url) {
      return /^https?:\/\//i.test(profile.avatar_url)
        ? profile.avatar_url
        : `${apiRoot}${profile.avatar_url.startsWith('/') ? '' : '/'}${profile.avatar_url}`;
    }
    const uid = profile?.id || readAvatarCache()?.id;
    if (uid) {
      try {
        const local = JSON.parse(localStorage.getItem(`visionsort-settings-${uid}`) || '{}');
        if (local?.photo) return local.photo;
      } catch {}
    }
    if (profile?.cachedSrc) return profile.cachedSrc;
    return '';
  };

  const renderAvatarInto = (el, profile) => {
    if (!el) return;
    const src = resolveAvatarSrc(profile);
    const label = (profile?.name || 'V').trim();
    const fallback = label.slice(0, 1).toUpperCase() || 'V';
    if (src) {
      el.classList.add('has-photo');
      const existing = el.querySelector('img');
      if (existing && existing.getAttribute('src') === src) return;
      el.innerHTML = '';
      const img = document.createElement('img');
      img.src = src;
      img.alt = label;
      img.addEventListener('error', () => {
        el.classList.remove('has-photo');
        el.textContent = fallback;
      }, { once: true });
      el.append(img);
    } else {
      el.classList.remove('has-photo');
      el.textContent = fallback;
    }
  };

  const applyShellData = (profile, inspections) => {
    shellProfile = profile || null;
    shellInspections = Array.isArray(inspections) ? inspections : [];
    if (shellProfile) {
      const nameEl = document.getElementById('user-name');
      const roleEl = document.getElementById('user-role');
      const avatarEl = document.getElementById('avatar');
      if (nameEl) nameEl.textContent = shellProfile.name || 'VisionSort User';
      if (roleEl) roleEl.textContent = shellProfile.role || 'Inspector';
      renderAvatarInto(avatarEl, shellProfile);
      writeAvatarCache(shellProfile, resolveAvatarSrc(shellProfile));
    }
    const notifEl = document.getElementById('notification-count');
    if (notifEl) {
      notifEl.textContent = shellInspections.filter((item) => item.verdict === 'NEEDS_REVIEW').length;
    }
  };

  const cachedProfile = readAvatarCache();
  if (cachedProfile) {
    applyShellData(cachedProfile, []);
  }

  const renderProfilePopover = (statusMsg = '', isError = false) => {
    const src = resolveAvatarSrc(shellProfile);
    const name = shellProfile?.name || 'VisionSort User';
    const initial = name.trim().slice(0, 1).toUpperCase() || 'V';
    const avatarHtml = src
      ? `<img src="${escapeHtml(src)}" alt="${escapeHtml(name)}">`
      : escapeHtml(initial);
    showPopover(`
      <div class="popover-profile-head">
        <span class="popover-avatar">${avatarHtml}</span>
        <div>
          <b>${escapeHtml(name)}</b>
          <small>${escapeHtml(shellProfile?.email || '')} · ${escapeHtml(shellProfile?.role || '')}</small>
        </div>
      </div>
      <div class="popover-photo-actions">
        <input type="file" id="shell-photo-input" accept="image/png,image/jpeg,image/webp" hidden>
        <button type="button" class="popover-photo-btn" id="popover-change-photo">✎ ${src ? 'Change / Edit Photo' : 'Upload Photo'}</button>
        ${src ? '<button type="button" class="popover-photo-remove" id="popover-remove-photo">Remove</button>' : ''}
      </div>
      ${statusMsg ? `<p class="popover-photo-status${isError ? ' error' : ''}">${escapeHtml(statusMsg)}</p>` : ''}
      <p><a href="../settings/">Settings &amp; profile</a></p>
      <button id="logout-button" type="button">Sign out</button>
    `);
    document.getElementById('popover-change-photo')?.addEventListener('click', () => {
      document.getElementById('shell-photo-input')?.click();
    });
    document.getElementById('shell-photo-input')?.addEventListener('change', async (ev) => {
      const file = ev.target.files?.[0];
      if (!file) return;
      if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) {
        renderProfilePopover('Choose a JPG, PNG, or WebP photo under 5 MB.', true);
        return;
      }
      renderProfilePopover('Uploading photo…');
      try {
        const form = new FormData();
        form.append('file', file);
        const updated = await api('/api/auth/profile/photo', { method: 'POST', body: form });
        applyShellData(updated, shellInspections);
        broadcastProfileSync();
        onProfileUpdate?.(updated);
        renderProfilePopover('Profile photo updated.');
      } catch (err) {
        renderProfilePopover(err.message || 'Could not update photo.', true);
      }
    });
    document.getElementById('popover-remove-photo')?.addEventListener('click', async () => {
      renderProfilePopover('Removing photo…');
      try {
        const updated = await api('/api/auth/profile/photo', { method: 'DELETE' });
        if (updated?.id) {
          try {
            const key = `visionsort-settings-${updated.id}`;
            const local = JSON.parse(localStorage.getItem(key) || '{}');
            delete local.photo;
            localStorage.setItem(key, JSON.stringify(local));
          } catch {}
        }
        applyShellData(updated, shellInspections);
        broadcastProfileSync();
        onProfileUpdate?.(updated);
        renderProfilePopover('Profile photo removed.');
      } catch (err) {
        renderProfilePopover(err.message || 'Could not remove photo.', true);
      }
    });
  };

  document.getElementById('notifications')?.addEventListener('click', () => {
    const count = shellInspections.filter((item) => item.verdict === 'NEEDS_REVIEW').length;
    showPopover(`<b>Inspection activity</b><p>${count} inspection${count === 1 ? '' : 's'} need review.</p><a href="../inspection-history/">Open inspection history →</a>`);
  });

  document.getElementById('help')?.addEventListener('click', () => {
    showPopover(`<b>${escapeHtml(helpTitle)}</b><p>${escapeHtml(helpBody)}</p><a href="${escapeHtml(helpLinkHref)}">${escapeHtml(helpLinkText)}</a>`);
  });

  document.getElementById('profile-menu')?.addEventListener('click', () => {
    renderProfilePopover();
  });

  document.addEventListener('click', (event) => {
    if (!event.target.closest('#header-popover,#notifications,#help,#profile-menu')) {
      if (popover) popover.hidden = true;
    }
    if (event.target.closest('#logout-button')) {
      logout();
    }
  });

  const hydrate = async () => {
    const [profileRes, inspectionsRes] = await Promise.allSettled([
      api('/api/auth/me'),
      api('/api/inspections?limit=200'),
    ]);
    applyShellData(
      profileRes.status === 'fulfilled' ? profileRes.value : null,
      inspectionsRes.status === 'fulfilled' ? inspectionsRes.value : [],
    );
    return {
      profile: shellProfile,
      inspections: shellInspections,
    };
  };

  window.addEventListener('storage', (event) => {
    if (event.key === THEME_KEY) {
      applyDocumentTheme(getStoredTheme());
    }
    if (event.key === PROFILE_SYNC_KEY || event.key === AVATAR_CACHE_KEY || (shellProfile?.id && event.key === `visionsort-settings-${shellProfile.id}`)) {
      hydrate().catch(() => {});
    }
  });

  return {
    applyShellData,
    broadcastProfileSync,
    hydrate,
  };
}







