"""Per-library connection and automatic capture evidence for MCP hosts."""

import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS mcp_harnesses(
 platform TEXT PRIMARY KEY, last_connected_at TEXT NOT NULL, automatic_verified_at TEXT);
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


def connections(db):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='mcp_harnesses'"
    ).fetchone():
        return {}
    return {
        row["platform"]: row
        for row in db.execute("SELECT * FROM mcp_harnesses ORDER BY platform")
    }
