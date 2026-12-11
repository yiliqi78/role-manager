#!/usr/bin/env python3
"""Run Role Manager in an isolated temporary sandbox with sample roles (never touches user data)."""

from __future__ import annotations

import os
import sys
import tempfile
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core"))


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="role-manager-sandbox-") as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "data"
        agents_dir = tmp_path / "06_Agents"
        archive_dir = tmp_path / "05_Archive"
        mech_dir = agents_dir / "_机制"
        mech_dir.mkdir(parents=True)
        archive_dir.mkdir(parents=True)

        registry = mech_dir / "_agent.md"
        registry.write_text(
            "# Agents\n\n## Agent 注册\n\n| Agent | 形态 / 位置 | 职责 |\n|---|---|---|\n\n"
            "## 调度\n\n| 符号 | 动作 |\n|---|---|\n",
            encoding="utf-8",
        )

        os.environ["ROLE_MANAGER_DATA_DIR"] = str(data_dir)
        import role_api
        import role_store

        role_store.init_config(
            agents_dir=str(agents_dir),
            registry_file=str(registry),
            archive_dir=str(archive_dir),
        )

        # Seed 2 sample roles
        role_store.create_role(
            {
                "kind": "native",
                "name": "写作教练",
                "triggers": "@@写作教练, @@改稿",
                "summary": "帮人把长文改得更直白，删掉空泛套话和长标题",
                "scenarios": "发来一篇准备对外发的公众号草稿，逐段检查逻辑断层并改顺句子",
                "lifecycle": "personal_long",
                "values": "1. 留住作者原本口气优先于文采华丽。\n2. 不确定的事实直接标出来问作者。",
                "examples": "原文：本文旨在深入探讨跨部门协同中的效率瓶颈。\n改后：这篇写清楚研发和运营为什么老对不上口。",
                "addons": {"memory": True, "wish": True, "slots_skills": True},
                "register_to_index": True,
            }
        )
        role_store.create_role(
            {
                "kind": "shell",
                "name": "视频剪辑外壳",
                "triggers": "@@视频剪辑",
                "summary": "接入开源视频工作流，按本地目录和命名规则输出成片",
                "repo_url": "https://github.com/example/video-workflow",
                "register_to_index": True,
            }
        )

        port = 18797
        token = "sandbox"
        url = f"http://127.0.0.1:{port}/?token={token}"
        print(f"沙盒模式已启动（不碰本机真实数据）：{url}")
        webbrowser.open(url)
        role_api.serve(port=port, fixed_token=token, sandbox=True)


if __name__ == "__main__":
    main()
