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
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/archive`, {
          remove_from_registry: payload.remove_from_registry !== false,
        });
      case 'role_unarchive':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/unarchive`, {
          register_to_index: payload.register_to_index !== false,
        });
      case 'role_rename':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/rename`, { new_name: payload.new_name || '' });
      case 'team_pool_list':
        return api('GET', '/api/team/pool');
      case 'role_team_preview':
        return api('GET', `/api/roles/${encodeURIComponent(payload.id || '')}/team-preview`);
      case 'role_team_publish':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/publish-team`, payload);
      case 'repo_analyze':
        return api('POST', '/api/repo/analyze', { url: payload.url || '' });
      case 'repo_create':
        return api('POST', '/api/repo/create', payload);
      case 'ideas_list':
        return api('GET', '/api/ideas');
      case 'idea_add':
        return api('POST', '/api/ideas', { content: payload.content || '', tag: payload.tag || '交互' });
      case 'idea_update':
        return api('POST', `/api/ideas/${encodeURIComponent(payload.id || '')}/update`, payload);
      case 'idea_delete':
        return api('POST', `/api/ideas/${encodeURIComponent(payload.id || '')}/delete`, {});
      case 'insights_get': {
        const d = payload.days !== undefined ? payload.days : 30;
        const r = payload.refresh ? '1' : '0';
        return api('GET', `/api/insights?days=${encodeURIComponent(String(d))}&refresh=${r}`);
      }
      case 'role_event_record':
        return api('POST', '/api/events', {
          role_id: payload.role_id || '',
          type: payload.type || '',
          meta: payload.meta || {},
        });
      case 'role_avatar_gen':
        return api('POST', `/api/roles/${encodeURIComponent(payload.id || '')}/avatar`, { prompt: payload.prompt || '' });
      case 'avatar_generate_draft':
        return api('POST', '/api/avatars/generate', {
          name: payload.name || '',
          summary: payload.summary || '',
          scenarios: payload.scenarios || '',
          values: payload.values || '',
          prompt: payload.prompt || '',
        });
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
