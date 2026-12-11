#!/usr/bin/env python3
"""CLI entrypoint for Role Manager (daemon, launchd, list, inspect, wish, open-ui)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
import webbrowser
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CORE_DIR))

import avatar_gen
import role_api
import role_insights
import role_store

PLIST_LABEL = "com.rolemanager.daemon"


def _local_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def cmd_init_config(args: argparse.Namespace) -> None:
    p = role_store.init_config(
        agents_dir=args.agents_dir or "",
        registry_file=args.registry or "",
        archive_dir=args.archive_dir or "",
    )
    print(f"配置已保存：{p}")


def cmd_daemon(args: argparse.Namespace) -> None:
    cfg = role_store.load_config()
    port = int(args.port or cfg.get("server", {}).get("port") or 18767)
    role_api.serve(port=port, fixed_token=args.token or "", sandbox=False)


def cmd_install_launchd(_args: argparse.Namespace) -> None:
    role_store.init_config()
    plist_dir = Path.home() / "Library/LaunchAgents"
    plist_dir.mkdir(parents=True, exist_ok=True)
    plist_path = plist_dir / f"{PLIST_LABEL}.plist"
    log_out = role_store.data_dir() / "daemon.log"
    log_err = role_store.data_dir() / "daemon.err.log"
    py = sys.executable
    script = str(CORE_DIR / "role_manager.py")
    plist_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{PLIST_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{py}</string>
    <string>{script}</string>
    <string>daemon</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>{log_out}</string>
  <key>StandardErrorPath</key>
  <string>{log_err}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:{Path.home()}/.local/bin</string>
  </dict>
</dict>
</plist>
"""
    plist_path.write_text(plist_xml, encoding="utf-8")
    uid = os.getuid()
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{PLIST_LABEL}"], stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)], check=True)
    print(f"已安装并启动后台服务：{PLIST_LABEL}")
    print(f"plist：{plist_path}")
    print(f"日志：{log_out}")


def cmd_uninstall_launchd(_args: argparse.Namespace) -> None:
    plist_path = Path.home() / "Library/LaunchAgents" / f"{PLIST_LABEL}.plist"
    uid = os.getuid()
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{PLIST_LABEL}"], stderr=subprocess.DEVNULL)
    if plist_path.exists():
        plist_path.unlink()
    print(f"已卸载后台服务：{PLIST_LABEL}")


def cmd_status(_args: argparse.Namespace) -> None:
    cfg_p = role_store.config_path()
    api_p = role_store.api_info_path()
    data = role_store.list_roles()
    c = data["counts"]
    print(f"配置文件：{cfg_p} ({'已存在' if cfg_p.exists() else '未初始化'})")
    print(f"角色目录：{data['agents_dir'] or '（未配置）'}")
    print(
        f"角色概览：现役 {c['active']} 个（原生 {c['native']} / 项目 {c.get('project', 0)} / 外部 {c.get('external', c['symlink'] + c['shell'])}），已归档 {c['archived']} 个，待关注 {c['warnings']} 个"
    )
    if api_p.exists():
        info = json.loads(api_p.read_text(encoding="utf-8"))
        url = f"http://127.0.0.1:{info['port']}/api/health"
        try:
            req = urllib.request.Request(url, headers={"X-Role-Token": info["token"]})
            with _local_opener().open(req, timeout=3) as r:
                json.loads(r.read().decode("utf-8"))
            print(f"本地 API：正常 (http://127.0.0.1:{info['port']}, pid={info.get('pid')})")
        except Exception as e:
            print(f"本地 API：未响应 ({e})")
    else:
        print("本地 API：未运行（可运行 role-manager install-launchd 启动）")


def cmd_list(args: argparse.Namespace) -> None:
    data = role_store.list_roles()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    for r in data["roles"]:
        warn = f" [! {'; '.join(r['warnings'])}]" if r["warnings"] else ""
        trig = " ".join(r["triggers"][:2])
        print(f"- {r['name']} [{r['kind_label']}] {trig} — {r['summary']}{warn}")


def cmd_inspect(args: argparse.Namespace) -> None:
    res = role_store.get_role_detail(args.name)
    if not res.get("ok"):
        print(res.get("error"), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(res["role"], ensure_ascii=False, indent=2))


def cmd_wish(args: argparse.Namespace) -> None:
    sev = "severe" if args.severe else "normal"
    res = role_store.append_wish(args.name, args.content, severity=sev)
    if not res.get("ok"):
        print(res.get("error"), file=sys.stderr)
        sys.exit(1)
    print(f"已写入 {args.name}/WISH.md（未关闭条目：{res['wish']['open']}）")


def cmd_insights(args: argparse.Namespace) -> None:
    report = role_insights.compute_insights(days=args.days, force_refresh=args.refresh)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    s = report["summary"]
    win = f"近 {report['window_days']} 天" if report["window_days"] else "全部历史"
    print(
        f"角色洞察（{win}，耗时 {report['scan_ms']} ms）："
        f"现役 {s['active_roles']} 个 / 活跃 {s['used_roles']} 个 / 未调用 {s['idle_roles']} 个 / 总调用 {s['total_calls']} 次"
    )
    sc = report["sources"]["scanned"]
    mc = report["sources"]["matched"]
    print(
        f"日志来源：AGY {mc['antigravity']}/{sc['antigravity']} · Claude {mc['claude']}/{sc['claude']} · "
        f"Codex {mc['codex']}/{sc['codex']} · 面板 {mc['role_manager']}（过滤批量会话 {report['sources']['filtered_bulk_sessions']} 场）"
    )
    for r in report["roles"]:
        tags = f" [{', '.join(t['label'] for t in r['status_tags'])}]" if r["status_tags"] else ""
        print(
            f"- {r['name']}：{r['calls_window']} 次（历史 {r['calls_total']}）| "
            f"均 {r['avg_turns']} 轮 · {role_insights._fmt_tokens(r['avg_tokens'])} tok · "
            f"缓存 {r['cache_hit_rate']}% · 报错 {r['tool_error_rate']}%{tags}"
        )


def cmd_open_ui(_args: argparse.Namespace) -> None:
    api_p = role_store.api_info_path()
    if not api_p.exists():
        print("后台服务尚未运行，请先执行 role-manager install-launchd", file=sys.stderr)
        sys.exit(1)
    info = json.loads(api_p.read_text(encoding="utf-8"))
    url = f"http://127.0.0.1:{info['port']}/?token={info['token']}"
    print(f"打开独立网页端：{url}")
    webbrowser.open(url)


def cmd_avatar(args: argparse.Namespace) -> None:
    act = args.avatar_cmd
    if act == "status":
        st = avatar_gen.get_job_status()["status"]
        print(f"头像目录：{avatar_gen.avatars_dir()}")
        print(f"配置文件：{avatar_gen.avatar_config_path()}")
        print(f"缺失头像：{st['missing_count']} 个" + (f"（{'、'.join(st['missing'])}）" if st["missing"] else ""))
        return

    if act == "gen":
        res = avatar_gen.generate_role_avatar(
            args.name,
            extra_prompt=args.prompt or "",
            force=True if (args.force or args.prompt) else False,
        )
        if not res.get("ok"):
            print(res.get("error"), file=sys.stderr)
            sys.exit(1)
        if res.get("skipped"):
            print(f"已存在头像，跳过：{res['name']}（加 --force 可强制重生成）")
        else:
            print(f"已生成：{res['name']} -> {res['path']} ({res['width']}x{res['height']}, {res['kb']} KB)")
        return

    if act in ("sync", "batch"):
        only_missing = (act == "sync") or (not args.force)
        def _log(st: dict) -> None:
            if st.get("current"):
                print(f"[{st['done'] + 1}/{st['total']}] 正在生成：{st['current']} ...", flush=True)
        res = avatar_gen.batch_generate_avatars(only_missing=only_missing, on_progress=_log)
        for item in res["results"]:
            if item.get("ok"):
                print(f"  ✓ {item['name']} -> {item['kb']} KB ({item['width']}x{item['height']})")
            else:
                print(f"  ✗ {item['name']}：{item.get('error')}", file=sys.stderr)
        print(f"完成：成功 {len(res['status']['succeeded'])} / 总计 {res['total']}，失败 {len(res['status']['failed'])}")
        return


def main() -> None:
    parser = argparse.ArgumentParser(prog="role-manager", description="角色管理 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-config", help="初始化或更新配置")
    p_init.add_argument("--agents-dir", default="", help="角色根目录（如 06_Agents）")
    p_init.add_argument("--registry", default="", help="角色登记表路径（如 _agent.md）")
    p_init.add_argument("--archive-dir", default="", help="角色归档目录")
    p_init.set_defaults(func=cmd_init_config)

    p_d = sub.add_parser("daemon", help="前台运行本地 HTTP API")
    p_d.add_argument("--port", type=int, default=0)
    p_d.add_argument("--token", default="")
    p_d.set_defaults(func=cmd_daemon)

    p_il = sub.add_parser("install-launchd", help="安装并启动 macOS LaunchAgent")
    p_il.set_defaults(func=cmd_install_launchd)

    p_ul = sub.add_parser("uninstall-launchd", help="卸载 macOS LaunchAgent")
    p_ul.set_defaults(func=cmd_uninstall_launchd)

    p_st = sub.add_parser("status", help="查看服务与角色概览")
    p_st.set_defaults(func=cmd_status)

    p_ls = sub.add_parser("list", help="列出当前全部现役角色")
    p_ls.add_argument("--json", action="store_true")
    p_ls.set_defaults(func=cmd_list)

    p_in = sub.add_parser("inspect", help="查看单个角色详情")
    p_in.add_argument("name")
    p_in.set_defaults(func=cmd_inspect)

    p_w = sub.add_parser("wish", help="向角色意见本 WISH.md 追加反馈")
    p_w.add_argument("name")
    p_w.add_argument("content")
    p_w.add_argument("--severe", action="store_true", help="标为严重错误（直通修改）")
    p_w.set_defaults(func=cmd_wish)

    p_ui = sub.add_parser("open-ui", help="在浏览器中打开独立网页端")
    p_ui.set_defaults(func=cmd_open_ui)

    p_ins = sub.add_parser("insights", help="统计三端角色调用频次与性能洞察")
    p_ins.add_argument("--days", type=int, default=30, choices=[0, 7, 30, 90], help="统计窗口天数（0 表示全部历史）")
    p_ins.add_argument("--refresh", action="store_true", help="忽略缓存全量重扫")
    p_ins.add_argument("--json", action="store_true")
    p_ins.set_defaults(func=cmd_insights)

    p_av = sub.add_parser("avatar", help="批量或单张生成角色头像")
    av_sub = p_av.add_subparsers(dest="avatar_cmd", required=True)

    p_av_st = av_sub.add_parser("status", help="查看头像目录与缺失清单")
    p_av_st.set_defaults(func=cmd_avatar)

    p_av_gen = av_sub.add_parser("gen", help="生成或重生成单个角色头像")
    p_av_gen.add_argument("name", help="角色名")
    p_av_gen.add_argument("--prompt", default="", help="可选微调提示词，如：去掉眼镜、换短发")
    p_av_gen.add_argument("--force", action="store_true", help="即使已有头像也强制重生成")
    p_av_gen.set_defaults(func=cmd_avatar)

    p_av_sync = av_sub.add_parser("sync", help="仅为缺少头像的现役角色补生成")
    p_av_sync.set_defaults(func=cmd_avatar)

    p_av_batch = av_sub.add_parser("batch", help="批量生成全部现役角色头像")
    p_av_batch.add_argument("--force", action="store_true", help="覆盖重画所有现役角色头像")
    p_av_batch.set_defaults(func=cmd_avatar)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
