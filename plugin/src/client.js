/* Role Manager — Antigravity Host Client (Left-sidebar "角色管理器" + Shadow DOM Popover) */
(function () {
  'use strict';

  const boot = window.__ROLE_MANAGER_BOOT__ || {};
  const BINDING = boot.binding || '__roleManagerRpc';
  const CODE_HASH = boot.codeHash || 'v1';

  if (window.__roleManager && window.__roleManager.codeHash === CODE_HASH) {
    if (boot.initialCounts && typeof window.__roleManager.onCounts === 'function') {
      window.__roleManager.onCounts(boot.initialCounts);
    }
    return;
  }
  if (window.__roleManager && typeof window.__roleManager.stop === 'function') {
    try { window.__roleManager.stop(); } catch {}
  }

  const NAV_STYLE_ID = 'role-manager-nav-style';
  const NAV_TEST_ID = 'sidebar-nav-item-role-manager';
  const HOST_ID = 'role-manager-popover-host';
  const NAV_ICON = '<svg class="rm-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 19.5c0-3.6 2.9-6.5 6.5-6.5s6.5 2.9 6.5 6.5"/><circle cx="17.5" cy="9.5" r="2.2"/><path d="M17.5 14v5M15 16.5h5"/></svg>';

  let disposed = false;
  let reqSeq = 1;
  let counts = boot.initialCounts || {};
  let navBtn = null;
  let host = null;
  let ui = null;
  let scanTimer = null;
  let skinObserver = null;
  const pendingRpc = new Map();

  function rpc(action, payload = {}) {
    return new Promise((resolve) => {
      const fn = window[BINDING];
      if (typeof fn !== 'function') {
        resolve({ ok: false, offline: true, error: '插件后台未就绪，请稍后再试' });
        return;
      }
      const id = `rm_${reqSeq++}_${Date.now().toString(36)}`;
      const timer = setTimeout(() => {
        pendingRpc.delete(id);
        resolve({ ok: false, error: '请求超时' });
      }, 35000);
      pendingRpc.set(id, { resolve, timer });
      try {
        fn(JSON.stringify({ id, action, payload }));
      } catch (err) {
        clearTimeout(timer);
        pendingRpc.delete(id);
        resolve({ ok: false, error: String(err?.message || err) });
      }
    });
  }

  function resolveRpc(id, result) {
    const entry = pendingRpc.get(id);
    if (!entry) return;
    pendingRpc.delete(id);
    clearTimeout(entry.timer);
    entry.resolve(result || { ok: false, error: '空响应' });
  }

  function isHostDark() {
    const html = document.documentElement;
    if (html.classList.contains('dark') || html.getAttribute('data-theme') === 'dark') return true;
    if (html.classList.contains('light') || html.getAttribute('data-theme') === 'light') return false;
    return window.matchMedia?.('(prefers-color-scheme: dark)')?.matches || false;
  }

  function hostSkin() {
    return isHostDark() ? 'night' : 'her';
  }

  function ensureNavStyle() {
    if (document.getElementById(NAV_STYLE_ID)) return;
    const style = document.createElement('style');
    style.id = NAV_STYLE_ID;
    style.textContent = [
      '.rm-nav-item{display:flex;align-items:center;gap:6px;width:100%;height:32px;padding:6px 8px;border:0;border-radius:7px;background:transparent;color:var(--secondary-foreground,inherit);font:inherit;font-size:14px;font-weight:400;line-height:20px;text-align:left;cursor:pointer;transition:background-color .12s ease,color .12s ease;}',
      '.rm-nav-item:hover{background:var(--sidebar-muted,rgba(128,128,128,.12));color:var(--foreground,inherit);}',
      '.rm-nav-item[data-active="true"]{background:var(--sidebar-muted,rgba(128,128,128,.18));color:var(--foreground,inherit);font-weight:500;}',
      '.rm-nav-icon{width:16px;height:16px;flex:none;opacity:.85;}',
      '.rm-nav-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}',
    ].join('');
    document.head.appendChild(style);
  }

  function navigateConversation(convId) {
    if (!convId) return;
    if (ui) ui.close();
    try {
      window.history.pushState({}, '', `/c/${convId}`);
      window.dispatchEvent(new PopStateEvent('popstate'));
    } catch {}
  }

  function ensureUI() {
    if (ui && host && document.body.contains(host)) return;
    const old = document.getElementById(HOST_ID);
    if (old) old.remove();
    host = document.createElement('div');
    host.id = HOST_ID;
    document.body.appendChild(host);
    const shadow = host.attachShadow({ mode: 'open' });
    const style = document.createElement('style');
    style.textContent = String(boot.coreCss || '');
    shadow.appendChild(style);
    const mount = document.createElement('div');
    shadow.appendChild(mount);
    ui = window.createRoleManagerUI({
      mount,
      rpc,
      standalone: false,
      getAnchorRect: () => (navBtn ? navBtn.getBoundingClientRect() : null),
      onNavigate: navigateConversation,
      onOpenChange: (isOpen) => {
        if (navBtn) navBtn.setAttribute('data-active', isOpen ? 'true' : 'false');
      },
      onCountsChange: (c) => {
        counts = c || counts;
      },
    });
    ui.syncHostTheme(hostSkin());
  }

  function mountNavEntry() {
    if (disposed) return;
    ensureNavStyle();
    const customizations = document.querySelector('a[href="/customizations"]') || document.querySelector('[href="/customizations"]');
    const navContainer = customizations?.parentElement || document.querySelector('[data-testid="sidebar-navigation-items"]');
    if (!navContainer) return;

    const existing = document.querySelector(`[data-testid="${NAV_TEST_ID}"]`);
    if (existing && navContainer.contains(existing) && existing === navBtn) return;
    if (existing) existing.remove();

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'rm-nav-item';
    btn.setAttribute('data-testid', NAV_TEST_ID);
    btn.setAttribute('aria-label', '角色管理器');
    btn.innerHTML = `${NAV_ICON}<span class="rm-nav-label">角色管理器</span>`;
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      ensureUI();
      if (ui) {
        ui.syncHostTheme(hostSkin());
        ui.toggle();
      }
    });

    const hubNav = navContainer.querySelector('[data-testid="sidebar-nav-item-daily-session-hub"]');
    const inboxNav = navContainer.querySelector('[data-testid="sidebar-nav-item-tiny-inbox"]');
    const anchor = hubNav || inboxNav || customizations;
    if (anchor && anchor.parentElement === navContainer) anchor.insertAdjacentElement('afterend', btn);
    else navContainer.appendChild(btn);

    navBtn = btn;
    navBtn.setAttribute('data-active', ui && ui.isOpen() ? 'true' : 'false');
  }

  function onKeyDown(e) {
    if (e.key === 'Escape' && ui && ui.isOpen()) ui.close();
  }
  function onOutsidePointerDown(e) {
    if (!ui || !ui.isOpen()) return;
    const path = typeof e.composedPath === 'function' ? e.composedPath() : [e.target];
    if (navBtn && path.includes(navBtn)) return;
    if (host && path.includes(host)) return;
    ui.close();
  }
  window.addEventListener('keydown', onKeyDown, true);
  window.addEventListener('pointerdown', onOutsidePointerDown, true);

  skinObserver = new MutationObserver(() => {
    if (ui) ui.syncHostTheme(hostSkin());
  });
  if (document.body) {
    skinObserver.observe(document.body, {
      attributes: true,
      attributeFilter: ['data-theme', 'class', 'style'],
    });
  }

  mountNavEntry();
  ensureUI();
  scanTimer = setInterval(mountNavEntry, 1500);

  window.__roleManager = {
    codeHash: CODE_HASH,
    _resolve: resolveRpc,
    onCounts: (c) => { counts = c || counts; },
    open: () => { ensureUI(); ui && ui.open(); },
    stop: () => {
      disposed = true;
      clearInterval(scanTimer);
      if (skinObserver) skinObserver.disconnect();
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('pointerdown', onOutsidePointerDown, true);
      if (navBtn) navBtn.remove();
      if (host) host.remove();
    },
  };
})();
