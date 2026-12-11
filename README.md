# 角色管理

跑在 Antigravity 左侧栏的本机插件：把工作区里的全部 Agent 角色收进一张面板统一管理，并把「通用角色生成器 v2」完整嵌进浮窗里，随时新建、编辑、记意见和空白新窗验货。

所有配置与角色文件都在本机，零外部依赖，沿用 [任务总管](https://github.com/yiliqi78/daily-session-hub) 与 [Tiny Inbox](https://github.com/TinyNian/tiny-inbox) 同款侧边栏浮窗架构。

---

## 解决什么问题

长期在本地 Harness 里养十几个专家角色，很快会遇到三件麻烦事：

| 常见问题 | 角色管理怎么处理 |
|---|---|
| 角色散落在不同文件夹和软链里，记不清唤醒词和状态 | 统一扫描工作区角色目录、外挂软链与归档目录，一眼看清形态、版本、唤醒词和健康提醒 |
| 记忆文件越写越胖、意见本无人验收、核心文件缺漏 | 自动检查 `MEMORY.md` 15 KB 容量上限、`WISH.md` 待验证条数与必选核心文件是否齐全 |
| 每次新建角色都要手动建目录、翻模板、补登记表 | 内置角色生成器 v2 四步向导，支持原生角色与 GitHub 仓库轻外壳双形态，自动登记并一键开空白新窗验货 |

---

## 核心功能

浮窗分左右两栏，支持拖动、缩放、点外关闭，内置 **素白 / 蓝玻 / 暗夜** 三套外观。

### 1. 统一角色清单与健康体检
- 按 **全部 / 原生 / 软链 / 轻外壳 / 归档** 筛选，支持按角色名、`@@唤醒词` 或职责关键词实时检索。
- 自动展示每个角色挂载的组件（`identity`、`SOUL`、`MEMORY`、`WISH`、`slots/`、`runtime/`、`eval/`、`user-profile`）以及 `MEMORY.md` 15 KB 容量条。

### 2. 在线浏览编辑与意见本
- 右栏直接切换并编辑角色目录内的 Markdown / JSON 文件（`⌘S` 保存，保存 `MEMORY.md` 时自动提示容量是否超限）。
- 支持一键 **新窗唤醒**（直接带着 `@@角色名` 在 Antigravity 新开对话）、**空白窗验货**、行内快捷往 `WISH.md` 记反馈（区分日常观察与严重错误），以及安全移入归档目录。

### 3. 内嵌角色生成器 v2
- **可视化四步向导**：
  1. 选形态（原生自包含角色 / 外部 GitHub 仓库轻外壳）、填角色名、唤醒词、场景与生命周期；
  2. 填核心价值排序、2–3 段真实好例子、固定汇报格式、不能动的常量与可优化的变量；
  3. 确认装配单（原生默认只建 4 个核心文件，按需开启 `MEMORY.md`、`WISH.md`、`slots/*`、`runtime/`、`eval/`；勾选飞书群时强制校验「后台固定解决什么工作」；轻外壳保持 4 文件平铺）；
  4. 一键生成目录与文件、自动补写 `_agent.md` 登记表，并直接点击 **一键开空白新窗验货**（用 1 道典型业务题 + 1 道越界题实测，杜绝同窗历史记忆作弊）。
- **对话式深访入口**：想法还不成型时，点右上角「对话深访」直接新开对话，用大白话聊着把角色定下来。

---

## 快速安装（macOS）

前置条件：已安装 Python 3.10+ 与 Antigravity 桌面端。

```bash
git clone https://github.com/yiliqi78/role-manager.git
cd role-manager
./install.sh
role-manager init-config \
  --agents-dir "/path/to/your/06_Agents" \
  --registry "/path/to/your/06_Agents/_机制/_agent.md" \
  --archive-dir "/path/to/your/archive"
role-manager install-launchd
```

装完后重启一次 Antigravity，左侧导航栏会出现 **「角色管理」** 入口（紧跟在 agy 仪表盘下方）。也可以直接体验沙盒，不碰本机真实数据：

```bash
python3 tools/sandbox.py
```

常用命令：

```bash
role-manager list       # 列出全部现役角色与健康提醒
role-manager status     # 查看本地后台与角色概览
role-manager open-ui    # 在浏览器打开独立网页端
```

---

## 目录结构

```text
role-manager/
├── core/               # 纯 Python stdlib 后端（扫描、编辑、生成、HTTP/SSE、CLI）
├── templates/          # 通用角色生成器 v2 的 12 套公共配件模板
├── plugin/             # Antigravity 插件包（Sidecar + CDP 注入 + Shadow DOM UI + Skill）
├── tools/sandbox.py    # 虚构角色体验沙盒
├── docs/               # 架构说明
└── install.sh          # 一键安装脚本
```

详细架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。
