/* Standalone Web UI adapter for Role Manager */
(function () {
  'use strict';

  const params = new URLSearchParams(window.location.search);
  const token = params.get('token') || '';

  async function api(method, path, body) {
    const res = await fetch(path, {
      method,
      headers: {
        'X-Role-Token': token,
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    return res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
  }

  async function rpc(action, payload = {}) {
    switch (action) {
      case 'health':
        return api('GET', '/api/health');
      case 'config_get':
        return api('GET', '/api/config');
      case 'config_save':
        return api('POST', '/api/config', payload);
      case 'roles_list':
        return api('GET', '/api/roles');
      case 'role_detail':
        return api('GET', `/api/roles/${encodeURIComponent(payload.id || '')}`);
      case 'role_file_read':
        return api('GET', `/api/roles/${encodeURIComponent(payload.id || '')}/file?path=${encodeURIComponent(payload.path || '')}`);
      case 'role_file_write':
        return api('PUT', `/api/roles/${encodeURIComponent(payload.id || '')}/file`, payload);
      case 'role_init_module':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/init-module`, payload);
      case 'role_wish_add':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/wish`, payload);
      case 'role_create':
        return api('POST', '/api/roles', payload);
      case 'role_archive':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/archive`, {});
      case 'role_rename':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/rename`, { new_name: payload.new_name || '' });
      case 'role_avatar_gen':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/avatar`, { prompt: payload.prompt || '' });
      case 'avatars_sync':
        return api('POST', '/api/avatars/sync', { force: Boolean(payload.force) });
      case 'avatars_status':
        return api('GET', '/api/avatars/status');
      case 'templates_list':
        return api('GET', '/api/templates');
      case 'start_conversation':
        return { ok: false, error: '一键打开新对话请在 Antigravity 左侧栏「角色管理」中使用' };
      default:
        return { ok: false, error: `未知操作：${action}` };
    }
  }

  const app = window.createRoleManagerUI({
    mount: document.getElementById('app'),
    rpc,
    standalone: true,
  });

  if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    app.syncHostTheme('night');
  }
})();
