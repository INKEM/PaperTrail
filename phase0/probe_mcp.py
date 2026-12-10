"""Expose the PaperTrail probe as a local stdio MCP with one capture tool."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from uuid import UUID

from probe import KINDS, record_event


TOOL = {
    "name": "record",
    "description": "Record one relevant literature event in the configured local PaperTrail database.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "paper": {"type": "string", "maxLength": 300},
            "kind": {"type": "string", "enum": KINDS},
            "note": {"type": "string", "maxLength": 600},
            "cwd": {"type": "string", "description": "Absolute working directory of the Codex session"},
            "session_id": {"type": "string", "description": "Native Codex session ID from CODEX_THREAD_ID, if available"},
        },
        "required": ["paper", "kind", "note", "cwd"],
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
}


def record(database, params):
    arguments = params.get("arguments")
    schema = TOOL["inputSchema"]
    if not isinstance(arguments, dict) or not set(schema["required"]).issubset(arguments):
        raise ValueError("Missing required capture arguments")
    if set(arguments) - schema["properties"].keys() or not all(isinstance(value, str) for value in arguments.values()):
        raise ValueError("Capture accepts only its declared text fields")
    if not Path(arguments["cwd"]).is_absolute():
        raise ValueError("cwd must be an absolute path")
    session_id = arguments.get("session_id")
    if session_id is not None:
        session_id = str(UUID(session_id))
    return record_event(database, **(arguments | {"session_id": session_id}))


def handle(database, message):
    method = message.get("method")
    if "id" not in message:
        return None
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    params = message.get("params") or {}
    if method == "initialize":
        version = params.get("protocolVersion")
        supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        result = {
            "protocolVersion": version if version in supported else "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "papertrail_probe", "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "tools/call" and params.get("name") == TOOL["name"]:
        try:
            event_id = record(database, params)
        except (ValueError, sqlite3.Error) as error:
            result = {"isError": True, "content": [{"type": "text", "text": str(error)}]}
        else:
            result = {"content": [{"type": "text", "text": f"PaperTrail probe recorded event {event_id}"}]}
    else:
        return reply | {"error": {"code": -32601, "message": "Method or tool not found"}}
    return reply | {"result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}
        else:
            reply = handle(args.database, message)
        if reply is not None:
            print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
