#!/bin/bash
# 安装 Role Manager（角色管理器）：初始化配置、安装 role-manager 命令、软链 Antigravity 插件。
# 不覆盖已有配置，可重复运行。
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
DATA="$HOME/.role-manager"

command -v python3 >/dev/null || { echo "需要 python3（3.10 以上）"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "python3 版本要 3.10 以上"; exit 1; }

mkdir -p "$DATA" && chmod 700 "$DATA"
python3 "$REPO/core/role_manager.py" init-config

mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/role-manager" <<WRAP
#!/bin/bash
exec python3 "$REPO/core/role_manager.py" "\$@"
WRAP
chmod +x "$HOME/.local/bin/role-manager"

PLUGINS="$HOME/.gemini/config/plugins"
if [ -d "$HOME/.gemini" ]; then
  mkdir -p "$PLUGINS"
  if [ -e "$PLUGINS/role-manager" ] && [ ! -L "$PLUGINS/role-manager" ]; then
    echo "插件目录 $PLUGINS/role-manager 已存在且不是软链，已跳过"
  else
    ln -sfn "$REPO/plugin" "$PLUGINS/role-manager"
    echo "Antigravity 插件已挂到 $PLUGINS/role-manager，重启 Antigravity 后左侧栏出现「角色管理器」"
  fi
fi

echo
echo "安装完成。接下来："
echo "  1. role-manager init-config --agents-dir <你的角色目录> --registry <登记表路径>"
echo "  2. role-manager install-launchd   启动本地后台服务"
echo "  3. role-manager status            查看运行状态"
echo "  4. role-manager open-ui           打开独立网页端"
