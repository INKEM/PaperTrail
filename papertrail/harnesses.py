"""Per-library connection and automatic capture evidence for MCP hosts."""

import os
import re
from pathlib import Path

import tomllib

SCHEMA = """
CREATE TABLE IF NOT EXISTS mcp_harnesses(
 platform TEXT PRIMARY KEY, last_connected_at TEXT NOT NULL, automatic_verified_at TEXT);
CREATE TABLE IF NOT EXISTS mcp_automatic_writes(
 platform TEXT PRIMARY KEY, last_automatic_at TEXT NOT NULL);
"""


def platform_id(value):
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?", value):
        raise ValueError("Use 1 to 64 lowercase letters, digits, or internal hyphens")
    return value


def observe(db, platform, *, automatic=False):
    db.execute(
        """INSERT INTO mcp_harnesses VALUES(
           ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'),
           CASE WHEN ? THEN strftime('%Y-%m-%dT%H:%M:%fZ','now') END)
           ON CONFLICT(platform) DO UPDATE SET
               last_connected_at=max(mcp_harnesses.last_connected_at,excluded.last_connected_at),
               automatic_verified_at=coalesce(mcp_harnesses.automatic_verified_at,excluded.automatic_verified_at)""",
        (platform, automatic),
    )
    if automatic:
        db.execute(
            """INSERT INTO mcp_automatic_writes VALUES(?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))
               ON CONFLICT(platform) DO UPDATE SET last_automatic_at=max(last_automatic_at,excluded.last_automatic_at)""",
            (platform,),
        )


def connections(db):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='mcp_harnesses'"
    ).fetchone():
        return {}
    recent = {}
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='mcp_automatic_writes'"
    ).fetchone():
        recent = dict(
            db.execute("SELECT platform,last_automatic_at FROM mcp_automatic_writes")
        )
    return {
        row["platform"]: dict(row) | {"last_automatic_at": recent.get(row["platform"])}
        for row in db.execute("SELECT * FROM mcp_harnesses ORDER BY platform")
    }


def configuration(platform, database):
    """Read the built-in host's configured target without starting the host."""
    if platform == "codex":
        path = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    else:
        path = (
            Path(os.getenv("DSH_HOME") or Path.home() / ".dsh")
            / "profiles/web/cordis.patch.yml"
        )
    try:
        content = path.read_text(encoding="utf-8")
        if platform == "codex":
            config = tomllib.loads(content).get("mcp_servers", {}).get("papertrail")
        else:
            try:
                import yaml
            except ImportError:
                return path, "检查 dsh 配置需要 PyYAML"
            try:
                entries = yaml.safe_load(content) or []
            except yaml.YAMLError:
                return path, "无法解析 dsh 配置"
            config = next(
                (
                    item["config"]
                    for entry in entries
                    for item in entry.get("insert", [])
                    if item.get("id") == "papertrail-mcp"
                ),
                None,
            )
        if config is None:
            return path, "配置中尚未登记 PaperTrail"
        if config.get("enabled") is False:
            return path, "PaperTrail MCP 已禁用"
        args = config["args"]
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            raise ValueError
        follows_main = "--main-library" in args
        if follows_main:
            from library import default_database

            target = str(default_database().resolve())
        else:
            target = next(
                (
                    arg.partition("=")[2]
                    for arg in args
                    if arg.startswith("--database=")
                ),
                None,
            )
            if target is None:
                target = args[args.index("--database") + 1]
            if not target or not Path(target).is_absolute():
                return path, "请在 MCP 配置中指定数据库的绝对路径"
        if Path(target).resolve() != Path(database).resolve():
            return path, f"配置指向其他库 · {target}"
        if "record" in config.get("disabled_tools", []) or (
            "enabled_tools" in config and "record" not in config["enabled_tools"]
        ):
            return path, "配置指向本库，但 record 工具未启用"
        return path, "配置指向本库 · 主库" if follows_main else "配置指向本库"
    except FileNotFoundError:
        return path, "未检测到接入配置"
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return path, "无法读取接入配置，请检查格式与 --database 参数"
