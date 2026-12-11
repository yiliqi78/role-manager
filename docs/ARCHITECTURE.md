# 角色管理器架构说明

## 运行链路

```text
Antigravity 左侧栏（Shadow DOM 浮窗）
  │  CDP Runtime.addBinding (__roleManagerRpc)
  ▼
plugin/sidecars/daemon/main.mjs
  ├── HTTP + SSE ──▶ core/role_api.py (127.0.0.1:18767, LaunchAgent)
  │                     └── core/role_store.py（扫描、读写、15KB 体检、v2 角色生成）
  │                           └── templates/（12 套通用配件模板）
  └── Connect RPC ──▶ Antigravity ConversationService（一键新窗唤醒 / 空白新窗验货 / 对话深访）
```

## 隐私与开源边界

- 本仓库不包含任何个人工作区路径、私有角色内容或账号信息。
- 所有用户路径（`agents_dir`、`registry_file`、`archive_dir`）均存放在 `~/.role-manager/config.json`，本地 API 口令存放在 `~/.role-manager/api.json`（权限 `0600`）。

## 端口与并发约定

- 默认本地端口为 `18767`（避开 Tiny Inbox 的 `18765` 与任务总管的 `18766`）。
- Sidecar 每 2.5 秒校验前端文件 `codeHash`，修改 `plugin/ui/` 或 `plugin/src/client.js` 后自动热重载到 Antigravity 窗口。
- 修改 `core/*.py` 后运行 `launchctl kickstart -k gui/$(id -u)/com.rolemanager.daemon` 重启后台服务。
