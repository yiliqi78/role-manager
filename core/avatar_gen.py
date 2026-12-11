#!/usr/bin/env python3
"""Role Manager avatar generator (batch, single regenerate, and missing sync).

Uses local `arkcli +gen` (or configured image CLI) with reference-style anchoring,
then crops/resizes/compresses outputs into ~/.role-manager/avatars/<role>.png
(512x512 PNG, <= 200 KB) without modifying any role workspace directories.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

import role_store

BUILTIN_REF_DIR = role_store.REPO_ROOT / "plugin" / "assets" / "avatar-refs"

DEFAULT_STYLE_PROMPT = (
    "日系清透动漫风格半身胸像头像，严格保持参考图的细匀暖黑线条、清透赛璐璐平涂质感、"
    "柔和淡雅阴影与低饱和莫兰迪日常配色；人物居中正对或微侧面向镜头，头顶上方留白约15%，"
    "五官自然耐看、气质贴合职业身份，绝不使用高饱和刺眼色块或复杂油腻厚涂；"
    "极简纯色微纹理纸感背景，画面中没有任何文字、水印、边框或杂乱背景物体。"
)

DEFAULT_AVATAR_CONFIG: dict[str, Any] = {
    "engine": "arkcli",
    "model": "doubao-seedream-5.0-pro",
    "size": "1920x1920",
    "target_px": 512,
    "max_kb": 200,
    "reference_dir": "",
    "default_refs": [],
    "female_refs": [],
    "male_refs": [],
    "style_prompt": DEFAULT_STYLE_PROMPT,
    "profiles": {},
}

_JOB_LOCK = threading.Lock()
_JOB_STATE: dict[str, Any] = {
    "running": False,
    "total": 0,
    "done": 0,
    "current": "",
    "succeeded": [],
    "failed": [],
    "started_at": "",
    "finished_at": "",
}


def avatars_dir() -> Path:
    p = role_store.data_dir() / "avatars"
    p.mkdir(parents=True, exist_ok=True)
    return p


def avatar_config_path() -> Path:
    return role_store.data_dir() / "avatar_profiles.json"


def load_avatar_config() -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_AVATAR_CONFIG))
    p = avatar_config_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
                if not isinstance(cfg.get("profiles"), dict):
                    cfg["profiles"] = {}
        except Exception:
            pass
    return cfg


def save_avatar_config(cfg: dict[str, Any]) -> Path:
    p = avatar_config_path()
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def avatar_file_path(role_name: str) -> Path:
    return avatars_dir() / f"{role_name}.png"


def has_avatar(role_name: str, real_dir: Path | None = None) -> bool:
    for ext in (".png", ".webp", ".jpg", ".jpeg"):
        if real_dir and (real_dir / f"avatar{ext}").is_file():
            return True
        if (avatars_dir() / f"{role_name}{ext}").is_file():
            return True
    return False


def _find_arkcli() -> str:
    found = shutil.which("arkcli")
    if found:
        return found
    home = Path.home()
    candidates = [
        home / ".npm-global/bin/arkcli",
        home / ".local/bin/arkcli",
        Path("/opt/homebrew/bin/arkcli"),
        Path("/usr/local/bin/arkcli"),
    ]
    for c in candidates:
        if c.exists() and os.access(c, os.X_OK):
            return str(c)
    return ""


def _resolve_ref_paths(cfg: dict[str, Any], profile: dict[str, Any]) -> list[Path]:
    ref_dir_raw = str(cfg.get("reference_dir") or "").strip()
    ref_dir = Path(ref_dir_raw).expanduser() if ref_dir_raw else None

    names: list[str] = []
    if isinstance(profile.get("refs"), list) and profile["refs"]:
        names = [str(x) for x in profile["refs"]]
    else:
        gender = str(profile.get("gender") or "").lower()
        if gender in ("female", "f", "女") and cfg.get("female_refs"):
            names = [str(x) for x in cfg["female_refs"]]
        elif gender in ("male", "m", "男") and cfg.get("male_refs"):
            names = [str(x) for x in cfg["male_refs"]]
        elif cfg.get("default_refs"):
            names = [str(x) for x in cfg["default_refs"]]

    paths: list[Path] = []
    for item in names:
        p = Path(item).expanduser()
        if not p.is_absolute() and ref_dir:
            p = ref_dir / item
        if p.exists() and p.is_file():
            paths.append(p)

    # Fallback 1: pick up to 2 png/jpg from configured reference_dir
    if not paths and ref_dir and ref_dir.is_dir():
        for fp in sorted(ref_dir.iterdir()):
            if fp.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and fp.is_file():
                paths.append(fp)
                if len(paths) >= 2:
                    break

    # Fallback 2: built-in plugin style references (works out of the box with zero config)
    if not paths and BUILTIN_REF_DIR.is_dir():
        gender = str(profile.get("gender") or "").lower()
        preferred: list[Path] = []
        if gender in ("female", "f", "女"):
            preferred = [BUILTIN_REF_DIR / "ref_female.png", BUILTIN_REF_DIR / "ref_male.png"]
        elif gender in ("male", "m", "男"):
            preferred = [BUILTIN_REF_DIR / "ref_male.png", BUILTIN_REF_DIR / "ref_female.png"]
        else:
            preferred = [BUILTIN_REF_DIR / "ref_female.png", BUILTIN_REF_DIR / "ref_male.png"]
        for fp in preferred:
            if fp.exists() and fp.is_file():
                paths.append(fp)
        if not paths:
            for fp in sorted(BUILTIN_REF_DIR.iterdir()):
                if fp.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and fp.is_file():
                    paths.append(fp)
                    if len(paths) >= 2:
                        break
    return paths[:3]


def _file_to_data_uri(fp: Path) -> str:
    try:
        raw = fp.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except Exception:
        return ""


def _extract_role_context(role: dict[str, Any]) -> str:
    real_dir = Path(str(role.get("real_path") or ""))
    snippets: list[str] = []
    summary = str(role.get("summary") or "").strip()
    if summary:
        snippets.append(f"职责简介：{summary}")
    for fn in ("SOUL.md", "identity.md"):
        fp = real_dir / fn
        if fp.exists() and fp.is_file():
            try:
                lines = [
                    ln.strip()
                    for ln in fp.read_text(encoding="utf-8", errors="replace").splitlines()
                    if ln.strip() and not ln.strip().startswith("#") and not ln.strip().startswith("|")
                ]
                if lines:
                    snippets.append(" ".join(lines[:4])[:220])
            except Exception:
                pass
    return "；".join(snippets)[:360]


def build_prompt(role: dict[str, Any], cfg: dict[str, Any], extra_prompt: str = "") -> tuple[str, list[Path]]:
    name = str(role.get("name") or "")
    profiles = cfg.get("profiles") or {}
    profile = profiles.get(name) if isinstance(profiles.get(name), dict) else {}
    refs = _resolve_ref_paths(cfg, profile)
    style = str(cfg.get("style_prompt") or DEFAULT_STYLE_PROMPT).strip()

    if profile:
        parts: list[str] = [style]
        subject = str(profile.get("subject") or "").strip()
        outfit = str(profile.get("outfit") or "").strip()
        bg = str(profile.get("background") or "").strip()
        if subject:
            parts.append(f"人物形象：{subject}。")
        if outfit:
            parts.append(f"服饰与配饰：{outfit}。")
        if bg:
            parts.append(f"背景：{bg}。")
        prompt = " ".join(parts)
    else:
        ctx = _extract_role_context(role)
        prompt = (
            f"{style} 为名为「{name}」的专家角色设计专属人物头像。"
            f"{ctx} 请根据该角色的职业气质设计自然贴切的发型、神态、低饱和日常服饰和1件克制的职业小配饰，"
            "背景使用极浅暖米白或极浅冷雾灰纯色微纹理背景。"
        )

    extra = str(extra_prompt or "").strip()
    if extra:
        prompt = f"{prompt} 额外调整要求：{extra}。"
    return prompt, refs


def compress_to_avatar(src_path: Path, dst_path: Path, target_px: int = 512, max_kb: int = 200) -> dict[str, Any]:
    """Center-crop to square, resize to target_px, and save as optimized PNG <= max_kb."""
    from PIL import Image

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    max_bytes = max_kb * 1024

    with Image.open(src_path) as im:
        im = im.convert("RGB")
        w, h = im.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        im = im.crop((left, top, left + side, top + side))
        im = im.resize((target_px, target_px), Image.Resampling.LANCZOS)

        tmp_out = dst_path.with_suffix(".tmp.png")
        # 1) Try full-color optimized PNG first
        im.save(tmp_out, format="PNG", optimize=True, compress_level=9)
        if tmp_out.stat().st_size <= max_bytes:
            tmp_out.replace(dst_path)
            return {
                "path": str(dst_path),
                "width": target_px,
                "height": target_px,
                "bytes": dst_path.stat().st_size,
                "mode": "RGB",
            }

        # 2) Quantize to 256 / 192 / 128 palette PNG (ideal for clean cel-shaded anime)
        for colors in (256, 192, 128):
            q = im.quantize(colors=colors, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
            q.save(tmp_out, format="PNG", optimize=True, compress_level=9)
            if tmp_out.stat().st_size <= max_bytes:
                tmp_out.replace(dst_path)
                return {
                    "path": str(dst_path),
                    "width": target_px,
                    "height": target_px,
                    "bytes": dst_path.stat().st_size,
                    "mode": f"P({colors})",
                }

        # 3) Fallback resize slightly if still over budget
        for px in (384, 256):
            small = im.resize((px, px), Image.Resampling.LANCZOS)
            q = small.quantize(colors=192, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
            q.save(tmp_out, format="PNG", optimize=True, compress_level=9)
            if tmp_out.stat().st_size <= max_bytes:
                tmp_out.replace(dst_path)
                return {
                    "path": str(dst_path),
                    "width": px,
                    "height": px,
                    "bytes": dst_path.stat().st_size,
                    "mode": f"P(192)@{px}",
                }

        tmp_out.replace(dst_path)
        return {
            "path": str(dst_path),
            "width": target_px,
            "height": target_px,
            "bytes": dst_path.stat().st_size,
            "mode": "fallback",
        }


def _run_arkcli_gen(prompt: str, refs: list[Path], cfg: dict[str, Any], out_dir: Path) -> Path:
    arkcli = _find_arkcli()
    if not arkcli:
        raise RuntimeError("未找到 arkcli 命令，请确认已安装并登录火山方舟 arkcli")

    model = str(cfg.get("model") or "doubao-seedream-5.0-pro")
    size = str(cfg.get("size") or "1920x1920")

    cmd = [
        arkcli,
        "+gen",
        "--modality",
        "image",
        "--model",
        model,
        "--size",
        size,
        "--output-format",
        "png",
        "--watermark=false",
        "--inline-local",
        "--no-gallery",
        "--save-to",
        str(out_dir),
        "--format",
        "json",
    ]
    for r in refs:
        cmd.extend(["--input", f"@{r}"])
    cmd.append(prompt)

    env = os.environ.copy()
    env.update(
        {
            "ARKCLI_NO_UPDATE_NOTIFIER": "1",
            "ARKCLI_NO_TUI": "1",
            "ARKCLI_NO_GALLERY": "1",
            "ARKCLI_CALLER_TYPE": "ai_agent",
            "ARKCLI_CALLER_NAME": "role-manager",
            "ARKCLI_SKILL_NAME": "arkcli-gen",
        }
    )

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"arkcli 生图失败（exit {proc.returncode}）：{err_msg[:400]}")

    local_path = ""
    stdout = (proc.stdout or "").strip()
    if stdout:
        idx = stdout.find("{")
        if idx >= 0:
            try:
                data = json.loads(stdout[idx:])
                local_path = str(data.get("local_path") or "")
                if not local_path and isinstance(data.get("local_paths"), list) and data["local_paths"]:
                    local_path = str(data["local_paths"][0])
            except Exception:
                pass

    if local_path and Path(local_path).is_file():
        return Path(local_path)

    # Fallback: find generated image in out_dir
    imgs = sorted(
        (p for p in out_dir.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")),
        key=lambda x: x.stat().st_mtime,
        reverse=True,
    )
    if imgs:
        return imgs[0]
    raise RuntimeError(f"生图命令已返回，但未找到本地输出文件：{stdout[:240]}")


def generate_role_avatar(
    role_name: str,
    extra_prompt: str = "",
    force: bool = True,
) -> dict[str, Any]:
    """Generate (or regenerate) a single role's avatar and save to ~/.role-manager/avatars/<role>.png."""
    detail = role_store.get_role_detail(role_name)
    if not detail.get("ok"):
        return {"ok": False, "error": detail.get("error") or f"未找到角色：{role_name}"}

    role = detail["role"]
    real_dir = Path(str(role.get("real_path") or ""))
    dst = avatar_file_path(role["name"])

    if not force and has_avatar(role["name"], real_dir):
        return {
            "ok": True,
            "skipped": True,
            "name": role["name"],
            "path": str(dst),
        }

    cfg = load_avatar_config()
    prompt, refs = build_prompt(role, cfg, extra_prompt=extra_prompt)
    target_px = int(cfg.get("target_px") or 512)
    max_kb = int(cfg.get("max_kb") or 200)

    with tempfile.TemporaryDirectory(prefix="rm-avatar-") as tmp:
        raw_img = _run_arkcli_gen(prompt, refs, cfg, Path(tmp))
        meta = compress_to_avatar(raw_img, dst, target_px=target_px, max_kb=max_kb)

    return {
        "ok": True,
        "skipped": False,
        "name": role["name"],
        "path": meta["path"],
        "width": meta["width"],
        "height": meta["height"],
        "bytes": meta["bytes"],
        "kb": round(meta["bytes"] / 1024, 1),
        "mode": meta["mode"],
        "refs": [r.name for r in refs],
        "avatar_data": _file_to_data_uri(dst),
    }


def generate_preview_avatar(
    name: str,
    summary: str = "",
    scenarios: str = "",
    values: str = "",
    extra_prompt: str = "",
) -> dict[str, Any]:
    """Generate an avatar during manual role creation (before or after role folder exists)."""
    clean_name = re.sub(r'[\\/:*?"<>|]+', "", str(name or "").strip())
    if not clean_name:
        return {"ok": False, "error": "请先填写角色名称，再点击生成头像"}

    # If the role already exists on disk, reuse full role context
    detail = role_store.get_role_detail(clean_name)
    if detail.get("ok"):
        return generate_role_avatar(clean_name, extra_prompt=extra_prompt, force=True)

    cfg = load_avatar_config()
    style = str(cfg.get("style_prompt") or DEFAULT_STYLE_PROMPT).strip()
    refs = _resolve_ref_paths(cfg, {})

    hints: list[str] = [f"角色名称：「{clean_name}」"]
    if str(summary or "").strip():
        hints.append(f"一句话职责：{str(summary).strip()[:160]}")
    if str(scenarios or "").strip():
        hints.append(f"典型场景：{str(scenarios).strip()[:140]}")
    if str(values or "").strip():
        hints.append(f"气质与价值排序：{str(values).strip()[:120]}")

    prompt = (
        f"{style} 请为即将创建的新专家角色设计专属人物头像。"
        f"{'；'.join(hints)}。"
        "请根据角色名称与职责设计自然贴切的年龄感、发型、神态、低饱和日常服饰以及1件克制的职业点睛配饰，"
        "背景采用极浅暖米白或极浅雾灰纯色微纸感背景。"
    )
    extra = str(extra_prompt or "").strip()
    if extra:
        prompt = f"{prompt} 用户补充的外观要求：{extra}。"

    dst = avatar_file_path(clean_name)
    target_px = int(cfg.get("target_px") or 512)
    max_kb = int(cfg.get("max_kb") or 200)

    with tempfile.TemporaryDirectory(prefix="rm-avatar-") as tmp:
        raw_img = _run_arkcli_gen(prompt, refs, cfg, Path(tmp))
        meta = compress_to_avatar(raw_img, dst, target_px=target_px, max_kb=max_kb)

    return {
        "ok": True,
        "skipped": False,
        "name": clean_name,
        "path": meta["path"],
        "width": meta["width"],
        "height": meta["height"],
        "bytes": meta["bytes"],
        "kb": round(meta["bytes"] / 1024, 1),
        "mode": meta["mode"],
        "refs": [r.name for r in refs],
        "avatar_data": _file_to_data_uri(dst),
    }


def list_missing_avatars() -> list[dict[str, Any]]:
    data = role_store.list_roles()
    missing: list[dict[str, Any]] = []
    for r in data.get("roles") or []:
        if not has_avatar(r["name"], Path(str(r.get("real_path") or ""))):
            missing.append(r)
    return missing


def get_job_status() -> dict[str, Any]:
    with _JOB_LOCK:
        st = dict(_JOB_STATE)
        st["succeeded"] = list(_JOB_STATE["succeeded"])
        st["failed"] = list(_JOB_STATE["failed"])
    missing = [r["name"] for r in list_missing_avatars()]
    st["missing"] = missing
    st["missing_count"] = len(missing)
    return {"ok": True, "status": st}


def batch_generate_avatars(
    only_missing: bool = True,
    role_names: list[str] | None = None,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    workers: int = 3,
) -> dict[str, Any]:
    """Generate avatars for missing or selected active roles (supports concurrent workers)."""
    data = role_store.list_roles()
    active_roles = data.get("roles") or []
    targets: list[dict[str, Any]] = []
    for r in active_roles:
        if role_names is not None and r["name"] not in role_names:
            continue
        if only_missing and has_avatar(r["name"], Path(str(r.get("real_path") or ""))):
            continue
        targets.append(r)

    with _JOB_LOCK:
        _JOB_STATE.update(
            {
                "running": True,
                "total": len(targets),
                "done": 0,
                "current": "",
                "succeeded": [],
                "failed": [],
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": "",
            }
        )

    results: list[dict[str, Any]] = []
    max_w = max(1, min(workers, len(targets) or 1))

    def _run_one(role_obj: dict[str, Any]) -> dict[str, Any]:
        name = role_obj["name"]
        with _JOB_LOCK:
            _JOB_STATE["current"] = name
        try:
            return generate_role_avatar(name, force=not only_missing)
        except Exception as exc:
            return {"ok": False, "name": name, "error": str(exc)}

    try:
        with ThreadPoolExecutor(max_workers=max_w) as pool:
            futs = [pool.submit(_run_one, r) for r in targets]
            for fut in as_completed(futs):
                res = fut.result()
                results.append(res)
                with _JOB_LOCK:
                    _JOB_STATE["done"] += 1
                    if res.get("ok"):
                        _JOB_STATE["succeeded"].append(res["name"])
                    else:
                        _JOB_STATE["failed"].append({"name": res.get("name", ""), "error": res.get("error", "未知错误")})
                if on_progress:
                    on_progress(get_job_status()["status"])
    finally:
        with _JOB_LOCK:
            _JOB_STATE["running"] = False
            _JOB_STATE["current"] = ""
            _JOB_STATE["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        if on_progress:
            on_progress(get_job_status()["status"])

    return {
        "ok": True,
        "total": len(targets),
        "results": results,
        "status": get_job_status()["status"],
    }


def start_sync_job_async(
    only_missing: bool = True,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    with _JOB_LOCK:
        if _JOB_STATE["running"]:
            return {"ok": True, "already_running": True, "status": dict(_JOB_STATE)}

    targets = list_missing_avatars() if only_missing else (role_store.list_roles().get("roles") or [])
    if not targets:
        return {"ok": True, "started": False, "total": 0, "message": "所有现役角色都已有头像"}

    t = threading.Thread(
        target=batch_generate_avatars,
        kwargs={"only_missing": only_missing, "on_progress": on_progress},
        daemon=True,
    )
    t.start()
    return {
        "ok": True,
        "started": True,
        "total": len(targets),
        "targets": [r["name"] for r in targets],
    }
