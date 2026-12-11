#!/usr/bin/env python3
"""Team role sharing & collaboration engine for Role Manager.

Supports:
1. Publishing any role / expert / project manager to a shared Nutstore team pool
   with automatic privacy stripping (excludes user-profile.md, session registries,
   symlinks, git/cache dirs) and secret-pattern scanning.
2. Sending automated bot announcements to a team chat via local Lark CLI (`--as bot`)
   or a generic webhook URL.
3. Creating a co-creation / iteration GitHub Issue in the configured team repository
   via `gh issue create`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

import role_store

EXCLUDED_FILES = {
    "user-profile.md",
    "session-registry.json",
    ".ds_store",
    "thumbs.db",
    "team-meta.json",
}

EXCLUDED_DIRS = {
    ".git",
    ".obsidian",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
}

ALLOWED_COPY_EXTS = {
    ".md",
    ".json",
    ".txt",
    ".yaml",
    ".yml",
    ".py",
    ".sh",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".svg",
}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GitHub Token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("OpenAI / API Key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("Private Key Block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Hardcoded App Secret", re.compile(r"(?:app_secret|api_secret|client_secret)\s*[:=]\s*[\"'][A-Za-z0-9_-]{12,}[\"']", re.IGNORECASE)),
]

TEXT_EXTS = {".md", ".json", ".txt", ".yaml", ".yml", ".py", ".sh"}

SANITIZE_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "iCloud 个人工作间路径",
        re.compile(r"/Users/[^/\s\"'`<>|]+/Library/Mobile Documents/com~apple~CloudDocs/2026工作间"),
        "<WORKSPACE_ROOT>",
    ),
    (
        "iCloud 个人外挂库路径",
        re.compile(r"/Users/[^/\s\"'`<>|]+/Library/Mobile Documents/com~apple~CloudDocs/2026外挂库"),
        "<ARCHIVE_ROOT>",
    ),
    (
        "坚果云个人账号路径",
        re.compile(r"/Users/[^/\s\"'`<>|]+/Library/CloudStorage/坚果云-[^/\s\"'`<>|]+/tokenic"),
        "<TEAM_NUTSTORE_ROOT>",
    ),
    (
        "macOS 本机绝对主目录",
        re.compile(r"/Users/[^/\s\"'`<>|]+/"),
        "~/",
    ),
    (
        "Windows 本机绝对主目录",
        re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"'`<>|]+\\"),
        "~/",
    ),
    (
        "飞书群 ID",
        re.compile(r"\boc_[0-9a-f]{16,}\b"),
        "<FEISHU_CHAT_ID>",
    ),
    (
        "飞书个人 Open ID",
        re.compile(r"\bou_[0-9a-f]{16,}\b"),
        "<FEISHU_USER_ID>",
    ),
]


def _sanitize_text_for_team(text: str) -> tuple[str, int, list[str]]:
    """Replace personal paths and private chat IDs with portable placeholders on team copies."""
    out = text
    total = 0
    hits: list[str] = []
    for label, rx, repl in SANITIZE_RULES:
        out, n = rx.subn(repl, out)
        if n > 0:
            total += n
            hits.append(f"{label}（{n} 处）")
    return out, total, hits


def _build_team_readme(
    role: dict[str, Any],
    version: str,
    summary: str,
    author: str,
    files: list[str],
    github_repo: str = "",
) -> str:
    trigs = " / ".join(role.get("triggers") or [f"@@{role['name']}"])
    role_desc = str(role.get("summary") or summary or "").strip()
    is_shell = role.get("kind") == "shell"
    is_project = role.get("kind") == "project"

    if is_shell:
        read_order = "1. `identity.md` → `repo-plug.json` → `harness-coupling.md` → 本机 `user-profile.md`"
    elif is_project:
        read_order = "1. `identity.md` → `SOUL.md` → `MILESTONES.md` / `TIMELINE.md` → `MEMORY.md` → 本机 `user-profile.md`"
    else:
        read_order = "1. `identity.md` → `SOUL.md` → `MEMORY.md`（如有）→ `slots/_清单.md`（如有）→ 本机 `user-profile.md`"

    file_rows = "\n".join(f"- `{f}`" for f in sorted(files)[:30])
    if len(files) > 30:
        file_rows += f"\n- …（共 {len(files)} 个文件）"

    repo_line = (
        f"遇到问题、想补充好例子或调整协作边界，请到 [`{github_repo}`](https://github.com/{github_repo}/issues) 提 Issue，或在本地迭代后通过「角色管理」重新提交更新。"
        if github_repo
        else "遇到问题或有优化建议，欢迎在团队群反馈，或在本地完善后重新提交到团队专家库。"
    )

    return f"""# {role['name']}（团队共享版 · v{version}）

> 类型：{role.get('kind_label') or '角色'} | 唤醒词：`{trigs}` | 提交人：{author} | 更新时间：{datetime.now().strftime('%Y-%m-%d')}

## 一、角色定位

{role_desc or '（请在 identity.md 中补充角色职责说明）'}

- **最近一次提交说明**：{summary}

## 二、快速接入（多端兼容）

本角色包已做跨端兼容与个人路径脱敏处理（所有个人目录、飞书群 ID 已替换为占位符），支持在 **Antigravity / Claude Code / Codex / Her 桌面端** 中直接使用：

1. 将本文件夹复制到你本地的角色目录（例如 `<你的工作区>/06_Agents/{role['name']}/`），或直接从坚果云共享盘读取。
2. 复制同目录下的 `user-profile.example.md` 为 `user-profile.md`，填入你自己的本地目录、常用输出路径或群绑定信息（`user-profile.md` 仅留本机，提交回团队时会自动剔除）。
3. 在对话中输入唤醒词 `{trigs}`，或让你的 AI 按以下顺序加载开工：
   {read_order}

## 三、兼容与脱敏说明

- 本包中出现的 `<WORKSPACE_ROOT>`、`<ARCHIVE_ROOT>`、`<TEAM_NUTSTORE_ROOT>`、`<FEISHU_CHAT_ID>` 为团队通用占位符，使用时按你本机的实际目录或群 ID 对应即可。
- 个人偏好、账号与密钥一律放在本机 `user-profile.md` 或环境变量中，切勿写回共享文档。

## 四、目录文件清单

{file_rows}

## 五、团队共创与反馈

{repo_line}
"""


def _build_user_profile_example(role_name: str) -> str:
    return f"""# 个人配置示例（{role_name}）

> 请将本文件复制为同目录下的 `user-profile.md` 后填写。`user-profile.md` 仅在本机生效，再次提交到团队专家库时会自动剔除。

- 我的工作区目录：`<WORKSPACE_ROOT>`
- 默认产出目录：
- 关联飞书/微信群（如有）：`<FEISHU_CHAT_ID>`
- 个人补充偏好：
"""


def _build_adapt_prompt(role: dict[str, Any], tcfg: dict[str, Any], sanitize_hits: list[str]) -> str:
    hits_text = "、".join(sanitize_hits) if sanitize_hits else "未检出明显路径硬编码，但仍需语义级核查"
    return (
        f"请帮我为角色「{role['name']}」（路径：`{role['real_path']}`）做提交到团队专家库前的**兼容性适配、深度脱敏与 README 编写**。\n\n"
        f"## 目标协作环境\n"
        f"- 坚果云团队专家库：`{tcfg['pool_dir'] or '05_团队专家库'}/{role['name']}/`\n"
        f"- GitHub 共创仓库：`{tcfg['github_repo'] or 'her-os/her-team-harness'}`\n"
        f"- 自动预检提示：{hits_text}\n\n"
        f"## 请按以下 4 步推进（先出改动清单给我确认，再动文件）\n"
        f"1. **跨端兼容性适配**：检查目录内全部文档和脚本，消除 macOS 专属路径、个人工作间目录硬编码、特定客户端私有命令，确保同事在 Antigravity / Claude Code / Codex / macOS / Windows 下都能顺利启用。\n"
        f"2. **语义级深度脱敏**：除路径和密钥外，排查并剥离或替换个人私密称呼、未脱敏甲方/客户名称、公司财务与经营数字、私有群 ID 及个人工作习惯；个人差异统一抽到 `user-profile.example.md` 占位模板。\n"
        f"3. **编写团队版 `README.md`**：用直白清晰的中文写一份面向同事的使用说明，包含角色能解决什么问题、多端接入步骤、需要自填的配置项、文件清单与在 `{tcfg['github_repo'] or '团队仓库'}` 提 Issue 共创的方式。\n"
        f"4. **验收收口**：改完后告诉我哪些已清理、还有哪些边界需要人工确认，确认无误后我就回到角色管理面板点「确认提交到团队」。"
    )


def _get_team_cfg() -> dict[str, Any]:
    cfg = role_store.load_config()
    raw = cfg.get("team_sync") if isinstance(cfg.get("team_sync"), dict) else {}
    return {
        "pool_dir": str(raw.get("pool_dir") or "").strip(),
        "github_repo": str(raw.get("github_repo") or "").strip(),
        "notify_mode": str(raw.get("notify_mode") or "lark_bot").strip(),
        "notify_target": str(raw.get("notify_target") or "").strip(),
        "webhook_url": str(raw.get("webhook_url") or "").strip(),
        "lark_script": str(raw.get("lark_script") or "~/.lark-cli/fast-send/lark_fast_send.py").strip(),
        "author": str(raw.get("author") or "").strip() or "Owner",
    }


def _collect_shareable_files(real_dir: Path) -> tuple[list[tuple[Path, str]], list[str], list[str]]:
    """Return (shareable [(src_path, rel_str)], excluded_notes, secret_warnings)."""
    shareable: list[tuple[Path, str]] = []
    excluded: list[str] = []
    secret_warnings: list[str] = []

    def walk(cur: Path, depth: int) -> None:
        if depth > 4:
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda x: x.name)
        except OSError:
            return
        for p in entries:
            rel = str(p.relative_to(real_dir)).replace("\\", "/")
            if p.is_symlink():
                excluded.append(f"{rel}（软链接不同步至共享盘）")
                continue
            low_name = p.name.lower()
            if p.name.startswith("."):
                continue
            if p.is_dir():
                if low_name in EXCLUDED_DIRS or p.name.startswith("_backup"):
                    excluded.append(f"{rel}/（忽略目录）")
                    continue
                walk(p, depth + 1)
                continue
            if low_name in EXCLUDED_FILES:
                excluded.append(f"{rel}（隐私/本机配置已自动剔除）")
                continue
            if p.suffix.lower() not in ALLOWED_COPY_EXTS:
                excluded.append(f"{rel}（非文本或模板附件）")
                continue
            try:
                if p.stat().st_size > 2 * 1024 * 1024:
                    excluded.append(f"{rel}（超过 2 MB 已跳过）")
                    continue
            except OSError:
                continue

            # Scan text files for accidental secret leakage
            if p.suffix.lower() in {".md", ".json", ".txt", ".yaml", ".yml", ".py", ".sh"}:
                try:
                    txt = p.read_text(encoding="utf-8", errors="replace")
                    for label, rx in SECRET_PATTERNS:
                        if rx.search(txt):
                            secret_warnings.append(f"{rel} 疑似包含 {label}")
                except OSError:
                    pass
            shareable.append((p, rel))

    walk(real_dir, 0)
    return shareable, excluded, secret_warnings


def _find_avatar_file(role_name: str, real_dir: Path) -> Path | None:
    for ext in (".png", ".webp", ".jpg", ".jpeg"):
        p1 = real_dir / f"avatar{ext}"
        if p1.is_file() and not p1.is_symlink():
            return p1
        p2 = role_store.data_dir() / "avatars" / f"{role_name}{ext}"
        if p2.is_file():
            return p2
    return None


def _build_announcement(
    role: dict[str, Any],
    action: str,
    version: str,
    summary: str,
    author: str,
    pool_rel_label: str,
    github_repo: str = "",
    issue_url: str = "",
) -> str:
    verb = "迭代更新了" if action == "update" else "新增了"
    ver_tag = f"（v{version}）" if version else ""
    trigs = " / ".join((role.get("triggers") or [])[:2])
    lines = [
        f"【团队专家库同步】{author}{verb}角色「{role['name']}」{ver_tag}",
        f"类型：{role.get('kind_label') or '角色'}" + (f" · 唤醒词：{trigs}" if trigs else ""),
        f"本次说明：{summary}",
        f"坚果云路径：{pool_rel_label}/{role['name']}/",
    ]
    if issue_url:
        lines.append(f"GitHub 共创与讨论：{issue_url}")
    elif github_repo:
        lines.append(f"GitHub 共创仓库：https://github.com/{github_repo}/issues")
    lines.append("欢迎大家拉取试用，有优化建议直接在仓库提 Issue 或改完重新提交到团队。")
    return "\n".join(lines)


def _refresh_pool_index(pool_dir: Path, github_repo: str) -> None:
    rows: list[tuple[str, str, str, str, str, str]] = []
    for child in sorted(pool_dir.iterdir(), key=lambda x: x.name):
        if not child.is_dir() or child.name.startswith(".") or child.name.startswith("_"):
            continue
        meta_path = child / "team-meta.json"
        if meta_path.is_file():
            try:
                m = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                m = {}
        else:
            m = {}
        name = str(m.get("name") or child.name)
        kind_label = str(m.get("kind_label") or "角色")
        ver = str(m.get("version") or "1.0.0")
        author = str(m.get("author") or "—")
        updated = str(m.get("updated_at") or "")
        note = str(m.get("summary") or "").replace("\n", " ").replace("|", "｜")
        rows.append((name, kind_label, f"v{ver}", author, updated, note))

    repo_hint = f"共创与提单仓库：`{github_repo}`。" if github_repo else ""
    lines = [
        "# 团队专家库清单",
        "",
        f"> 由「角色管理」自动维护；每次提交新增或迭代角色时自动刷新本清单。{repo_hint}",
        "",
        "| 角色名称 | 类型 | 版本 | 提交人 | 更新时间 | 最近一次说明 |",
        "|---|---|---|---|---|---|",
    ]
    if rows:
        for r in rows:
            lines.append(f"| [{r[0]}]({r[0]}/identity.md) | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} |")
    else:
        lines.append("| （暂无已提交角色） | — | — | — | — | — |")

    (pool_dir / "_索引.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def list_team_pool() -> dict[str, Any]:
    tcfg = _get_team_cfg()
    pool_dir = Path(tcfg["pool_dir"]).expanduser() if tcfg["pool_dir"] else None
    if not pool_dir or not pool_dir.is_dir():
        return {"ok": True, "configured": False, "pool_dir": tcfg["pool_dir"], "items": []}
    items: list[dict[str, Any]] = []
    for child in sorted(pool_dir.iterdir(), key=lambda x: x.name):
        if not child.is_dir() or child.name.startswith(".") or child.name.startswith("_"):
            continue
        meta_path = child / "team-meta.json"
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        items.append(
            {
                "name": str(meta.get("name") or child.name),
                "kind_label": str(meta.get("kind_label") or "角色"),
                "version": str(meta.get("version") or ""),
                "author": str(meta.get("author") or ""),
                "updated_at": str(meta.get("updated_at") or ""),
                "summary": str(meta.get("summary") or ""),
                "issue_url": str(meta.get("issue_url") or ""),
                "path": str(child),
            }
        )
    return {"ok": True, "configured": True, "pool_dir": str(pool_dir), "items": items}


def preview_team_publish(role_id: str) -> dict[str, Any]:
    role, real_dir = role_store._find_role_entry(role_id)
    if not role or not real_dir:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    tcfg = _get_team_cfg()
    pool_dir = Path(tcfg["pool_dir"]).expanduser() if tcfg["pool_dir"] else None
    pool_exists = bool(pool_dir and pool_dir.is_dir())

    shareable, excluded, secret_warnings = _collect_shareable_files(real_dir)
    avatar_fp = _find_avatar_file(role["name"], real_dir)
    has_ext_avatar = bool(avatar_fp and avatar_fp.parent != real_dir)

    # Preview how many personal paths / private IDs will be auto-sanitized on team copy
    sanitize_count = 0
    sanitize_hits_set: list[str] = []
    for src_fp, _rel in shareable:
        if src_fp.suffix.lower() in TEXT_EXTS:
            try:
                txt = src_fp.read_text(encoding="utf-8", errors="replace")
                _, n, hits = _sanitize_text_for_team(txt)
                sanitize_count += n
                for h in hits:
                    label = h.split("（")[0]
                    if label not in sanitize_hits_set:
                        sanitize_hits_set.append(label)
            except OSError:
                pass
    has_readme = any(rel.lower() == "readme.md" for _, rel in shareable)

    target_dir = (pool_dir / role["name"]) if pool_dir else None
    existing_meta: dict[str, Any] = {}
    action = "create"
    if target_dir and target_dir.is_dir():
        action = "update"
        mp = target_dir / "team-meta.json"
        if mp.is_file():
            try:
                existing_meta = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                existing_meta = {}

    suggested_ver = str(role.get("version") or existing_meta.get("version") or "1.0.0")
    pool_label = pool_dir.name if pool_dir else "团队专家库"
    sample_summary = f"首次提交「{role['name']}」至团队专家库" if action == "create" else f"同步「{role['name']}」最新迭代内容"
    preview_msg = _build_announcement(
        role=role,
        action=action,
        version=suggested_ver,
        summary=sample_summary,
        author=tcfg["author"],
        pool_rel_label=pool_label,
        github_repo=tcfg["github_repo"],
    )

    return {
        "ok": True,
        "role_id": role["id"],
        "role_name": role["name"],
        "kind_label": role.get("kind_label", ""),
        "action": action,
        "action_label": "迭代更新" if action == "update" else "首次提交",
        "pool_configured": pool_exists,
        "pool_dir": str(pool_dir) if pool_dir else "",
        "target_dir": str(target_dir) if target_dir else "",
        "github_repo": tcfg["github_repo"],
        "notify_mode": tcfg["notify_mode"],
        "notify_target": tcfg["notify_target"],
        "author": tcfg["author"],
        "suggested_version": suggested_ver,
        "suggested_summary": sample_summary,
        "file_count": len(shareable) + (1 if has_ext_avatar else 0),
        "files": [rel for _, rel in shareable] + (["avatar.png"] if has_ext_avatar else []),
        "excluded": excluded,
        "secret_warnings": secret_warnings,
        "sanitize_count": sanitize_count,
        "sanitize_hits": sanitize_hits_set,
        "has_readme": has_readme,
        "adapt_prompt": _build_adapt_prompt(role, tcfg, sanitize_hits_set),
        "existing_meta": existing_meta,
        "preview_message": preview_msg,
    }


def _create_github_issue(
    github_repo: str,
    role: dict[str, Any],
    action: str,
    version: str,
    summary: str,
    author: str,
    pool_rel_label: str,
    files: list[str],
) -> dict[str, Any]:
    gh = shutil.which("gh")
    if not gh:
        return {"ok": False, "error": "本机未安装 gh CLI，无法自动创建 GitHub Issue"}
    tag = "角色迭代" if action == "update" else "新增角色"
    title = f"[{tag}] {role['name']} (v{version})"
    trigs = "、".join(role.get("triggers") or [f"@@{role['name']}"])
    file_bullets = "\n".join(f"- `{f}`" for f in files[:25])
    if len(files) > 25:
        file_bullets += f"\n- …（共 {len(files)} 个文件）"
    body = (
        f"## 角色基本信息\n\n"
        f"- **角色名称**：{role['name']}\n"
        f"- **分类**：{role.get('kind_label') or '角色'}\n"
        f"- **版本**：v{version}\n"
        f"- **唤醒词**：`{trigs}`\n"
        f"- **提交人**：{author}\n"
        f"- **坚果云团队专家库路径**：`{pool_rel_label}/{role['name']}/`\n\n"
        f"## 本次{tag}说明\n\n"
        f"{summary}\n\n"
        f"## 本次同步文件清单（已自动剥离个人隐私配置）\n\n"
        f"{file_bullets}\n\n"
        f"## 共创与反馈\n\n"
        f"欢迎团队成员拉取试用，直接在下方评论提出优化建议、补充真实好例子或指出越界问题。\n"
    )
    try:
        proc = subprocess.run(
            [gh, "issue", "create", "--repo", github_repo, "--title", title, "--body", body],
            capture_output=True,
            text=True,
            timeout=25,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            return {"ok": False, "error": f"创建 Issue 失败：{err[:220]}"}
        url = proc.stdout.strip().splitlines()[-1].strip() if proc.stdout.strip() else ""
        return {"ok": True, "url": url}
    except Exception as exc:
        return {"ok": False, "error": f"调用 gh 失败：{exc}"}


def _send_team_notification(tcfg: dict[str, Any], message: str, override_target: str = "") -> dict[str, Any]:
    mode = tcfg["notify_mode"]
    target = (override_target or tcfg["notify_target"]).strip()

    if mode == "none":
        return {"ok": True, "skipped": True, "note": "已关闭机器人通知"}

    if mode == "webhook":
        url = tcfg["webhook_url"]
        if not url:
            return {"ok": False, "error": "未配置 Webhook URL"}
        payload = json.dumps({"msg_type": "text", "content": {"text": message}}, ensure_ascii=False).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=12) as resp:
                resp.read()
            return {"ok": True, "mode": "webhook", "target": "Webhook"}
        except Exception as exc:
            return {"ok": False, "error": f"Webhook 发送失败：{exc}"}

    # Default: lark_bot via local lark_fast_send.py --as bot (铁梅机器人主体)
    script_path = Path(tcfg["lark_script"]).expanduser()
    if not script_path.is_file():
        return {"ok": False, "error": f"未找到飞书发信脚本：{script_path}"}
    if not target:
        return {"ok": False, "error": "请先填写目标团队群名称或 chat_id"}

    cmd = [sys.executable, str(script_path), "--as", "bot", "--to", target, "--text", message, "--raw"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            return {"ok": False, "error": f"飞书机器人发送失败：{(err or out)[:240]}"}
        return {"ok": True, "mode": "lark_bot", "target": target, "raw": out[:200]}
    except Exception as exc:
        return {"ok": False, "error": f"调用飞书机器人失败：{exc}"}


def publish_to_team(
    role_id: str,
    summary: str,
    version: str = "",
    notify: bool = True,
    create_issue: bool = False,
    notify_target: str = "",
    sanitize_compat: bool = True,
    generate_readme: bool = True,
    allow_secret_override: bool = False,
) -> dict[str, Any]:
    role, real_dir = role_store._find_role_entry(role_id)
    if not role or not real_dir:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    clean_summary = str(summary or "").strip()
    if not clean_summary:
        return {"ok": False, "error": "请填写本次提交或迭代说明"}

    tcfg = _get_team_cfg()
    if not tcfg["pool_dir"]:
        return {"ok": False, "error": "请先在「设置与外观」中配置坚果云团队专家库目录（pool_dir）"}
    pool_dir = Path(tcfg["pool_dir"]).expanduser()
    if not pool_dir.exists():
        try:
            pool_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {"ok": False, "error": f"无法创建团队专家库目录：{exc}"}

    shareable, excluded, secret_warnings = _collect_shareable_files(real_dir)
    if secret_warnings and not allow_secret_override:
        return {
            "ok": False,
            "error": "检测到疑似密钥或敏感凭证，已拦截提交：" + "；".join(secret_warnings),
            "secret_warnings": secret_warnings,
        }

    target_dir = pool_dir / role["name"]
    existing_meta: dict[str, Any] = {}
    action = "create"
    if target_dir.is_dir():
        action = "update"
        mp = target_dir / "team-meta.json"
        if mp.is_file():
            try:
                existing_meta = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                existing_meta = {}
    target_dir.mkdir(parents=True, exist_ok=True)

    # Mirror shareable files cleanly (applying portable path/ID sanitization on team copy only)
    copied_rels: set[str] = set()
    sanitized_total = 0
    sanitized_files: list[str] = []
    for src_fp, rel in shareable:
        dst_fp = target_dir / rel
        dst_fp.parent.mkdir(parents=True, exist_ok=True)
        if sanitize_compat and src_fp.suffix.lower() in TEXT_EXTS:
            raw_txt = src_fp.read_text(encoding="utf-8", errors="replace")
            clean_txt, n_rep, _ = _sanitize_text_for_team(raw_txt)
            if n_rep > 0:
                sanitized_total += n_rep
                sanitized_files.append(rel)
            dst_fp.write_text(clean_txt, encoding="utf-8")
        else:
            shutil.copy2(src_fp, dst_fp)
        copied_rels.add(rel)

    # Also copy avatar if stored in ~/.role-manager/avatars/
    avatar_fp = _find_avatar_file(role["name"], real_dir)
    if avatar_fp and avatar_fp.parent != real_dir:
        av_dst = target_dir / f"avatar{avatar_fp.suffix.lower()}"
        shutil.copy2(avatar_fp, av_dst)
        copied_rels.add(av_dst.name)

    # Always provide portable user-profile.example.md if sanitize_compat is enabled
    if sanitize_compat and "user-profile.example.md" not in copied_rels:
        (target_dir / "user-profile.example.md").write_text(
            _build_user_profile_example(role["name"]),
            encoding="utf-8",
        )
        copied_rels.add("user-profile.example.md")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    final_ver = str(version or role.get("version") or existing_meta.get("version") or "1.0.0").strip()
    author = tcfg["author"]
    pool_label = pool_dir.name

    # Generate or refresh team-facing README.md on the shared copy
    readme_generated = False
    if generate_readme:
        readme_txt = _build_team_readme(
            role=role,
            version=final_ver,
            summary=clean_summary,
            author=author,
            files=sorted(copied_rels | {"README.md"}),
            github_repo=tcfg["github_repo"],
        )
        (target_dir / "README.md").write_text(readme_txt, encoding="utf-8")
        copied_rels.add("README.md")
        readme_generated = True

    # Remove stale files in target_dir that no longer exist in shareable set (preserve team-meta.json)
    for existing_fp in list(target_dir.rglob("*")):
        if not existing_fp.is_file():
            continue
        rel = str(existing_fp.relative_to(target_dir)).replace("\\", "/")
        if rel == "team-meta.json" or existing_fp.name.startswith("."):
            continue
        if rel not in copied_rels:
            try:
                existing_fp.unlink()
            except OSError:
                pass

    issue_res: dict[str, Any] = {"ok": True, "skipped": True}
    issue_url = ""
    if create_issue:
        if not tcfg["github_repo"]:
            issue_res = {"ok": False, "error": "尚未配置团队协作 GitHub 仓库（github_repo）"}
        else:
            issue_res = _create_github_issue(
                github_repo=tcfg["github_repo"],
                role=role,
                action=action,
                version=final_ver,
                summary=clean_summary,
                author=author,
                pool_rel_label=pool_label,
                files=sorted(copied_rels),
            )
            if issue_res.get("ok"):
                issue_url = str(issue_res.get("url") or "")

    history = list(existing_meta.get("history") or []) if isinstance(existing_meta.get("history"), list) else []
    history.insert(
        0,
        {
            "version": final_ver,
            "action": action,
            "author": author,
            "time": now_str,
            "summary": clean_summary,
            "issue_url": issue_url,
        },
    )
    meta_data = {
        "name": role["name"],
        "kind": role.get("kind", "native"),
        "kind_label": role.get("kind_label", "角色"),
        "triggers": role.get("triggers") or [],
        "version": final_ver,
        "author": author,
        "action": action,
        "summary": clean_summary,
        "updated_at": now_str,
        "github_repo": tcfg["github_repo"],
        "issue_url": issue_url or existing_meta.get("issue_url", ""),
        "files_count": len(copied_rels),
        "history": history[:30],
    }
    (target_dir / "team-meta.json").write_text(json.dumps(meta_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _refresh_pool_index(pool_dir, tcfg["github_repo"])

    announcement = _build_announcement(
        role=role,
        action=action,
        version=final_ver,
        summary=clean_summary,
        author=author,
        pool_rel_label=pool_label,
        github_repo=tcfg["github_repo"],
        issue_url=issue_url,
    )

    notify_res: dict[str, Any] = {"ok": True, "skipped": True}
    if notify:
        notify_res = _send_team_notification(tcfg, announcement, override_target=notify_target)

    role_store.record_event(
        role["id"],
        "team_publish",
        {
            "action": action,
            "version": final_ver,
            "notified": bool(notify and notify_res.get("ok") and not notify_res.get("skipped")),
            "issue_url": issue_url,
        },
    )

    return {
        "ok": True,
        "role_id": role["id"],
        "role_name": role["name"],
        "action": action,
        "action_label": "迭代更新" if action == "update" else "首次提交",
        "version": final_ver,
        "target_dir": str(target_dir),
        "files_count": len(copied_rels),
        "excluded_count": len(excluded),
        "sanitized_total": sanitized_total,
        "sanitized_files": sanitized_files,
        "readme_generated": readme_generated,
        "announcement": announcement,
        "notify": notify_res,
        "issue": issue_res,
        "issue_url": issue_url,
    }
