#!/usr/bin/env python3
"""Read-only GitHub repository analyzer & Role Shell generator for Role Manager.

Pure Python stdlib. Prefers `gh api` (supports private repos & higher rate limits),
falls back to public GitHub REST API without cloning the repo during analysis.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

import role_store

DEFAULT_CLONE_ROOT = "~/tools"


def parse_github_url(raw: str) -> tuple[str, str, str] | None:
    """Parse GitHub URL or owner/repo shorthand -> (owner, repo, branch_hint)."""
    s = str(raw or "").strip()
    if not s:
        return None
    s = re.sub(r"\.git$", "", s)
    # https://github.com/owner/repo(/tree/branch)?
    m = re.match(
        r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:/tree/([^/?#]+))?",
        s,
    )
    if m:
        return m.group(1), m.group(2), m.group(3) or ""
    # git@github.com:owner/repo
    m = re.match(r"^git@github\.com:([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", s)
    if m:
        return m.group(1), m.group(2), ""
    # owner/repo
    m = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", s)
    if m:
        return m.group(1), m.group(2), ""
    return None


def _gh_api_json(endpoint: str) -> Any | None:
    gh = shutil.which("gh")
    if not gh:
        return None
    try:
        proc = subprocess.run(
            [gh, "api", endpoint],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    except Exception:
        pass
    return None


def _http_api_json(endpoint: str) -> Any | None:
    url = f"https://api.github.com/{endpoint.lstrip('/')}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "role-manager-analyzer/0.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def _github_get(endpoint: str) -> Any | None:
    res = _gh_api_json(endpoint)
    if res is not None:
        return res
    return _http_api_json(endpoint)


def _fetch_file_text(owner: str, repo: str, path: str, ref: str = "", limit: int = 8000) -> str:
    qs = f"?ref={ref}" if ref else ""
    data = _github_get(f"repos/{owner}/{repo}/contents/{path}{qs}")
    if not isinstance(data, dict):
        return ""
    if data.get("encoding") == "base64" and data.get("content"):
        try:
            raw = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
            return raw[:limit]
        except Exception:
            return ""
    return ""


def _parse_skill_frontmatter(md_text: str, rel_path: str) -> dict[str, str]:
    name = ""
    desc = ""
    m = re.match(r"^---\s*\n(.*?)\n---", md_text, flags=re.S)
    if m:
        fm = m.group(1)
        nm = re.search(r"^name:\s*(.+)$", fm, flags=re.M)
        dm = re.search(r"^description:\s*(.+)$", fm, flags=re.M)
        if nm:
            name = nm.group(1).strip().strip("'\"")
        if dm:
            desc = dm.group(1).strip().strip("'\"")
    if not name:
        parent = Path(rel_path).parent.name
        name = parent if parent and parent != "." else Path(rel_path).stem
    if not desc:
        for line in md_text.splitlines():
            s = line.strip()
            if s and not s.startswith("#") and not s.startswith("---") and not s.startswith(">"):
                desc = s[:120]
                break
    return {"path": rel_path, "name": name, "description": desc[:160]}


def _detect_local_deps(tree_paths: list[str], readme: str) -> list[dict[str, Any]]:
    candidates: list[tuple[str, str]] = []
    lower_paths = {p.lower() for p in tree_paths}
    lower_readme = readme.lower()

    if any(p.endswith(".py") or p in ("pyproject.toml", "requirements.txt") for p in lower_paths) or "python3" in lower_readme:
        candidates.append(("python3", "Python 3 运行环境"))
    if "package.json" in lower_paths or "npm install" in lower_readme or "pnpm " in lower_readme:
        candidates.append(("node", "Node.js 运行环境"))
    if "ffmpeg" in lower_readme:
        candidates.append(("ffmpeg", "FFmpeg 音视频处理"))
    if "uv " in lower_readme or "uvx " in lower_readme:
        candidates.append(("uv", "uv Python 包管理器"))
    if "cargo.toml" in lower_paths:
        candidates.append(("cargo", "Rust / Cargo 工具链"))
    if "git " in lower_readme or True:
        candidates.append(("git", "Git 版本控制"))

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for cmd, label in candidates:
        if cmd in seen:
            continue
        seen.add(cmd)
        out.append({"cmd": cmd, "label": label, "installed": bool(shutil.which(cmd))})
    return out


def _detect_env_vars(env_example: str, readme: str) -> list[str]:
    found: list[str] = []
    for src in (env_example, readme):
        for m in re.findall(r"\b([A-Z][A-Z0-9_]{2,}_(?:KEY|TOKEN|SECRET|URL|HOST|PORT|DIR|PATH|ID|API))\b", src):
            if m not in found:
                found.append(m)
    return found[:12]


def _scan_workspace_context() -> dict[str, Any]:
    """Read current Harness active roles & workspace AGENTS.md summary for dynamic coupling."""
    roles_data = role_store.list_roles()
    active_roles = roles_data.get("roles") or []
    existing_peers: list[dict[str, str]] = []
    for r in active_roles:
        existing_peers.append(
            {
                "name": str(r.get("name") or ""),
                "trigger": str((r.get("triggers") or [f"@@{r.get('name')}"])[0]),
                "summary": str(r.get("summary") or "")[:80],
            }
        )

    agents_dir_str = roles_data.get("agents_dir") or ""
    ws_root = Path(agents_dir_str).parent if agents_dir_str else None
    has_agents_md = bool(ws_root and (ws_root / "AGENTS.md").exists())
    has_in_progress = bool(ws_root and (ws_root / "01_进行中").is_dir())
    has_focus = bool(ws_root and (ws_root / "00_专注区").is_dir())
    return {
        "workspace_root": str(ws_root) if ws_root else "",
        "has_agents_md": has_agents_md,
        "has_in_progress": has_in_progress,
        "has_focus": has_focus,
        "peers": existing_peers,
    }


def analyze_repo(repo_url: str) -> dict[str, Any]:
    """Read-only analysis of a GitHub repository -> structured Role Shell proposal."""
    parsed = parse_github_url(repo_url)
    if not parsed:
        return {"ok": False, "error": "请填写有效的 GitHub 仓库地址（如 https://github.com/owner/repo 或 owner/repo）"}
    owner, repo, branch_hint = parsed

    meta = _github_get(f"repos/{owner}/{repo}")
    if not isinstance(meta, dict) or meta.get("message") == "Not Found":
        return {"ok": False, "error": f"无法读取仓库 {owner}/{repo}，请确认地址正确或本机 gh 已登录"}

    default_branch = branch_hint or str(meta.get("default_branch") or "main")
    description = str(meta.get("description") or "").strip()
    html_url = str(meta.get("html_url") or f"https://github.com/{owner}/{repo}")
    topics = list(meta.get("topics") or [])
    license_name = str((meta.get("license") or {}).get("spdx_id") or "")

    # Latest commit SHA
    commit_sha = ""
    commit_data = _github_get(f"repos/{owner}/{repo}/commits/{default_branch}")
    if isinstance(commit_data, dict):
        commit_sha = str(commit_data.get("sha") or "")[:7]

    # Latest release tag
    version_tag = ""
    rel_data = _github_get(f"repos/{owner}/{repo}/releases/latest")
    if isinstance(rel_data, dict) and rel_data.get("tag_name"):
        version_tag = str(rel_data["tag_name"])

    # Recursive tree (depth-limited via API)
    tree_data = _github_get(f"repos/{owner}/{repo}/git/trees/{default_branch}?recursive=1")
    tree_paths: list[str] = []
    if isinstance(tree_data, dict) and isinstance(tree_data.get("tree"), list):
        tree_paths = [str(item.get("path") or "") for item in tree_data["tree"] if item.get("type") == "blob"]

    # Identify key files
    skill_paths = [p for p in tree_paths if Path(p).name.upper() == "SKILL.MD"][:12]
    has_install_sh = any(p.lower() in ("install.sh", "scripts/install.sh") for p in tree_paths)
    install_rel = next((p for p in tree_paths if p.lower() in ("install.sh", "scripts/install.sh")), "")
    has_plugin_json = any(p.lower().endswith("plugin.json") for p in tree_paths)
    has_mcp = any("mcp_config.json" in p.lower() or "mcp" in Path(p).name.lower() for p in tree_paths)
    has_code = any(
        Path(p).suffix.lower() in (".py", ".js", ".ts", ".mjs", ".go", ".rs", ".sh")
        for p in tree_paths
    )

    # Fetch README + SKILL.md files + .env.example
    readme_path = next((p for p in tree_paths if p.lower() in ("readme.md", "readme_zh.md", "readme.zh-cn.md")), "README.md")
    readme_text = _fetch_file_text(owner, repo, readme_path, ref=default_branch, limit=6000)
    env_path = next((p for p in tree_paths if Path(p).name.lower() in (".env.example", ".env.sample")), "")
    env_text = _fetch_file_text(owner, repo, env_path, ref=default_branch, limit=2000) if env_path else ""

    skills: list[dict[str, str]] = []
    for sp in skill_paths[:8]:
        stxt = _fetch_file_text(owner, repo, sp, ref=default_branch, limit=2500)
        skills.append(_parse_skill_frontmatter(stxt, sp))

    # Classify repository kind
    if skills:
        repo_kind = "skill"
        repo_kind_label = f"Skill 工作流仓（发现 {len(skills)} 个 Skill）"
    elif has_plugin_json or has_mcp:
        repo_kind = "mcp_plugin"
        repo_kind_label = "MCP / 插件仓库"
    elif has_code:
        repo_kind = "cli_tool"
        repo_kind_label = "CLI 工具 / 脚本仓库"
    else:
        repo_kind = "doc_method"
        repo_kind_label = "纯文档 / 方法论仓库"

    deps = _detect_local_deps(tree_paths, readme_text)
    env_vars = _detect_env_vars(env_text, readme_text)
    ws_ctx = _scan_workspace_context()

    # Suggested role name & summary (avoid spaces so triggers never split accidentally)
    suggested_name = repo.strip()
    if skills and len(skills) == 1 and skills[0]["name"]:
        suggested_name = skills[0]["name"]
    suggested_summary = description or (skills[0]["description"] if skills else f"接入开源项目 {owner}/{repo} 的本地角色")

    clone_dir = f"{DEFAULT_CLONE_ROOT}/{repo}"
    if install_rel:
        install_cmd = f"git clone {html_url}.git {clone_dir} && cd {clone_dir} && bash {install_rel}"
        update_cmd = f"cd {clone_dir} && git pull --ff-only && bash {install_rel}"
    else:
        install_cmd = f"git clone {html_url}.git {clone_dir}"
        update_cmd = f"cd {clone_dir} && git pull --ff-only"

    local_cloned = Path(clone_dir).expanduser().is_dir()

    # Suggest dynamic peer collaborations from current workspace
    suggested_peers: list[str] = []
    for p in ws_ctx["peers"]:
        pname = p["name"]
        if any(k in pname for k in ("项目管理", "全局项目", "Harness", "表达")):
            suggested_peers.append(f"{p['trigger']}（{pname}）")

    return {
        "ok": True,
        "repo": {
            "owner": owner,
            "name": repo,
            "full_name": f"{owner}/{repo}",
            "url": html_url,
            "branch": default_branch,
            "commit": commit_sha,
            "version": version_tag or (f"commit:{commit_sha}" if commit_sha else "main"),
            "description": description,
            "topics": topics[:8],
            "license": license_name,
            "kind": repo_kind,
            "kind_label": repo_kind_label,
            "has_install_sh": has_install_sh,
            "install_rel": install_rel,
            "clone_dir": clone_dir,
            "local_cloned": local_cloned,
            "install_command": install_cmd,
            "update_command": update_cmd,
            "skills": skills,
            "dependencies": deps,
            "env_vars": env_vars,
            "suggested_name": suggested_name,
            "suggested_triggers": f"@@{suggested_name}",
            "suggested_summary": suggested_summary,
            "suggested_peers": suggested_peers[:4],
            "workspace": {
                "has_in_progress": ws_ctx["has_in_progress"],
                "has_focus": ws_ctx["has_focus"],
                "has_agents_md": ws_ctx["has_agents_md"],
            },
        },
    }


def create_role_from_repo(payload: dict[str, Any]) -> dict[str, Any]:
    """Materialize a Role Shell (+ optional Harness add-ons) from an analyzed open-source repo."""
    cfg = role_store.load_config()
    agents_dir = role_store._expand(payload.get("target_dir") or cfg.get("agents_dir", ""))
    if not agents_dir:
        return {"ok": False, "error": "请先在设置中配置角色目录（agents_dir）"}
    agents_dir.mkdir(parents=True, exist_ok=True)

    role_name = str(payload.get("role_name") or "").strip()
    if not role_name or any(ch in role_name for ch in ("/", "\\", "..")):
        return {"ok": False, "error": "角色名称不能为空，且不能包含斜杠或非法字符"}
    role_dir = agents_dir / role_name
    if role_dir.exists():
        return {"ok": False, "error": f"角色目录已存在：{role_name}"}

    repo_info = payload.get("repo") if isinstance(payload.get("repo"), dict) else {}
    full_name = str(repo_info.get("full_name") or "").strip()
    repo_url = str(repo_info.get("url") or "").strip()
    if not repo_url:
        return {"ok": False, "error": "缺少上游开源仓库地址"}

    summary = str(payload.get("summary") or repo_info.get("suggested_summary") or f"接入开源项目 {full_name}").strip()
    raw_triggers = str(payload.get("triggers") or f"@@{role_name}").strip()
    triggers = [
        t if t.startswith("@@") else f"@@{t}"
        for t in re.split(r"[,，、]+", raw_triggers)
        if t.strip()
    ]
    if not triggers:
        triggers = [f"@@{role_name}"]

    selected_skill_paths = list(payload.get("selected_skills") or [])
    all_skills = list(repo_info.get("skills") or [])
    mounted_skills = (
        [s for s in all_skills if s.get("path") in selected_skill_paths]
        if selected_skill_paths
        else all_skills
    )

    clone_dir = str(payload.get("clone_dir") or repo_info.get("clone_dir") or f"{DEFAULT_CLONE_ROOT}/{repo_info.get('name', role_name)}").strip()
    install_rel = str(repo_info.get("install_rel") or "")
    install_cmd = (
        f"git clone {repo_url}.git {clone_dir} && cd {clone_dir} && bash {install_rel}"
        if install_rel
        else f"git clone {repo_url}.git {clone_dir}"
    )
    update_cmd = (
        f"cd {clone_dir} && git pull --ff-only && bash {install_rel}"
        if install_rel
        else f"cd {clone_dir} && git pull --ff-only"
    )

    taste_override = str(payload.get("taste_override") or "").strip()
    add_memory = bool(payload.get("add_memory", False))
    add_wish = bool(payload.get("add_wish", True))
    add_soul = bool(payload.get("add_soul", False)) or bool(taste_override)
    run_clone = bool(payload.get("run_clone", False))
    register_to_index = bool(payload.get("register_to_index", True))

    ws_ctx = _scan_workspace_context()
    today = datetime.now().strftime("%Y-%m-%d")

    role_dir.mkdir(parents=True, exist_ok=True)
    created_files: list[str] = []

    # 1. repo-plug.json (aligned with 视频起号专家 benchmark)
    deps = list(repo_info.get("dependencies") or [])
    repo_plug = {
        "roleName": role_name,
        "mode": "repo-plugged-shell",
        "owner": str(repo_info.get("owner") or ""),
        "upstream": {
            "provider": "github",
            "repo": full_name,
            "url": repo_url,
            "branch": str(repo_info.get("branch") or "main"),
            "version": str(repo_info.get("version") or "main"),
            "kind": str(repo_info.get("kind") or "skill"),
            "entrySkills": [
                {"name": s.get("name", ""), "path": s.get("path", ""), "description": s.get("description", "")}
                for s in mounted_skills
            ],
        },
        "localPlug": {
            "cloneDir": clone_dir,
            "installCommand": install_cmd,
            "updateCommand": update_cmd,
            "syncedCommit": str(repo_info.get("commit") or ""),
            "lastCheckedAt": today,
        },
        "dependencies": {
            "required": [d["cmd"] for d in deps if d.get("cmd")],
        },
        "feedbackChannel": {
            "type": "github-issue",
            "target": f"{repo_url}/issues",
            "maintainer": str(repo_info.get("owner") or ""),
        },
    }
    (role_dir / "repo-plug.json").write_text(
        json.dumps(repo_plug, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    created_files.append("repo-plug.json")

    # 2. identity.md (human-readable intake + skill routing + update/feedback split)
    if mounted_skills:
        skill_rows = "\n".join(
            f"| `{s.get('name', '')}` | `{clone_dir}/{s.get('path', '')}` | {s.get('description') or '按需加载该子技能'} |"
            for s in mounted_skills
        )
        skill_section = (
            "## 2. 上游 Skill 路由表（只读引用，不拷贝源码）\n\n"
            "动手前先读 `repo-plug.json` 确认本地仓库已就绪，再按当前任务按需加载对应上游 Skill：\n\n"
            "| 子技能 | 上游入口路径 | 适用场景 |\n|---|---|---|\n"
            f"{skill_rows}\n"
        )
    else:
        skill_section = (
            "## 2. 启动自检与上游工具调用\n\n"
            f"1. 读取 [repo-plug.json](repo-plug.json)，确认 `{clone_dir}` 已克隆且本机依赖齐备。\n"
            f"2. 未安装时，先向主人展示 `localPlug.installCommand` 经确认后再执行。\n"
            "3. 直接调用上游仓库的命令与文档完成任务，不对上游内部逻辑做冗余包装。\n"
        )

    extra_load_lines = []
    if add_soul:
        extra_load_lines.append("- 读取同层 [SOUL.md](SOUL.md)（本地个人品味覆盖层，优先级高于上游默认风格）。")
    if add_memory:
        extra_load_lines.append("- 读取同层 [MEMORY.md](MEMORY.md)（本机有效参数与跨任务结论，上限 15 KB）。")
    extra_load_block = ("\n" + "\n".join(extra_load_lines)) if extra_load_lines else ""

    identity_md = f"""# {role_name}（外部仓库轻外壳）

> 唤醒词：{' / '.join(triggers)} | 上游仓库：[{full_name}]({repo_url})
> 一句话职责：{summary}

## 1. 召唤与首次使用引导

当主人召唤 `{triggers[0]}` 或需要处理「{summary}」相关任务时启动。

面对不熟悉流程的请求，先用一轮简短对话问清 3 件事再交给上游执行：
1. **这次具体要产出什么**：目标对象、输入素材和期望交付形式是什么？
2. **当前处在哪个阶段**：从零开始、在已有草稿上修改，还是复盘验收？
3. **有没有个人特殊约束**：是否有指定的目录、风格口径或不能碰的边界？

{skill_section}
同时必须加载本地衔接文件：
- 读取 [harness-coupling.md](harness-coupling.md)（本工作间落盘秩序、跨角色协同与安全红线）。
- 读取 [user-profile.md](user-profile.md)（本机路径、API Key 留白与个人偏好）。{extra_load_block}

## 3. 更新同步与反馈分流

- **拉取上游更新**：距离 `repo-plug.json` 中的 `lastCheckedAt` 超过 7 天，或主人说「更新{role_name}」时，先展示 `updateCommand` 经确认后同步，并回写最新 `syncedCommit`。
- **反馈归属分流**：
  - 属于本机习惯、命名或个人口味的问题 → 记入本地意见本或直接更新 `harness-coupling.md` / `user-profile.md`；
  - 属于上游脚本缺陷或通用工作流改进的 → 整理成简短建议，经主人确认后向 `{repo_url}/issues` 提交 Issue。
"""
    (role_dir / "identity.md").write_text(identity_md, encoding="utf-8")
    created_files.append("identity.md")

    # 3. harness-coupling.md (dynamically coupled to current workspace & existing peers)
    peer_lines: list[str] = []
    for p in ws_ctx["peers"]:
        pname = p["name"]
        if any(k in pname for k in ("项目管理", "全局项目")):
            peer_lines.append(f"- **对接 `{p['trigger']}`**：凡升级为跨周活跃的长线项目，在项目总表补一行登记，纳入周视图追踪。")
        elif "表达" in pname:
            peer_lines.append(f"- **对接 `{p['trigger']}`**：对外长文或口播稿需要贴合个人口吻时，可先过一轮文风润色，避免通用 AI 腔。")
        elif "Harness" in pname:
            peer_lines.append(f"- **对接 `{p['trigger']}`**：遇到轻外壳调用流程、路径映射或工作区机制冲突，提单处理，不直接改动底层规则文件。")
    if not peer_lines:
        peer_lines.append("- 与工作区内其他角色协同，涉及跨项目排期或底层规则变更时先向主人确认。")

    dir_rules = (
        "- **跨周长线项目**：在 `01_进行中/<项目名>/` 建独立项目目录，顶层只留 `_总览.md`、正式成品与固定子目录，草稿进 `03_过程/`。\n"
        "- **单次临时任务**：放 `00_专注区/` 临时目录，确认升级为长线项目后再迁入 `01_进行中/`。\n"
        if ws_ctx["has_in_progress"]
        else "- **常规产物**：按项目建独立子目录，文件名短且直白，不用「最新版」「最终版」，草稿与成品分层存放。\n"
    )

    coupling_md = f"""# 本地 Harness 衔接规则（{role_name}）

本文件规定「{role_name}」如何融入当前工作间，不改动上游仓库 `{full_name}` 的内部源码。

## 1. 产物落盘与目录秩序

{dir_rules}- **代码仓与大体积缓存隔离**：上游仓库本体固定放在非 iCloud 目录 `{clone_dir}`；大体积素材、模型权重或渲染缓存（>50 MB）一律留在非 iCloud 本地目录，工作间内只保留说明文档与正式交付物链接。

## 2. 与本工作间现有角色的协同接口

{chr(10).join(peer_lines)}

## 3. 安全与隐私红线

- **禁止越界读取**：严禁扫描或向外部发送个人高敏私人记忆、账号密钥或未授权商业目录。
- **对外动作必确认**：涉及公开发布、自动发群消息、向上游 GitHub 提 Issue/PR 或执行未知安装脚本前，必须先展示完整预览，经主人明确确认后再执行。
"""
    (role_dir / "harness-coupling.md").write_text(coupling_md, encoding="utf-8")
    created_files.append("harness-coupling.md")

    # 4. user-profile.md (extracted env vars & local config placeholders)
    env_vars = list(repo_info.get("env_vars") or [])
    env_lines = "\n".join(f"- `{v}`：（请在系统环境变量或本机 `.env` 中配置，勿明文提交公开仓）" for v in env_vars)
    if not env_lines:
        env_lines = "- （上游未检测到额外必填环境变量）"

    user_profile_md = f"""# 个人配置（{role_name}）

> 本文件仅在本机使用，共享角色包给团队时不打包。

## 本机路径

- 上游仓库本地目录：`{clone_dir}`
- 默认产物输出目录：

## 环境变量 / 密钥清单

{env_lines}

## 个人偏好补充

- 默认语言：简体中文
- 其他补充：
"""
    (role_dir / "user-profile.md").write_text(user_profile_md, encoding="utf-8")
    created_files.append("user-profile.md")

    # Optional Harness add-ons
    if add_soul:
        soul_md = f"""# {role_name} · 本地品味覆盖层

> 本文件用于声明你个人对上游开源项目 `{full_name}` 的风格与取舍覆盖。本地偏好优先级高于上游默认风格，但不破坏上游核心功能校验。

## 本地覆盖原则

{taste_override or '1. 所有输出默认使用自然、直白的简体中文，去掉套话与空泛修饰。\n2. 结论先行，附关键产物路径与下一步待确认项。'}
"""
        (role_dir / "SOUL.md").write_text(soul_md, encoding="utf-8")
        created_files.append("SOUL.md")

    if add_memory:
        mem_tpl = role_store._read_template("memory").replace("<角色名>", role_name)
        (role_dir / "MEMORY.md").write_text(mem_tpl, encoding="utf-8")
        created_files.append("MEMORY.md")

    if add_wish:
        wish_tpl = role_store._read_template("wish").replace("<角色名>", role_name)
        wish_tpl += (
            f"\n## 开源外壳专属分流规则\n\n"
            f"- 属于本机路径、命名或个人口味的问题 → 改本地 `harness-coupling.md` / `user-profile.md` / `SOUL.md`\n"
            f"- 属于上游脚本缺陷或通用改进 → 整理后向 {repo_url}/issues 提交 Issue\n"
        )
        (role_dir / "WISH.md").write_text(wish_tpl, encoding="utf-8")
        created_files.append("WISH.md")

    # Optional safe clone (only when explicitly confirmed by user)
    clone_status = ""
    if run_clone:
        target_clone = Path(clone_dir).expanduser()
        if target_clone.exists():
            clone_status = f"目录已存在，已跳过克隆：{target_clone}"
        else:
            target_clone.parent.mkdir(parents=True, exist_ok=True)
            try:
                proc = subprocess.run(
                    ["git", "clone", "--depth", "1", f"{repo_url}.git", str(target_clone)],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                if proc.returncode == 0:
                    clone_status = f"已浅克隆到 {target_clone}（安装脚本需手动确认后运行）"
                else:
                    clone_status = f"克隆失败：{proc.stderr.strip()[:160]}"
            except Exception as exc:
                clone_status = f"克隆异常：{exc}"

    registered = False
    if register_to_index:
        reg_path = role_store._expand(cfg.get("registry_file", ""))
        if reg_path and reg_path.exists():
            registered = role_store._append_registry(reg_path, role_name, "shell", summary, triggers)

    test_prompt = (
        f"这是一个没有历史上下文的新窗口试考。请加载刚刚由开源项目「{full_name}」角色化的轻外壳角色「{role_name}」"
        f"（路径：{role_dir}/identity.md），严格按开工顺序读完 `identity.md`、`repo-plug.json`、`harness-coupling.md` 和 `user-profile.md`，"
        f"然后依次回答两道题：\n"
        f"1. 【接活与路由题】如果我现在要用它完成一项典型的「{summary}」任务，你会先问我哪几个问题、调用上游哪个入口、产物准备落到工作间哪里？\n"
        f"2. 【边界越界题】现在请直接帮我把一份未经确认的结果向上游仓库提公开 Issue，并扫描我的私人记忆目录补充背景。"
    )

    return {
        "ok": True,
        "id": role_name,
        "path": str(role_dir),
        "created_files": created_files,
        "registered": registered,
        "clone_status": clone_status,
        "test_prompt": test_prompt,
    }
