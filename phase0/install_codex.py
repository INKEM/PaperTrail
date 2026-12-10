"""Install the PaperTrail probe for new local Codex sessions on Linux."""

import json
import os
from pathlib import Path
import tempfile
import tomllib


PHASE = Path(__file__).resolve().parent
START = "<!-- papertrail-probe:start -->"
END = "<!-- papertrail-probe:end -->"


def replace_text(path, previous, updated):
    if previous == updated:
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        replacement = Path(temporary.name)
        temporary.write(updated)
    try:
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        if current != previous:
            raise SystemExit(f"{path} changed while preparing the installation. Run the installer again.")
        if path.exists():
            replacement.chmod(path.stat().st_mode & 0o777)
        replacement.replace(path)
    finally:
        replacement.unlink(missing_ok=True)


def install():
    user_dir = Path.home()
    codex_dir = Path(os.environ.get("CODEX_HOME") or user_dir / ".codex")
    data_root = Path(os.environ.get("XDG_DATA_HOME") or user_dir / ".local" / "share")
    data = data_root / "papertrail" / "probe"
    skill = user_dir / ".agents" / "skills" / "papertrail-probe"
    config_path = codex_dir / "config.toml"
    config = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    legacy = (
        "# PaperTrail probe data\n"
        "[sandbox_workspace_write]\n"
        f"writable_roots = [{json.dumps(str(data), ensure_ascii=False)}]\n"
    )
    base_config = config
    # Remove only the exact legacy table owned by the shell-probe installer.
    if tomllib.loads(config).get("sandbox_workspace_write") == {"writable_roots": [str(data)]}:
        base_config = config.replace(legacy, "", 1)
    settings = tomllib.loads(base_config)
    server = {
        "command": "/usr/bin/python3",
        "args": ["-B", str(skill / "probe_mcp.py"), "--database", str(data / "events.sqlite3")],
        "enabled_tools": ["record"],
        "default_tools_approval_mode": "auto",
    }
    configured = settings.get("mcp_servers", {}).get("papertrail_probe")
    if configured is None:
        table = ["[mcp_servers.papertrail_probe]"]
        table.extend(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in server.items())
        updated_config = base_config + ("\n\n" if base_config else "") + "\n".join(table) + "\n"
    elif all(configured.get(key) == value for key, value in server.items()):
        updated_config = base_config
    else:
        raise SystemExit(f"An existing papertrail_probe MCP configuration in {config_path} differs from this installer.")
    tomllib.loads(updated_config)

    rule_path = codex_dir / "AGENTS.override.md"
    if not rule_path.exists() or not rule_path.read_text(encoding="utf-8").strip():
        rule_path = codex_dir / "AGENTS.md"
    rule = rule_path.read_text(encoding="utf-8") if rule_path.exists() else ""
    instructions = (PHASE / "trigger.txt").read_text(encoding="utf-8").format(
        skill=skill / "SKILL.md", capture="the `record` tool on the local `papertrail_probe` MCP server",
    ).strip()
    block = f"{START}\n{instructions}\n{END}\n"
    if START in rule or END in rule:
        before, start, tail = rule.partition(START)
        _, end, after = tail.partition(END)
        if not start or not end or START in after or END in after:
            raise SystemExit(f"Resolve the PaperTrail rule markers in {rule_path} before installing.")
        updated_rule = before + block.rstrip("\n") + after
    else:
        updated_rule = rule + ("\n\n" if rule else "") + block

    codex_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    skill.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, source in {
        "SKILL.md": PHASE / "papertrail-probe" / "SKILL.md",
        "probe.py": PHASE / "probe.py",
        "probe_mcp.py": PHASE / "probe_mcp.py",
    }.items():
        target = skill / name
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        replace_text(target, current, source.read_text(encoding="utf-8"))
    replace_text(config_path, config, updated_config)
    replace_text(rule_path, rule, updated_rule)
    print(f"Codex rule: {rule_path}\nInstalled skill: {skill}\nDatabase: {data / 'events.sqlite3'}")


if __name__ == "__main__":
    install()
