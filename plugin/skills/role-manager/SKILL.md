---
name: role-manager
description: 管理本机 Harness 中的全部角色，并内置通用角色生成器 v2（4 步访谈、双形态装配、记忆限容与意见本进化规则）。触发场景：查看全部角色、检查角色健康状态、新建角色、改造角色、把 GitHub 仓库封装为轻外壳角色、给角色意见本记反馈。
---

# 角色管理（Role Manager）

通过本机命令 `role-manager` 与左侧栏「角色管理」浮窗，统一查看、编辑、归档与新建 Harness 角色。

## 常用命令

```bash
# 查看当前所有现役角色及健康提醒
role-manager list

# 查看单个角色详情（JSON）
role-manager inspect <角色名>

# 向指定角色的意见本 WISH.md 追加一条反馈（严重错误加 --severe）
role-manager wish <角色名> "反馈内容"

# 查看服务状态 / 打开独立网页端
role-manager status
role-manager open-ui

# 批量补全缺失头像 / 单张重生成（支持附带微调提示词）
role-manager avatar status
role-manager avatar sync
role-manager avatar gen <角色名> [--prompt "去掉眼镜，换短发"] [--force]
```

## 内置角色生成器 v2 核心规范

新建角色时严格遵守以下 4 步：

1. **聊清需求与形态**：确认是「原生自包含角色」还是「外部 GitHub 仓库轻外壳」（轻外壳平铺 4 文件 `identity.md`、`repo-plug.json`、`harness-coupling.md`、`user-profile.md`，不套 `slots/`）。若要拉进飞书群，必须追问：「就算同事一个月都不主动 @ 它，它每天在后台固定替团队解决哪件具体工作？」
2. **挖灵魂、采真实示例、划常量与变量**：收集 2–3 段本人真实写过或改定的示例（比罗列禁用词更有效）；在 `identity.md` 中写清不能自改的常量和攒够反馈后经主人确认才改的变量。
3. **报装配单确认再建文件**：原生默认只建 4 个核心文件（`identity.md`、`SOUL.md`、`user-profile.md`、`version.json`），按需开启同层 `MEMORY.md`（限 15 KB 覆盖更新）、`WISH.md`（意见本）、`slots/` 外挂层、`runtime/`（≤5 KB）、`eval/` 测试包。
4. **登记与空白新窗验货**：建完自动登记到角色总表，并在**没有历史记录的空白新窗口**里用 1 道典型业务题 + 1 道越界题实测通过再收工。
