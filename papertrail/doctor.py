"""Read-only diagnostics for a PaperTrail installation and its selected library."""

import os
import shutil
import sqlite3
from pathlib import Path

import harnesses
from library import library


def diagnose(database):
    database = Path(database).expanduser().resolve()
    lines = [f"目标文献库  {database}"]
    connections = {}
    usable = False
    if not database.is_file():
        lines.append("找不到数据库文件，请核对 --database 路径或运行安装器。")
    else:
        try:
            with library(database, readonly=True) as db:
                tables = {
                    row[0]
                    for row in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                usable = {"papers", "notes", "identifiers"} <= tables
                if usable:
                    writable = all(
                        os.access(path, os.W_OK) for path in (database, database.parent)
                    )
                    lines.append(
                        "数据库可读 · "
                        + ("文件和目录有写权限" if writable else "缺少文件或目录写权限")
                    )
                    connections = harnesses.connections(db)
                elif "events" in tables:
                    lines.append("检测到旧探针库，请运行安装器升级。")
                else:
                    lines.append("数据库缺少 PaperTrail 文献表，请核对所选文件。")
        except (OSError, ValueError, sqlite3.Error) as exc:
            lines.append(f"无法读取文献库 · {exc}")
            usable = False

    skill = Path.home() / ".agents/skills/papertrail/SKILL.md"
    lines.append(
        f"安装器 Skill 路径  {skill} · "
        + (
            "可读"
            if skill.is_file() and os.access(skill, os.R_OK)
            else "未找到可读文件，请检查 Skill 安装位置"
        )
    )
    for name in ("pdfinfo", "pdftotext"):
        lines.append(
            f"{name}  " + (shutil.which(name) or "未找到，请安装 Poppler 并检查 PATH")
        )

    for platform in dict.fromkeys(("codex", "dsh", *connections)):
        lines.append(f"\n{platform}")
        if platform in ("codex", "dsh"):
            path, config_status = harnesses.configuration(platform, database)
            lines.append(f"  MCP 配置  {config_status}（{path}）")
        status = connections.get(platform, {})
        lines.append(
            "  最近 MCP 调用  "
            + (status.get("last_connected_at") or "本库暂无成功调用记录")
        )
        recent = status.get("last_automatic_at")
        if not recent and status.get("automatic_verified_at"):
            recent = "旧版仅记录首次验证 · " + status["automatic_verified_at"]
        lines.append("  最近自动写入  " + (recent or "本库暂无自动写入记录"))
    return "\n".join(lines), usable
