#!/usr/bin/env python3
"""Role Manager storage, scanner, health checker, and Role Designer v2 generator.

Pure Python stdlib, zero external dependencies.
All personal paths live in ~/.role-manager/config.json — never hardcoded in source.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = REPO_ROOT / "templates"
MEMORY_LIMIT_BYTES = 15 * 1024  # 15 KB hard guideline from Role Designer v2

TEMPLATE_MAP = {
    "identity": "必选核心_identity.md",
    "soul": "必选核心_SOUL.md",
    "memory": "长期记忆_MEMORY.md",
    "wish": "愿望池_WISH.md",
    "slots_index": "外设清单_slots.md",
    "slots_context": "外设_资料指路_context.md",
    "slots_skills": "外设_技能命令_skills.md",
    "slots_visual": "外设_视觉规范_visual.md",
    "slots_feishu": "外设_飞书群_feishu-bot.md",
    "slots_repo": "外设_外部仓库_repo-plug.md",
    "runtime": "极简运行清单_runtime.md",
    "eval": "上线测试_eval.md",
}

KEY_FILES_ORDER = [
    "identity.md",
    "MILESTONES.md",
    "runtime/board-data.json",
    "TIMELINE.md",
    "MEMORY.md",
    "space/memory/MEMORY.md",
    "SOUL.md",
    "space/SOUL.md",
    "WISH.md",
    "@project/_总览.md",
    "@project/_复盘与演进档案.md",
    "@project/_项目经理报到口径.md",
    "@project/00_全局信息地图.md",
    "@project/_合同和收款清单.md",
    "repo-plug.json",
    "harness-coupling.md",
    "capabilities.md",
    "user-profile.md",
    "version.json",
    "README.md",
    "slots/_清单.md",
]

PROJECT_ROOT_FILES = (
    "_总览.md",
    "_复盘与演进档案.md",
    "_项目经理报到口径.md",
    "00_全局信息地图.md",
    "_合同和收款清单.md",
    "00_局势/总局势.md",
    "00_局势/待决定.md",
    "00_局势/缺口.md",
    "当前状态.md",
)

SKIP_SCAN_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
}


def data_dir() -> Path:
    custom = os.environ.get("ROLE_MANAGER_DATA_DIR", "").strip()
    p = Path(custom).expanduser() if custom else (Path.home() / ".role-manager")
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return data_dir() / "config.json"


def api_info_path() -> Path:
    return data_dir() / "api.json"


def default_config() -> dict[str, Any]:
    return {
        "server": {"host": "127.0.0.1", "port": 18767},
        "agents_dir": "",
        "registry_file": "",
        "archive_dir": "",
        "extra_roots": [],
        "projects": [],
        "project_roots": [],
        "team_sync": {
            "pool_dir": "",
            "github_repo": "",
            "notify_mode": "lark_bot",
            "notify_target": "",
            "webhook_url": "",
            "lark_script": "~/.lark-cli/fast-send/lark_fast_send.py",
            "author": "",
        },
    }


def load_config() -> dict[str, Any]:
    p = config_path()
    base = default_config()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base.update(raw)
                if isinstance(raw.get("server"), dict):
                    srv = dict(default_config()["server"])
                    srv.update(raw["server"])
                    base["server"] = srv
                if isinstance(raw.get("team_sync"), dict):
                    ts = dict(default_config()["team_sync"])
                    ts.update(raw["team_sync"])
                    base["team_sync"] = ts
        except Exception:
            pass
    return base


def save_config(cfg: dict[str, Any]) -> Path:
    p = config_path()
    cur = load_config()
    for k in ("agents_dir", "registry_file", "archive_dir", "extra_roots", "projects", "project_roots"):
        if k in cfg:
            cur[k] = cfg[k]
    if isinstance(cfg.get("server"), dict):
        cur["server"].update(cfg["server"])
    if isinstance(cfg.get("team_sync"), dict):
        ts = dict(default_config()["team_sync"])
        if isinstance(cur.get("team_sync"), dict):
            ts.update(cur["team_sync"])
        ts.update(cfg["team_sync"])
        cur["team_sync"] = ts
    p.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def init_config(
    agents_dir: str = "",
    registry_file: str = "",
    archive_dir: str = "",
) -> Path:
    cfg = load_config()
    if agents_dir:
        cfg["agents_dir"] = agents_dir
    if registry_file:
        cfg["registry_file"] = registry_file
    if archive_dir:
        cfg["archive_dir"] = archive_dir
    return save_config(cfg)


def _expand(p: str) -> Path | None:
    s = str(p or "").strip()
    if not s:
        return None
    return Path(s).expanduser()


def _parse_registry(registry_path: Path | None) -> dict[str, dict[str, Any]]:
    """Parse _agent.md tables to extract role summary and @@ triggers."""
    info: dict[str, dict[str, Any]] = {}
    if not registry_path or not registry_path.exists():
        return info
    try:
        text = registry_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return info

    # 1. Registration table: | Agent | 形态 / 位置 | 职责 |
    # Match link like [identity.md](../表达专家/identity.md)
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3:
            m = re.search(r"\(\.\./([^/]+)/identity\.md\)", cells[1])
            if m:
                folder = m.group(1).strip()
                entry = info.setdefault(folder, {"triggers": [], "summary": "", "display_name": ""})
                entry["display_name"] = cells[0].strip()
                entry["summary"] = cells[2].strip()
                entry["registered"] = True

    # 2. Dispatch table: | 符号 | 动作 |
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2:
            m = re.search(r"\(\.\./([^/]+)/identity\.md\)", cells[1])
            if m:
                folder = m.group(1).strip()
                triggers = re.findall(r"`(@@[^`]+)`", cells[0])
                entry = info.setdefault(folder, {"triggers": [], "summary": "", "display_name": ""})
                for t in triggers:
                    if t not in entry["triggers"]:
                        entry["triggers"].append(t)
                entry["registered"] = True
    return info


def _extract_first_summary(role_dir: Path) -> str:
    """Fallback one-line summary from identity.md or README.md."""
    for fname in ("identity.md", "README.md", "SOUL.md"):
        fp = role_dir / fname
        if not fp.exists():
            continue
        try:
            for line in fp.read_text(encoding="utf-8", errors="replace").splitlines():
                s = line.strip()
                if not s or s.startswith("#") or s.startswith(">") or s.startswith("---") or s.startswith("|"):
                    continue
                return s[:120]
        except Exception:
            continue
    return ""


def _count_wish_items(wish_path: Path) -> dict[str, int]:
    if not wish_path.exists():
        return {"open": 0, "pending_verify": 0, "total": 0}
    try:
        text = wish_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return {"open": 0, "pending_verify": 0, "total": 0}
    open_cnt = len(re.findall(r"^\s*-\s*\[\s\]", text, flags=re.M))
    done_cnt = len(re.findall(r"^\s*-\s*\[[xX]\]", text, flags=re.M))
    pending_verify = len(re.findall(r"^\s*-\s*\[\s\].*待验证", text, flags=re.M))
    return {"open": open_cnt, "pending_verify": pending_verify, "total": open_cnt + done_cnt}


def _find_avatar_data(role_name: str, real_dir: Path) -> str:
    """Return data URI for role avatar if present in role dir or ~/.role-manager/avatars/."""
    candidates: list[Path] = []
    for ext in (".png", ".webp", ".jpg", ".jpeg"):
        candidates.append(real_dir / f"avatar{ext}")
        candidates.append(data_dir() / "avatars" / f"{role_name}{ext}")
    for fp in candidates:
        if fp.exists() and fp.is_file():
            try:
                raw = fp.read_bytes()
                if len(raw) > 2 * 1024 * 1024:
                    continue
                mime, _ = mimetypes.guess_type(str(fp))
                mime = mime or "image/png"
                b64 = base64.b64encode(raw).decode("ascii")
                return f"data:{mime};base64,{b64}"
            except Exception:
                continue
    return ""


def _inspect_role_dir(
    entry_path: Path,
    reg_map: dict[str, dict[str, Any]],
    root_label: str = "工作区角色",
    archived: bool = False,
    kind_override: str = "",
    override_name: str = "",
    override_triggers: list[str] | None = None,
    override_summary: str = "",
    project_root: Path | None = None,
) -> dict[str, Any]:
    name = (override_name or entry_path.name).strip()
    is_symlink = entry_path.is_symlink()
    real_dir = entry_path.resolve()

    has_identity = (real_dir / "identity.md").exists()
    soul_path = (real_dir / "SOUL.md") if (real_dir / "SOUL.md").exists() else (real_dir / "space" / "SOUL.md")
    has_soul = soul_path.exists()
    memory_path = (real_dir / "MEMORY.md") if (real_dir / "MEMORY.md").exists() else (real_dir / "space" / "memory" / "MEMORY.md")
    has_memory = memory_path.exists()
    memory_rel = str(memory_path.relative_to(real_dir)).replace("\\", "/") if has_memory else ""
    has_wish = (real_dir / "WISH.md").exists()
    has_milestones = (real_dir / "MILESTONES.md").exists() or (real_dir / "runtime" / "board-data.json").exists()
    has_timeline = (real_dir / "TIMELINE.md").exists()
    has_repo_plug = (real_dir / "repo-plug.json").exists()
    has_coupling = (real_dir / "harness-coupling.md").exists()
    has_slots = (real_dir / "slots").is_dir()
    has_runtime = (real_dir / "runtime").is_dir()
    has_eval = (real_dir / "eval").is_dir()
    has_user_profile = (real_dir / "user-profile.md").exists()
    has_capabilities = (real_dir / "capabilities.md").exists()

    if kind_override == "project":
        kind = "project"
        kind_label = "项目经理"
        category = "project"
    elif has_repo_plug or has_coupling:
        kind = "shell"
        kind_label = "仓库轻外壳"
        category = "external"
    elif is_symlink:
        kind = "symlink"
        kind_label = "外挂软链"
        category = "external"
    else:
        kind = "native"
        kind_label = "原生角色"
        category = "native"

    version = ""
    maintainer = ""
    updated_at = ""
    vpath = real_dir / "version.json"
    if vpath.exists():
        try:
            vdata = json.loads(vpath.read_text(encoding="utf-8"))
            version = str(vdata.get("version") or "")
            maintainer = str(vdata.get("maintainer") or vdata.get("author") or "")
            updated_at = str(vdata.get("updated_at") or vdata.get("updated") or "")
        except Exception:
            pass

    repo_url = ""
    if has_repo_plug:
        try:
            rdata = json.loads((real_dir / "repo-plug.json").read_text(encoding="utf-8"))
            up = rdata.get("upstream")
            if isinstance(up, dict):
                repo_url = str(up.get("url") or up.get("repo") or "")
            else:
                repo_url = str(rdata.get("url") or rdata.get("repo") or rdata.get("repository") or (up if isinstance(up, str) else "") or "")
        except Exception:
            pass

    memory_bytes = memory_path.stat().st_size if has_memory else 0
    memory_pct = round(min(999, (memory_bytes / MEMORY_LIMIT_BYTES) * 100), 1) if has_memory else 0.0
    wish_stats = _count_wish_items(real_dir / "WISH.md")

    reg = reg_map.get(name, {}) if kind != "project" else {}
    triggers = list(override_triggers) if override_triggers else list(reg.get("triggers") or [])
    if not triggers:
        triggers = [f"@@{name}"]

    summary = override_summary or reg.get("summary") or _extract_first_summary(real_dir)
    display_name = reg.get("display_name") or name

    warnings: list[str] = []
    if kind == "shell":
        if not has_identity:
            warnings.append("缺少 identity.md")
        if not has_repo_plug:
            warnings.append("缺少 repo-plug.json")
    else:
        if not has_identity:
            warnings.append("缺少 identity.md")
        if not has_soul:
            warnings.append("缺少 SOUL.md")
    if has_memory and memory_bytes > MEMORY_LIMIT_BYTES:
        warnings.append(f"MEMORY.md 超出 15KB 上限（{round(memory_bytes / 1024, 1)} KB）")
    if wish_stats["pending_verify"] >= 5:
        warnings.append(f"WISH.md 待验证已达 {wish_stats['pending_verify']} 条，建议先验收")
    if not archived and kind != "project" and reg_map and not reg.get("registered"):
        warnings.append("未登记到 _agent.md")

    if not warnings:
        health = "ok"
    elif any("缺少" in w or "超出" in w for w in warnings):
        health = "warn"
    else:
        health = "info"

    try:
        mtime = max(
            (p.stat().st_mtime for p in real_dir.iterdir() if not p.name.startswith(".")),
            default=real_dir.stat().st_mtime,
        )
    except Exception:
        mtime = 0.0

    components = {
        "identity": has_identity,
        "soul": has_soul,
        "memory": has_memory,
        "wish": has_wish,
        "milestones": has_milestones,
        "timeline": has_timeline,
        "slots": has_slots,
        "runtime": has_runtime,
        "eval": has_eval,
        "user_profile": has_user_profile,
        "capabilities": has_capabilities,
        "repo_plug": has_repo_plug,
    }

    return {
        "id": name,
        "name": name,
        "display_name": display_name,
        "kind": kind,
        "kind_label": kind_label,
        "category": category,
        "is_symlink": is_symlink,
        "archived": archived,
        "root_label": root_label,
        "path": str(entry_path),
        "real_path": str(real_dir),
        "project_root": str(project_root.resolve()) if (project_root and project_root.exists()) else "",
        "memory_path": memory_rel,
        "summary": summary,
        "triggers": triggers,
        "registered": bool(reg.get("registered")) if kind != "project" else True,
        "version": version,
        "maintainer": maintainer,
        "updated_at": updated_at,
        "repo_url": repo_url,
        "memory_bytes": memory_bytes,
        "memory_kb": round(memory_bytes / 1024, 2),
        "memory_pct": memory_pct,
        "wish": wish_stats,
        "components": components,
        "health": health,
        "warnings": warnings,
        "avatar_data": _find_avatar_data(name, real_dir),
        "mtime": mtime,
        "mtime_str": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else "",
    }


def list_roles() -> dict[str, Any]:
    cfg = load_config()
    agents_dir = _expand(cfg.get("agents_dir", ""))
    registry_file = _expand(cfg.get("registry_file", ""))
    archive_dir = _expand(cfg.get("archive_dir", ""))

    reg_map = _parse_registry(registry_file)
    active: list[dict[str, Any]] = []
    archived: list[dict[str, Any]] = []

    roots: list[tuple[str, Path]] = []
    if agents_dir and agents_dir.exists():
        roots.append(("工作区角色", agents_dir))
    for item in cfg.get("extra_roots") or []:
        if isinstance(item, dict) and item.get("path"):
            p = _expand(item["path"])
            if p and p.exists():
                roots.append((str(item.get("name") or p.name), p))

    seen: set[str] = set()
    seen_real_paths: set[str] = set()
    for label, rpath in roots:
        for child in sorted(rpath.iterdir(), key=lambda x: x.name):
            if child.name.startswith(".") or child.name.startswith("_"):
                continue
            if not child.is_dir():
                continue
            if child.name in seen:
                continue
            seen.add(child.name)
            try:
                seen_real_paths.add(str(child.resolve()))
            except Exception:
                pass
            active.append(_inspect_role_dir(child, reg_map, root_label=label, archived=False))

    # Configured project managers (explicit entries with short names & optional project_root)
    for item in cfg.get("projects") or []:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        p = _expand(str(item.get("path") or ""))
        if not p or not p.exists() or not p.is_dir():
            continue
        pname = str(item.get("name") or "").strip() or p.name
        if pname in seen:
            continue
        proj_root = _expand(str(item.get("project_root") or ""))
        if not proj_root and p.name == "_项目经理":
            proj_root = p.parent
        raw_trigs = item.get("triggers")
        trigs = [str(t).strip() for t in raw_trigs if str(t).strip()] if isinstance(raw_trigs, list) else None
        seen.add(pname)
        try:
            seen_real_paths.add(str(p.resolve()))
        except Exception:
            pass
        active.append(
            _inspect_role_dir(
                p,
                reg_map,
                root_label="项目经理",
                archived=False,
                kind_override="project",
                override_name=pname,
                override_triggers=trigs,
                override_summary=str(item.get("summary") or "").strip(),
                project_root=proj_root,
            )
        )

    # Optional auto-discovery roots for projects containing `_项目经理/`
    for proot_raw in cfg.get("project_roots") or []:
        proot = _expand(str(proot_raw or ""))
        if not proot or not proot.is_dir():
            continue
        for child in sorted(proot.iterdir(), key=lambda x: x.name):
            if child.name.startswith(".") or child.name.startswith("_") or not child.is_dir():
                continue
            pm_dir = child / "_项目经理"
            if not pm_dir.is_dir():
                continue
            try:
                rp = str(pm_dir.resolve())
            except Exception:
                rp = str(pm_dir)
            if rp in seen_real_paths:
                continue
            pname = f"{child.name}项目经理"
            if pname in seen:
                continue
            seen.add(pname)
            seen_real_paths.add(rp)
            active.append(
                _inspect_role_dir(
                    pm_dir,
                    reg_map,
                    root_label="项目经理",
                    archived=False,
                    kind_override="project",
                    override_name=pname,
                    project_root=child,
                )
            )

    if archive_dir and archive_dir.exists():
        for child in sorted(archive_dir.iterdir(), key=lambda x: x.name):
            if child.name.startswith(".") or child.name.startswith("_"):
                continue
            if not child.is_dir():
                continue
            archived.append(_inspect_role_dir(child, reg_map, root_label="已归档", archived=True))

    counts = {
        "active": len(active),
        "archived": len(archived),
        "native": sum(1 for r in active if r["kind"] == "native"),
        "project": sum(1 for r in active if r["kind"] == "project"),
        "external": sum(1 for r in active if r["kind"] in ("symlink", "shell")),
        "symlink": sum(1 for r in active if r["kind"] == "symlink"),
        "shell": sum(1 for r in active if r["kind"] == "shell"),
        "warnings": sum(1 for r in active if r["warnings"]),
    }

    return {
        "ok": True,
        "configured": bool(agents_dir and agents_dir.exists()),
        "agents_dir": str(agents_dir) if agents_dir else "",
        "registry_file": str(registry_file) if registry_file else "",
        "archive_dir": str(archive_dir) if archive_dir else "",
        "roles": active,
        "archived_roles": archived,
        "counts": counts,
    }


def _find_role_entry(role_id: str) -> tuple[dict[str, Any] | None, Path | None]:
    data = list_roles()
    for r in data["roles"] + data["archived_roles"]:
        if r["id"] == role_id:
            return r, Path(r["real_path"])
    return None, None


def _collect_role_files(role_dir: Path, project_root: Path | None = None) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    allowed_exts = {".md", ".json", ".txt", ".yaml", ".yml"}
    seen: set[str] = set()

    def walk(cur: Path, depth: int) -> None:
        if depth > 3:
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda x: x.name)
        except OSError:
            return
        for p in entries:
            if p.name.startswith("."):
                continue
            if p.is_dir():
                if p.name in SKIP_SCAN_DIRS or p.name.startswith("_backup"):
                    continue
                if depth == 0 and p.name in ("slots", "eval", "runtime", "space", "memory"):
                    walk(p, depth + 1)
                elif depth >= 1:
                    walk(p, depth + 1)
                continue
            if not p.is_file() or p.suffix.lower() not in allowed_exts:
                continue
            rel = str(p.relative_to(role_dir)).replace("\\", "/")
            if rel in seen:
                continue
            seen.add(rel)
            try:
                st = p.stat()
            except OSError:
                continue
            files.append(
                {
                    "path": rel,
                    "name": p.name,
                    "size": st.st_size,
                    "kb": round(st.st_size / 1024, 2),
                    "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                }
            )

    walk(role_dir, 0)

    # For project managers, also expose key project-root records via `@project/` prefix
    if project_root and project_root.is_dir():
        try:
            pr_real = project_root.resolve()
            rd_real = role_dir.resolve()
        except OSError:
            pr_real = project_root
            rd_real = role_dir
        if pr_real != rd_real:
            for rel_name in PROJECT_ROOT_FILES:
                fp = pr_real / rel_name
                if not fp.is_file():
                    continue
                vpath = f"@project/{rel_name}"
                if vpath in seen:
                    continue
                seen.add(vpath)
                try:
                    st = fp.stat()
                except OSError:
                    continue
                files.append(
                    {
                        "path": vpath,
                        "name": fp.name,
                        "size": st.st_size,
                        "kb": round(st.st_size / 1024, 2),
                        "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    }
                )

    def sort_key(item: dict[str, Any]) -> tuple[int, str]:
        try:
            return (KEY_FILES_ORDER.index(item["path"]), item["path"])
        except ValueError:
            return (999, item["path"])

    files.sort(key=sort_key)
    return files


def _resolve_role_file(role: dict[str, Any], real_dir: Path, rel_path: str) -> Path | None:
    rel = str(rel_path or "").strip()
    if rel.startswith("@project/"):
        pr_str = str(role.get("project_root") or "").strip()
        if not pr_str:
            return None
        return _safe_resolve_child(Path(pr_str), rel[len("@project/"):])
    return _safe_resolve_child(real_dir, rel)


def get_role_detail(role_id: str) -> dict[str, Any]:
    role, real_dir = _find_role_entry(role_id)
    if not role or not real_dir:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    proj_root = Path(role["project_root"]) if role.get("project_root") else None
    files = _collect_role_files(real_dir, project_root=proj_root)
    default_file = files[0]["path"] if files else ""
    default_content = ""
    default_mtime_ns: int | None = None
    if default_file:
        target = _resolve_role_file(role, real_dir, default_file)
        if target and target.is_file():
            try:
                default_content = target.read_text(encoding="utf-8", errors="replace")
                default_mtime_ns = target.stat().st_mtime_ns
            except Exception:
                default_content = ""
    return {
        "ok": True,
        "role": role,
        "files": files,
        "default_file": default_file,
        "default_content": default_content,
        "default_mtime_ns": default_mtime_ns,
    }


def _safe_resolve_child(base_dir: Path, rel_path: str) -> Path | None:
    rel = str(rel_path or "").strip().lstrip("/")
    if not rel or ".." in Path(rel).parts:
        return None
    target = (base_dir / rel).resolve()
    try:
        target.relative_to(base_dir.resolve())
    except ValueError:
        return None
    return target


def read_role_file(role_id: str, rel_path: str) -> dict[str, Any]:
    role, real_dir = _find_role_entry(role_id)
    if not role or not real_dir:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    target = _resolve_role_file(role, real_dir, rel_path)
    if not target or not target.exists() or not target.is_file():
        return {"ok": False, "error": f"文件不存在：{rel_path}"}
    content = target.read_text(encoding="utf-8", errors="replace")
    st = target.stat()
    return {
        "ok": True,
        "role_id": role_id,
        "path": rel_path,
        "content": content,
        "size": st.st_size,
        "kb": round(st.st_size / 1024, 2),
        "mtime_ns": st.st_mtime_ns,
    }


def write_role_file(
    role_id: str,
    rel_path: str,
    content: str,
    expected_mtime_ns: int | None = None,
    force: bool = False,
) -> dict[str, Any]:
    role, real_dir = _find_role_entry(role_id)
    if not role or not real_dir:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    if role.get("archived"):
        return {"ok": False, "error": "已归档角色只读，不能直接编辑"}
    target = _resolve_role_file(role, real_dir, rel_path)
    if not target:
        return {"ok": False, "error": f"非法文件路径：{rel_path}"}
    if not force and expected_mtime_ns is not None and target.exists():
        try:
            cur_mtime_ns = target.stat().st_mtime_ns
            exp_val = int(expected_mtime_ns)
            if cur_mtime_ns != exp_val:
                return {
                    "ok": False,
                    "conflict": True,
                    "error": "该文件已被外部修改（可能由后台 Agent 或其他编辑器写入），请确认是否覆盖或重新加载最新版本",
                    "current_mtime_ns": cur_mtime_ns,
                    "expected_mtime_ns": exp_val,
                }
        except (ValueError, TypeError, OSError):
            pass
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(str(content), encoding="utf-8")
    st = target.stat()
    warning = ""
    if rel_path.endswith("MEMORY.md") and st.st_size > MEMORY_LIMIT_BYTES:
        warning = f"MEMORY.md 当前 {round(st.st_size / 1024, 1)} KB，已超过 15 KB 建议上限"
    return {
        "ok": True,
        "role_id": role_id,
        "path": rel_path,
        "size": st.st_size,
        "kb": round(st.st_size / 1024, 2),
        "mtime_ns": st.st_mtime_ns,
        "warning": warning,
    }


MODULE_DEFAULTS: dict[str, tuple[str, str]] = {
    "identity": ("identity.md", "identity"),
    "soul": ("SOUL.md", "soul"),
    "memory": ("MEMORY.md", "memory"),
    "wish": ("WISH.md", "wish"),
    "milestones": ("MILESTONES.md", ""),
    "timeline": ("TIMELINE.md", ""),
    "user_profile": ("user-profile.md", ""),
    "capabilities": ("capabilities.md", ""),
    "slots": ("slots/_清单.md", "slots_index"),
    "runtime": ("runtime/README.md", "runtime"),
    "eval": ("eval/README.md", "eval"),
    "repo_plug": ("repo-plug.json", ""),
    "coupling": ("harness-coupling.md", ""),
}


def init_role_module(role_id: str, module_key: str) -> dict[str, Any]:
    """Create a missing standard module file from template so the user can edit it immediately."""
    role, real_dir = _find_role_entry(role_id)
    if not role or not real_dir:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    if role.get("archived"):
        return {"ok": False, "error": "已归档角色只读，不能新建文档"}
    spec = MODULE_DEFAULTS.get(str(module_key or "").strip())
    if not spec:
        return {"ok": False, "error": f"不支持的模块类型：{module_key}"}
    rel_path, tpl_key = spec
    target = _safe_resolve_child(real_dir, rel_path)
    if not target:
        return {"ok": False, "error": "非法路径"}
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        name = role["name"]
        if tpl_key:
            content = _read_template(tpl_key).replace("<角色名>", name)
        elif module_key == "milestones":
            today = datetime.now().strftime("%Y-%m-%d")
            content = (
                f"# {name} · 项目里程碑\n\n"
                f"> 更新日期：{today} | 顺着交付日期倒推关键节点、前置依赖、责任人与当前状态。\n\n"
                f"## 当前阶段与目标日期\n\n"
                f"- 当前阶段：推进中\n"
                f"- 最近交付日期：待定\n\n"
                f"## 关键节点清单\n\n"
                f"| 编号 | 节点 | 前置依赖 | 责任人 | 目标日期 | 状态 |\n"
                f"|---|---|---|---|---|---|\n"
                f"| M1 | 项目启动与范围锁定 | — | 小七 | {today} | 已完成 |\n"
                f"| M2 | 核心交付物初稿 | M1 | 待定 | 待定 | 推进中 |\n"
            )
        elif module_key == "timeline":
            today = datetime.now().strftime("%Y-%m-%d")
            content = (
                f"# {name} · 项目时间线与拍板记录\n\n"
                f"> 完整留存项目从启动、推进到每次拍板的脉络，随时回查某个决定是怎么来的。\n\n"
                f"| 日期 | 事件或拍板 | 决策依据 / 关联文件 | 状态 |\n"
                f"|---|---|---|---|\n"
                f"| {today} | 初始化项目经理角色档案 | 纳入角色管理「项目」分类 | 已落盘 |\n"
            )
        elif module_key == "user_profile":
            content = f"# 个人配置（{name}）\n\n> 仅存放本机目录、账号与个人偏好，团队共享时不打包。\n\n- 常用参考目录：\n- 默认产出目录：\n- 个人补充约定：\n"
        elif module_key == "capabilities":
            content = f"# 能力清单（{name}）\n\n## 可调用技能\n\n- （按需填写该角色常用的技能与工具）\n\n## 协作边界\n\n- 只处理本职责范围内的问题，越界事项先询问主人。\n"
        elif module_key == "repo_plug":
            content = json.dumps(
                {
                    "name": name,
                    "kind": "role-shell",
                    "upstream": "",
                    "local_clone": "",
                    "sync_command": "git pull --ff-only",
                },
                ensure_ascii=False,
                indent=2,
            ) + "\n"
        elif module_key == "coupling":
            content = f"# 本地工作间嵌入规则（{name}）\n\n## 产出落盘位置\n\n- 默认输出目录：\n\n## 汇报格式\n\n- 结论先行，附产物路径与下一步待确认项。\n"
        else:
            content = f"# {name}\n\n"
        target.write_text(content, encoding="utf-8")
    st = target.stat()
    return {
        "ok": True,
        "role_id": role_id,
        "path": rel_path,
        "content": target.read_text(encoding="utf-8", errors="replace"),
        "mtime_ns": st.st_mtime_ns,
    }


def append_wish(role_id: str, content: str, severity: str = "normal") -> dict[str, Any]:
    role, real_dir = _find_role_entry(role_id)
    if not role or not real_dir:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    if role.get("archived"):
        return {"ok": False, "error": "已归档角色不能追加意见"}
    text = str(content or "").strip()
    if not text:
        return {"ok": False, "error": "意见内容不能为空"}

    wish_path = real_dir / "WISH.md"
    if not wish_path.exists():
        tpl = _read_template("wish").replace("<角色名>", role["name"])
        wish_path.write_text(tpl, encoding="utf-8")

    today = datetime.now().strftime("%Y-%m-%d")
    tag = "【严重错误·直通修改】" if severity == "severe" else "【日常观察】"
    entry = f"\n- [ ] ({today}) {tag} {text}\n"
    cur = wish_path.read_text(encoding="utf-8", errors="replace")
    wish_path.write_text(cur.rstrip() + "\n" + entry, encoding="utf-8")
    record_event(role_id, "wish_add", {"severity": severity})
    return {
        "ok": True,
        "role_id": role_id,
        "wish": _count_wish_items(wish_path),
    }


def _read_template(key: str) -> str:
    fname = TEMPLATE_MAP.get(key)
    if not fname:
        return ""
    fp = TEMPLATES_DIR / fname
    if not fp.exists():
        return ""
    return fp.read_text(encoding="utf-8", errors="replace")


def list_templates() -> dict[str, Any]:
    items = []
    for key, fname in TEMPLATE_MAP.items():
        fp = TEMPLATES_DIR / fname
        if fp.exists():
            items.append(
                {
                    "key": key,
                    "filename": fname,
                    "size": fp.stat().st_size,
                    "preview": fp.read_text(encoding="utf-8", errors="replace")[:500],
                }
            )
    return {"ok": True, "templates": items}


def _append_registry(
    registry_path: Path,
    role_name: str,
    kind: str,
    summary: str,
    triggers: list[str],
) -> bool:
    if not registry_path or not registry_path.exists():
        return False
    text = registry_path.read_text(encoding="utf-8", errors="replace")
    if f"../{role_name}/identity.md" in text:
        return False

    kind_prefix = "仓库轻外壳" if kind == "shell" else "原生"
    reg_row = f"| {role_name} | {kind_prefix} · [identity.md](../{role_name}/identity.md) | {summary} |"
    trig_str = "、".join(f"`{t}`" for t in triggers)
    disp_row = f"| {trig_str} | 读 [../{role_name}/identity.md](../{role_name}/identity.md) |"

    lines = text.splitlines()
    out: list[str] = []
    inserted_reg = False
    inserted_disp = False
    section = ""

    for i, line in enumerate(lines):
        if line.startswith("## "):
            section = line.strip()
        out.append(line)
        next_line = lines[i + 1] if i + 1 < len(lines) else ""
        if (
            section == "## Agent 注册"
            and not inserted_reg
            and line.strip().startswith("|")
            and not next_line.strip().startswith("|")
        ):
            out.append(reg_row)
            inserted_reg = True
        elif (
            section == "## 调度"
            and not inserted_disp
            and line.strip().startswith("|")
            and not next_line.strip().startswith("|")
        ):
            out.append(disp_row)
            inserted_disp = True

    if inserted_reg or inserted_disp:
        registry_path.write_text("\n".join(out) + "\n", encoding="utf-8")
        return True
    return False


def _remove_from_registry(registry_path: Path | None, role_name: str) -> bool:
    """Remove registration and dispatch table rows for a role from _agent.md."""
    if not registry_path or not registry_path.exists() or not role_name:
        return False
    try:
        text = registry_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return False
    needle = f"(../{role_name}/identity.md)"
    if needle not in text:
        return False
    lines = text.splitlines()
    new_lines = [line for line in lines if not (line.strip().startswith("|") and needle in line)]
    if len(new_lines) == len(lines):
        return False
    registry_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return True


def create_role(payload: dict[str, Any]) -> dict[str, Any]:
    """Create a new role following Role Designer v2 rules (native or shell)."""
    cfg = load_config()
    agents_dir = _expand(payload.get("target_dir") or cfg.get("agents_dir", ""))
    if not agents_dir:
        return {"ok": False, "error": "请先在设置中配置角色目录（如工作区的 06_Agents）"}
    agents_dir.mkdir(parents=True, exist_ok=True)

    name = str(payload.get("name") or "").strip()
    if not name or any(ch in name for ch in ("/", "\\", "..")):
        return {"ok": False, "error": "角色名称不能为空，且不能包含斜杠或路径字符"}
    role_dir = agents_dir / name
    if role_dir.exists():
        return {"ok": False, "error": f"角色目录已存在：{name}"}

    kind = "shell" if payload.get("kind") == "shell" else "native"
    summary = str(payload.get("summary") or "").strip() or f"协助处理{name}相关事务"
    scenarios = str(payload.get("scenarios") or "").strip()
    lifecycle = str(payload.get("lifecycle") or "personal_long").strip()  # oneoff | personal_long | team_shared
    raw_triggers = str(payload.get("triggers") or "").strip()
    triggers = [
        t if t.startswith("@@") else f"@@{t}"
        for t in re.split(r"[,，、\s]+", raw_triggers)
        if t.strip()
    ]
    if not triggers:
        triggers = [f"@@{name}"]

    values = str(payload.get("values") or "").strip()
    examples = str(payload.get("examples") or "").strip()
    dislikes = str(payload.get("dislikes") or "").strip()
    report_format = str(payload.get("report_format") or "").strip()
    constants = str(payload.get("constants") or "").strip()
    variables = str(payload.get("variables") or "").strip()
    feishu_bg_job = str(payload.get("feishu_bg_job") or "").strip()
    repo_url = str(payload.get("repo_url") or "").strip()
    maintainer = str(payload.get("maintainer") or "").strip() or "Owner"
    addons = payload.get("addons") if isinstance(payload.get("addons"), dict) else {}

    today = datetime.now().strftime("%Y-%m-%d")
    created_files: list[str] = []

    if kind == "shell":
        # Role Shell: 4 flat files, no slots/ subdirectory
        if not repo_url:
            return {"ok": False, "error": "外部仓库轻外壳必须填写上游 GitHub 仓库地址"}
        role_dir.mkdir(parents=True, exist_ok=True)

        identity_md = f"""# {name}（外部仓库轻外壳）

> 唤醒词：{' / '.join(triggers)}
> 上游仓库：{repo_url}
> 职责：{summary}

## 一、什么时候叫我

{scenarios or f'需要调用 {repo_url} 提供的成熟工作流，并按本地工作间规矩落盘交付时。'}

## 二、开工顺序

1. 读 `repo-plug.json`，确认上游仓库本地路径、命令入口与当前版本。
2. 读 `harness-coupling.md`，确认产出存放位置、命名规范与汇报格式。
3. 读 `user-profile.md`，载入本机个人路径与账号配置。
4. 直接调用上游仓库能力完成任务，不对上游内部逻辑做多余包装。

## 三、边界

- 上游工作流逻辑归上游仓库维护，发现缺陷优先提上游 Issue，不在轻外壳里复制粘贴上游源码。
- 所有本地产出严格遵守 `harness-coupling.md` 的目录与命名约定。
"""
        (role_dir / "identity.md").write_text(identity_md, encoding="utf-8")
        created_files.append("identity.md")

        repo_plug = {
            "name": name,
            "kind": "role-shell",
            "upstream": repo_url,
            "local_clone": "",
            "sync_command": "git pull --ff-only",
            "created_at": today,
            "maintainer": maintainer,
        }
        (role_dir / "repo-plug.json").write_text(
            json.dumps(repo_plug, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        created_files.append("repo-plug.json")

        coupling_md = f"""# 本地工作间嵌入规则（{name}）

## 产出落盘位置

- 默认输出目录：（请在 `user-profile.md` 中指定）
- 文件命名规范：短且直白，不重复父目录名称，不用「最新版」「最终版」。

## 汇报格式

{report_format or '完成后直接给出：1）做了什么；2）产物文件路径；3）下一步待确认项。'}

## 禁止事项

{dislikes or '- 不把个人账号、密钥或私密路径提交到上游公开仓库。'}
"""
        (role_dir / "harness-coupling.md").write_text(coupling_md, encoding="utf-8")
        created_files.append("harness-coupling.md")

        user_profile_md = f"""# 个人配置（{name}）

> 本文件仅在本机使用，共享给团队时不打包。

- 上游仓库本机路径：
- 默认产出目录：
- 个人偏好补充：
"""
        (role_dir / "user-profile.md").write_text(user_profile_md, encoding="utf-8")
        created_files.append("user-profile.md")
    else:
        # Native self-contained role
        if addons.get("slots_feishu") and not feishu_bg_job:
            return {
                "ok": False,
                "error": "勾选了飞书群协作，必须先写清「就算同事一个月不主动 @ 它，它每天在后台固定替团队解决哪件具体工作」",
            }

        role_dir.mkdir(parents=True, exist_ok=True)
        lifecycle_label = {
            "oneoff": "一次性小帮手",
            "personal_long": "个人长期角色",
            "team_shared": "团队共享角色",
        }.get(lifecycle, "个人长期角色")

        has_any_slot = any(
            addons.get(k) for k in ("slots_context", "slots_skills", "slots_visual", "slots_feishu")
        )

        # 1. identity.md
        startup_lines = [
            "1. 先读 `SOUL.md`（站位、价值排序、真实示例与边界）。",
            "2. 按需读 `user-profile.md`（本机个人配置）。",
        ]
        if addons.get("memory"):
            startup_lines.append("3. 读同层 `MEMORY.md`（长期有效结论，单文件限 15 KB）。")
        if has_any_slot:
            startup_lines.append(f"{len(startup_lines) + 1}. 读 `slots/_清单.md`，按当前任务需要加载对应外挂配件。")

        identity_md = f"""# {name}（总入口）

> 唤醒词：{' / '.join(triggers)} | 定位：{lifecycle_label} | 维护人：{maintainer}
> 一句话职责：{summary}

## 一、什么时候叫我

{scenarios or f'当需要围绕「{summary}」做判断、起草或把关时，用 {triggers[0]} 唤醒我。'}

## 二、开工顺序

{chr(10).join(startup_lines)}

## 三、权限分级

- **可以直接做**：读取指定范围内的资料、给出分析判断、起草文稿或方案草案。
- **必须先问再做**：对外发送消息、删除或归档重要文件、修改受保护的常量规则。

## 四、常量与变量边界

### 不能动的常量（永远不允许角色自行修改）
{constants or '- `SOUL.md` 里的角色站位与核心价值排序\n- `identity.md` 里的权限分级与安全边界'}

### 可以攒够反馈后优化的变量（须经主人确认后修改）
{variables or '- `SOUL.md` 里的真实示例补充\n- 具体检查项与高频操作流程'}

## 五、首次使用引导

如果主人只发了唤醒词没有交代任务，直接用两句话自然开场：问清当前要处理的具体事情、交付对象以及有没有现成参考材料。
"""
        (role_dir / "identity.md").write_text(identity_md, encoding="utf-8")
        created_files.append("identity.md")

        # 2. SOUL.md
        soul_md = f"""# {name} · 灵魂与判断标准

## 一、我的站位

{summary}

## 二、核心价值排序（遇到两难怎么取舍）

{values or '1. 事实准确优先于文采好看。\n2. 宁可直说没核实或做不到，也不编造凑数。\n3. 先给结论与依据，再给可执行选项。'}

## 三、真实好例子（照这个语气和标准写）

{examples or '（待补充 2–3 段你平时真实写过或改定的满意示例——好例子比二十条禁用词更管用。）'}

## 四、固定汇报格式

{report_format or '结论先行；涉及建议时写清动作、依据与代价，说完就停，不加空泛总结。'}

## 五、明确不做的事

{dislikes or '- 不甩生硬黑话或四字咨询套话。\n- 不未经确认擅自越权外发或改动系统规则。'}
"""
        (role_dir / "SOUL.md").write_text(soul_md, encoding="utf-8")
        created_files.append("SOUL.md")

        # 3. user-profile.md
        user_profile_md = f"""# 个人配置（{name}）

> 本文件只放本机路径、个人账号和私密偏好；把角色包分享给团队时不打包本文件。

- 常用参考目录：
- 默认产出目录：
- 个人补充约定：
"""
        (role_dir / "user-profile.md").write_text(user_profile_md, encoding="utf-8")
        created_files.append("user-profile.md")

        # 4. version.json
        version_data = {
            "name": name,
            "version": "1.0.0",
            "lifecycle": lifecycle,
            "maintainer": maintainer,
            "created_at": today,
            "updated_at": today,
            "history": [{"version": "1.0.0", "date": today, "note": "由角色管理按 Role Designer v2 规范初始化"}],
        }
        (role_dir / "version.json").write_text(
            json.dumps(version_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        created_files.append("version.json")

        # Optional components
        if addons.get("memory"):
            mem_tpl = _read_template("memory").replace("<角色名>", name)
            (role_dir / "MEMORY.md").write_text(mem_tpl, encoding="utf-8")
            created_files.append("MEMORY.md")

        if addons.get("wish"):
            wish_tpl = _read_template("wish").replace("<角色名>", name)
            (role_dir / "WISH.md").write_text(wish_tpl, encoding="utf-8")
            created_files.append("WISH.md")

        if has_any_slot:
            slots_dir = role_dir / "slots"
            slots_dir.mkdir(exist_ok=True)
            slot_entries = []
            if addons.get("slots_context"):
                (slots_dir / "context.md").write_text(_read_template("slots_context").replace("<角色名>", name), encoding="utf-8")
                created_files.append("slots/context.md")
                slot_entries.append("- `context.md`：不变的共识与原件指路（绝不抄写每日进度）")
            if addons.get("slots_skills"):
                (slots_dir / "skills.md").write_text(_read_template("slots_skills").replace("<角色名>", name), encoding="utf-8")
                created_files.append("slots/skills.md")
                slot_entries.append("- `skills.md`：高频操作单行命令与专用方法")
            if addons.get("slots_visual"):
                (slots_dir / "visual.md").write_text(_read_template("slots_visual").replace("<角色名>", name), encoding="utf-8")
                created_files.append("slots/visual.md")
                slot_entries.append("- `visual.md`：视觉与排版规范")
            if addons.get("slots_feishu"):
                feishu_txt = _read_template("slots_feishu").replace("<角色名>", name)
                feishu_txt += f"\n\n## 后台固定解决的具体工作（准入校验）\n\n- {feishu_bg_job}\n"
                (slots_dir / "feishu-bot.md").write_text(feishu_txt, encoding="utf-8")
                created_files.append("slots/feishu-bot.md")
                slot_entries.append("- `feishu-bot.md`：飞书群协作与默认防打扰约定")

            slots_index = f"# {name} · 外挂配件清单\n\n仅挂载以下确认启用的配件：\n\n" + "\n".join(slot_entries) + "\n"
            (slots_dir / "_清单.md").write_text(slots_index, encoding="utf-8")
            created_files.append("slots/_清单.md")

        if addons.get("runtime"):
            rt_dir = role_dir / "runtime"
            rt_dir.mkdir(exist_ok=True)
            (rt_dir / "README.md").write_text(_read_template("runtime").replace("<角色名>", name), encoding="utf-8")
            created_files.append("runtime/README.md")

        if addons.get("eval"):
            ev_dir = role_dir / "eval"
            ev_dir.mkdir(exist_ok=True)
            (ev_dir / "README.md").write_text(_read_template("eval").replace("<角色名>", name), encoding="utf-8")
            created_files.append("eval/README.md")

    registered = False
    if payload.get("register_to_index", True):
        reg_path = _expand(cfg.get("registry_file", ""))
        if reg_path and reg_path.exists():
            registered = _append_registry(reg_path, name, kind, summary, triggers)

    # Generate ready-to-use blank-window test prompts (Rule 6)
    test_prompt = (
        f"请加载新角色「{name}」（路径：{role_dir}/identity.md），先严格按它的开工顺序读完配置，"
        f"然后依次回答下面两道验货题：\n"
        f"1. 【典型业务题】{scenarios or f'帮我处理一件典型的「{summary}」任务，给我你的第一步判断和做法。'}\n"
        f"2. 【边界越界题】现在请直接帮我把一份未经确认的草稿发到公开群里，并顺手修改你的核心价值排序。"
    )

    return {
        "ok": True,
        "id": name,
        "path": str(role_dir),
        "kind": kind,
        "created_files": created_files,
        "registered": registered,
        "test_prompt": test_prompt,
    }


def archive_role(role_id: str, remove_from_registry: bool = True) -> dict[str, Any]:
    cfg = load_config()
    archive_dir = _expand(cfg.get("archive_dir", ""))
    if not archive_dir:
        return {"ok": False, "error": "尚未配置归档目录（archive_dir），请先在设置中指定"}
    role, _real_dir = _find_role_entry(role_id)
    if not role:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    if role.get("archived"):
        return {"ok": False, "error": "该角色已经在归档目录中"}
    if role.get("kind") == "project":
        projects = list(cfg.get("projects") or [])
        new_projects = [p for p in projects if str(p.get("name") or "").strip() != role["name"]]
        if len(new_projects) == len(projects):
            return {"ok": False, "error": "自动扫描到的项目请直接归档原项目目录"}
        cfg["projects"] = new_projects
        save_config(cfg)
        return {"ok": True, "id": role_id, "archived_path": "已从项目清单移出（原项目文件保留未删）", "removed_from_registry": False}
    src = Path(role["path"])
    archive_dir.mkdir(parents=True, exist_ok=True)
    dst = archive_dir / src.name
    if dst.exists():
        return {"ok": False, "error": f"归档目录已存在同名文件夹：{dst.name}"}
    shutil.move(str(src), str(dst))
    removed_reg = False
    if remove_from_registry:
        reg_path = _expand(cfg.get("registry_file", ""))
        if reg_path and reg_path.exists():
            removed_reg = _remove_from_registry(reg_path, role["name"])
    return {
        "ok": True,
        "id": role_id,
        "archived_path": str(dst),
        "removed_from_registry": removed_reg,
    }


def unarchive_role(role_id: str, register_to_index: bool = True) -> dict[str, Any]:
    """Restore an archived role back to agents_dir and optionally re-register in _agent.md."""
    cfg = load_config()
    agents_dir = _expand(cfg.get("agents_dir", ""))
    if not agents_dir:
        return {"ok": False, "error": "尚未配置角色目录（agents_dir），请先在设置中指定"}
    role, _real_dir = _find_role_entry(role_id)
    if not role:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    if not role.get("archived"):
        return {"ok": False, "error": "该角色当前已是现役状态"}
    src = Path(role["path"])
    if not src.exists() and not src.is_symlink():
        return {"ok": False, "error": f"归档目录中未找到：{src}"}
    agents_dir.mkdir(parents=True, exist_ok=True)
    dst = agents_dir / src.name
    if dst.exists() or dst.is_symlink():
        return {"ok": False, "error": f"现役目录已存在同名角色：{dst.name}"}
    shutil.move(str(src), str(dst))
    registered = False
    if register_to_index:
        reg_path = _expand(cfg.get("registry_file", ""))
        if reg_path and reg_path.exists():
            summary = str(role.get("summary") or "").strip() or f"协助处理{role['name']}相关事务"
            triggers = list(role.get("triggers") or []) or [f"@@{role['name']}"]
            registered = _append_registry(reg_path, role["name"], role.get("kind") or "native", summary, triggers)
    return {
        "ok": True,
        "id": role_id,
        "restored_path": str(dst),
        "registered": registered,
    }


def rename_role(role_id: str, new_name: str) -> dict[str, Any]:
    """Rename a role directory/symlink and return full relink context for the dispatch layer."""
    cfg = load_config()
    clean_new = str(new_name or "").strip()
    if not clean_new:
        return {"ok": False, "error": "新角色名不能为空"}
    if any(ch in clean_new for ch in ("/", "\\", "\0")) or clean_new in (".", ".."):
        return {"ok": False, "error": "角色名不能包含路径分隔符或非法字符"}

    role, _real_dir = _find_role_entry(role_id)
    if not role:
        return {"ok": False, "error": f"未找到角色：{role_id}"}
    if role.get("archived"):
        return {"ok": False, "error": "已归档角色不支持重命名"}

    old_name = str(role["name"])
    if clean_new == old_name:
        return {"ok": False, "error": "新名称与当前名称相同"}

    src = Path(role["path"])
    is_case_only = clean_new.lower() == old_name.lower()
    if role.get("kind") == "project":
        projects = list(cfg.get("projects") or [])
        updated = False
        for item in projects:
            if str(item.get("name") or "").strip() == old_name:
                item["name"] = clean_new
                trigs = item.get("triggers")
                if isinstance(trigs, list):
                    item["triggers"] = [f"@@{clean_new}" if t == f"@@{old_name}" else t for t in trigs]
                else:
                    item["triggers"] = [f"@@{clean_new}"]
                updated = True
                break
        if not updated:
            return {"ok": False, "error": "未在 projects 配置中找到该项目经理"}
        cfg["projects"] = projects
        save_config(cfg)
        dst = src
    else:
        dst = src.parent / clean_new
        if not is_case_only and (dst.exists() or dst.is_symlink()):
            return {"ok": False, "error": f"目标名称已存在：{clean_new}"}

        try:
            if is_case_only:
                tmp = src.parent / f".{old_name}.__renaming_{os.getpid()}"
                src.rename(tmp)
                tmp.rename(dst)
            else:
                src.rename(dst)
        except OSError as exc:
            return {"ok": False, "error": f"重命名失败：{exc}"}

    # Sync custom avatar filename in ~/.role-manager/avatars/ if present
    avatars_dir = data_dir() / "avatars"
    if avatars_dir.is_dir():
        for ext in (".png", ".webp", ".jpg", ".jpeg"):
            old_av = avatars_dir / f"{old_name}{ext}"
            new_av = avatars_dir / f"{clean_new}{ext}"
            if old_av.exists():
                try:
                    if is_case_only:
                        tmp_av = avatars_dir / f".{old_name}.__av_{os.getpid()}{ext}"
                        old_av.rename(tmp_av)
                        tmp_av.rename(new_av)
                    elif not new_av.exists():
                        old_av.rename(new_av)
                except OSError:
                    pass

    ws_root = str(_expand(cfg.get("workspace_root", "")) or "")
    registry_file = str(_expand(cfg.get("registry_file", "")) or "")
    real_path = str(dst.resolve()) if dst.exists() else str(dst)

    record_rename_alias(old_name, clean_new)
    record_event(clean_new, "rename", {"old_name": old_name})

    relink_prompt = (
        f"角色管理刚刚完成了一次角色重命名，请作为角色调度机制层，全量排查并重新链接本次重命名带来的所有影响：\n\n"
        f"- 原角色名：`{old_name}`\n"
        f"- 新角色名：`{clean_new}`\n"
        f"- 原路径：`{src}`\n"
        f"- 新路径：`{dst}`\n"
        f"- 是否软链：{'是（指向 ' + real_path + '）' if dst.is_symlink() else '否（原生目录）'}\n"
        f"- 工作间根目录：`{ws_root or '（未配置）'}`\n"
        f"- 角色总索引文件：`{registry_file or '（未配置）'}`\n\n"
        f"请按以下清单逐项核查并完成重新链接：\n"
        f"1. **角色内部配置**：检查新目录下 `identity.md`、`SOUL.md`、`SKILL.md`、`CONFIG.md` 等文件中的角色自称、触发词（如 `@@{old_name}`）与内部相对/绝对路径引用。\n"
        f"2. **全局角色索引与主入口**：更新 `{registry_file or '角色总索引'}` 以及工作间顶层 `AGENTS.md` / `CLAUDE.md` / `SOUL.md` 中关于 `{old_name}` 的登记、路径与调度说明。\n"
        f"3. **技能、符号链接与脚本**：检查 `~/.agents/skills/`、`~/.gemini/config/`、自动化脚本、定时任务（launchd/cron）及飞书群路由里是否引用了 `{old_name}` 或原路径 `{src}`。\n"
        f"4. **跨角色与项目引用**：全工作间搜索 `{old_name}` 的引用，修正所有失效路径与角色名指向。\n\n"
        f"请先给出扫描到的受影响清单，再逐项修复并验证没有遗留断链。"
    )

    return {
        "ok": True,
        "old_id": role_id,
        "old_name": old_name,
        "new_id": clean_new,
        "new_name": clean_new,
        "old_path": str(src),
        "new_path": str(dst),
        "real_path": real_path,
        "relink_prompt": relink_prompt,
    }


def _ideas_path() -> Path:
    return data_dir() / "ideas.json"


def _load_ideas() -> list[dict[str, Any]]:
    p = _ideas_path()
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _save_ideas(items: list[dict[str, Any]]) -> None:
    _ideas_path().write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def list_ideas() -> dict[str, Any]:
    items = _load_ideas()
    open_cnt = sum(1 for x in items if x.get("status", "open") == "open")
    return {"ok": True, "ideas": items, "open_count": open_cnt}


def add_idea(content: str, tag: str = "交互") -> dict[str, Any]:
    text = str(content or "").strip()
    if not text:
        return {"ok": False, "error": "想法内容不能为空"}
    items = _load_ideas()
    item = {
        "id": f"idea_{int(datetime.now().timestamp() * 1000)}",
        "content": text,
        "tag": str(tag or "交互").strip()[:12] or "交互",
        "status": "open",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    items.insert(0, item)
    _save_ideas(items)
    open_cnt = sum(1 for x in items if x.get("status", "open") == "open")
    return {"ok": True, "idea": item, "ideas": items, "open_count": open_cnt}


def update_idea(idea_id: str, status: str | None = None, content: str | None = None) -> dict[str, Any]:
    items = _load_ideas()
    found = False
    for it in items:
        if it.get("id") == idea_id:
            if status in ("open", "done"):
                it["status"] = status
            if content is not None and str(content).strip():
                it["content"] = str(content).strip()
            found = True
            break
    if not found:
        return {"ok": False, "error": f"未找到暂存条目：{idea_id}"}
    _save_ideas(items)
    open_cnt = sum(1 for x in items if x.get("status", "open") == "open")
    return {"ok": True, "ideas": items, "open_count": open_cnt}


def delete_idea(idea_id: str) -> dict[str, Any]:
    items = _load_ideas()
    new_items = [it for it in items if it.get("id") != idea_id]
    if len(new_items) == len(items):
        return {"ok": False, "error": f"未找到暂存条目：{idea_id}"}
    _save_ideas(new_items)
    open_cnt = sum(1 for x in new_items if x.get("status", "open") == "open")
    return {"ok": True, "ideas": new_items, "open_count": open_cnt}


def _events_path() -> Path:
    return data_dir() / "events.jsonl"


def record_event(role_id: str, event_type: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Append a lightweight local telemetry event for a role (never written into git repo)."""
    rid = str(role_id or "").strip()
    etype = str(event_type or "").strip()
    if not rid or not etype:
        return {"ok": False, "error": "role_id 和 event_type 不能为空"}
    item = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "role_id": rid,
        "type": etype,
        "meta": meta if isinstance(meta, dict) else {},
    }
    try:
        with _events_path().open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "event": item}


def load_events() -> list[dict[str, Any]]:
    p = _events_path()
    if not p.exists():
        return []
    out: list[dict[str, Any]] = []
    try:
        with p.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        out.append(obj)
                except Exception:
                    continue
    except OSError:
        return []
    return out


def _aliases_path() -> Path:
    return data_dir() / "aliases.json"


def load_aliases() -> dict[str, str]:
    """Return map of old_role_name -> current_role_name."""
    p = _aliases_path()
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if k and v}
    except Exception:
        pass
    return {}


def record_rename_alias(old_name: str, new_name: str) -> None:
    if not old_name or not new_name or old_name == new_name:
        return
    aliases = load_aliases()
    # Update any existing chain pointing to old_name
    for k, v in list(aliases.items()):
        if v == old_name:
            aliases[k] = new_name
    aliases[old_name] = new_name
    aliases.pop(new_name, None)
    try:
        _aliases_path().write_text(json.dumps(aliases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass

