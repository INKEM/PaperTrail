"""PaperTrail stdio MCP with either a managed main library or a fixed database."""

import argparse
import base64
import json
import os
import sqlite3
import sys
from pathlib import Path

import activity
import branches
import comparisons
import editing
import figures
import followups
import harnesses
import journal
import libraries
import tags
from attachments import record
from library import (
    KINDS,
    STAGES,
    initial_database,
    library,
    merge,
    search,
    set_abstract,
    show,
)
from projects import RELATIONS, correct_link, describe_topic
from reading import CATEGORIES, summarize_session

BOOLEAN_FIELDS = ("finished_confirmed", "ambiguous", "automatic")


def tool(name, description, required, optional="", enums=None):
    props = {key: {"type": "string"} for key in (required + " " + optional).split()}
    for key, values in (enums or {}).items():
        props[key]["enum"] = values
    for key in BOOLEAN_FIELDS:
        if key in props:
            props[key] = {"type": "boolean"}
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": props,
            "required": required.split(),
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": name
            in (
                "show",
                "search",
                "get_settings",
                "list_branches",
                "show_branch",
                "show_topic",
                "read_figure",
                "read_report",
                "list_followups",
            ),
            "destructiveHint": name == "merge",
            "openWorldHint": name == "record",
        },
    }


TOOLS = {
    entry["name"]: entry
    for entry in [
        tool(
            "list_branches",
            "List the questions and revisions in a topic before filing.",
            "cwd topic",
        ),
        tool(
            "show_branch",
            "Read a branch with evidence, relations and revision history.",
            "branch_id",
        ),
        tool(
            "get_settings",
            "Read the current library name, key and preferences before using PaperTrail. When the other tools require library_key, pass the returned library.key.",
            "",
        ),
        tool(
            "show",
            "Read a paper's progress and sourced notes by DOI, arXiv or pt:ID. Null if unknown.",
            "paper",
        ),
        tool(
            "search",
            "Search papers by query, including original and translated abstracts with matching snippets. Or supply an exact tag with optional kind: paper, note, card, comparison or review.",
            "",
            "query tag kind",
        ),
        tool(
            "correct_link",
            "Correct a project attribution on explicit user request.",
            "note_id",
            "topic relation reason directory session_id turn_id event_key",
            {"relation": RELATIONS},
        ),
        tool(
            "describe_topic",
            "Update a known topic summary when its goals change.",
            "cwd topic summary",
            "session_id turn_id event_key occurred_at",
        ),
        tool(
            "summarize_session",
            "Refresh the summary of the whole current conversation, shared by all its papers. Reuse event_key on retry.",
            "session_id event_key title summary",
            "turn_id occurred_at",
        ),
        tool(
            "set_abstract",
            "Save the verified author abstract and its Simplified Chinese translation. Supply the exact stored original when translating.",
            "paper original source translation",
            "session_id turn_id",
        ),
        tool(
            "merge",
            "Merge confirmed duplicate papers, preserving notes and links.",
            "source target",
            "session_id turn_id event_key",
        ),
        tool(
            "record",
            "Record one sourced observation or agent recommendation. Set automatic only for current-session capture triggered by the Skill without an explicit filing request, using the native session ID. For a categorized reading note, supply note_title as its heading and note as its full body (multiple paragraphs are supported). title is the publication title. Use recommendation for its one-sentence rationale and undiscussed for a shortlist. Reuse the same event_key for a retry.",
            "paper note cwd session_id event_key",
            "stage kind origin locator turn_id title authors year venue recommendation alias finished_confirmed topic relation reason ambiguous topic_summary pdf_path category note_title automatic occurred_at",
            {
                "category": list(CATEGORIES),
                "stage": STAGES,
                "kind": KINDS,
                "relation": RELATIONS,
                "origin": ["paper", "user", "discussion"],
            },
        ),
    ]
}


TOOLS["record"]["inputSchema"]["properties"]["occurred_at"]["description"] = (
    "Historical discussion time from the source: ISO 8601 with offset, or YYYY-MM-DD "
    "in the library's report timezone. Omit for live observations."
)

TOOLS["store_figure"] = tool(
    "store_figure",
    "Save a supplied PNG, JPEG or WebP as base64 bytes in the connected library, with optional caption and source. Use the returned marker in a note.",
    "encoded",
    "filename caption source",
)
TOOLS["read_figure"] = tool(
    "read_figure",
    "Read a figure in the connected library as image content.",
    "figure_id",
)
TOOLS["attach_comparison_figure"] = tool(
    "attach_comparison_figure",
    "Attach a local figure to a comparison dimension or evidence point. Read the card using show, then use a key from its figure_targets and its current revision.",
    "card_id expected_revision target figure_id",
)
for key in ("card_id", "expected_revision"):
    TOOLS["attach_comparison_figure"]["inputSchema"]["properties"][key] = branches.ID

TOOLS["read_report"] = tool(
    "read_report",
    "Read the connected library's weekly, monthly, yearly or total report: current editable body, revision, automatic counts, and a few supporting examples per metric. Date is YYYY-MM-DD and defaults to today in the report timezone.",
    "view",
    "date",
    {"view": list(journal.REPORT_VIEWS)},
)
TOOLS["save_report_text"] = tool(
    "save_report_text",
    "Replace the Markdown body of a report only when the user requests saving it. Read the same report first, then use its report_id and revision. An empty body clears the text.",
    "report_id expected_revision body",
)
TOOLS["save_report_text"]["inputSchema"]["properties"].update(
    expected_revision={"type": "integer", "minimum": 0},
    body={"type": "string", "maxLength": journal.REPORT_TEXT_LIMIT},
)

TOOLS["list_followups"] = tool(
    "list_followups",
    "Find existing follow-up items before recording a new one; includes handled items by default. Search by query or filter by topic_id and state. Returns up to 50 candidates with their stable source ID and next step.",
    "",
    "query topic_id state",
    {"state": ["all", *followups.STATES]},
)
TOOLS["list_followups"]["inputSchema"]["properties"]["topic_id"] = branches.ID

TOOLS["show_topic"] = tool(
    "show_topic",
    "Read the current topic goal, summary, and questions by topic ID.",
    "topic_id",
)
TOOLS["show_topic"]["inputSchema"]["properties"]["topic_id"] = branches.ID

TOOLS["set_recording_preferences"] = tool(
    "set_recording_preferences",
    "Store this library's Markdown recording preferences only when the user explicitly requests a lasting change. Read get_settings before updating.",
    "markdown expected_revision",
)
TOOLS["set_recording_preferences"]["inputSchema"]["properties"]["expected_revision"] = {
    "type": "integer",
    "minimum": 0,
}

TOOLS["assign_tag"] = tool(
    "assign_tag",
    "Add one label to an existing object only when agent_tags is enabled. For notes use reading_entries.id, not the source observation ID. For comparisons and reviews use card.",
    "kind id tag",
    enums={"kind": list(tags.TARGETS)},
)
TOOLS["assign_tag"]["inputSchema"]["properties"]["id"] = branches.ID

TOOLS["save_comparison"] = {
    **tool(
        "save_comparison",
        "Save one shared comparison or multidimensional review. Use existing paper IDs in points. Reuse card_key within the session; send full contents and expected_revision on updates; repeat event_key only for retries.",
        "",
    ),
    "inputSchema": comparisons.INPUT,
}


TOOLS["save_branch"] = {
    **tool(
        "save_branch",
        "Create a literature question, or append a sourced change. For updates supply branch_id and expected_revision. Omitted fields are preserved.",
        "",
    ),
    "inputSchema": branches.INPUT,
}
TOOLS["show_branch"]["inputSchema"]["properties"]["branch_id"] = branches.ID


def tool_schema(tool, follows_main):
    if not follows_main or tool["name"] == "get_settings":
        return tool
    schema = tool["inputSchema"]
    return tool | {
        "inputSchema": schema
        | {
            "properties": schema["properties"]
            | {
                "library_key": {
                    "type": "string",
                    "description": "The library.key returned by get_settings for this turn.",
                },
            },
            "required": [*schema.get("required", []), "library_key"],
        },
    }


def main_call_target(params):
    """Resolve one call against the current main library before running any tool."""
    available = libraries.entries(libraries.catalogue_path())
    if not available:
        raise ValueError("主库尚未设置，请先完成 PaperTrail 安装")
    main = available[0]
    if params.get("name") == "get_settings":
        return main.path, params
    args = params.get("arguments", {})
    if not isinstance(args, dict) or "library_key" not in args:
        raise ValueError(
            "请先调用 get_settings，并传入返回的 library.key 作为 library_key"
        )
    if args["library_key"] != main.key:
        raise ValueError("主库已切换，请调用 get_settings 并在新库重新查询记录后再试")
    arguments = {key: value for key, value in args.items() if key != "library_key"}
    return main.path, params | {"arguments": arguments}


def call(database, params, platform="codex"):
    name = params.get("name")
    args = params.get("arguments", {})
    if (
        not isinstance(args, dict)
        or name not in TOOLS
        or TOOLS[name]["annotations"]["readOnlyHint"]
    ):
        return dispatch(database, params, platform)
    # PDF errors are recorded by the archive operation, including CLI callers.
    if name == "record" and (
        args.get("pdf_path") or str(args.get("paper", "")).lower().endswith(".pdf")
    ):
        return dispatch(database, params, platform)
    import hashlib

    key = (
        args.get("event_key")
        or hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
    )
    sid = args.get("session_id", "")
    if not isinstance(key, str) or not isinstance(sid, str):
        raise TypeError("Invalid operation identity")
    identity = (platform, sid, "error_" + name, key)
    try:
        result = dispatch(database, params, platform)
    except (ValueError, OSError) as exc:
        with library(database) as db:
            activity.log(
                db,
                identity[2],
                {"text": str(exc)},
                status="failed",
                platform=platform,
                session_id=sid,
                event_key=key,
                turn_id=args.get("turn_id")
                if isinstance(args.get("turn_id"), str)
                else None,
            )
        raise
    with library(database, readonly=True) as db:
        failed = db.execute(
            "SELECT 1 FROM activity_events WHERE platform=? AND session_id=? AND kind=? AND event_key=?",
            identity,
        ).fetchone()
    if failed:
        with library(database) as db:
            db.execute(
                "DELETE FROM activity_events WHERE platform=? AND session_id=? AND kind=? AND event_key=?",
                identity,
            )
    return result


def dispatch(database, params, platform="codex"):
    name = params.get("name")
    args = params.get("arguments", {})
    if name not in TOOLS:
        raise ValueError("Unknown tool")
    if name == "read_report":
        comparisons.validate(TOOLS[name]["inputSchema"], args, name)
        with library(database, readonly=True) as db:
            return journal.Journal(db, database).read_report(
                args["view"], args.get("date")
            )
    if name == "list_followups":
        comparisons.validate(TOOLS[name]["inputSchema"], args, name)
        with library(database, readonly=True) as db:
            return journal.Journal(db, database).list_followups(**args)
    if name == "save_report_text":
        if not isinstance(args, dict) or args.keys() != {
            "report_id",
            "expected_revision",
            "body",
        }:
            raise ValueError("Invalid report text fields")
        with library(database) as db:
            return journal.save_report_text(db, **args, platform=platform)
    if name in ("store_figure", "read_figure", "attach_comparison_figure"):
        comparisons.validate(TOOLS[name]["inputSchema"], args, name)
        with library(database, readonly=name == "read_figure") as db:
            if name == "store_figure":
                result = figures.store(db, **args)
                return result | {"marker": "[[figure:" + result["id"] + "]]"}
            if name == "read_figure":
                found = figures.image(db, args["figure_id"])
                if not found:
                    raise ValueError("找不到本库图片")
                mime, data = found
                return {
                    "mimeType": mime,
                    "data": base64.b64encode(data).decode("ascii"),
                }
            card_id = args["card_id"]
            row, model = editing.load(db, "card", card_id)
            values = model["values"]
            pair = {"target": args["target"], "id": args["figure_id"]}
            if pair in values["figures"]:
                return {"id": card_id, "revision": row["revision"]}
            if row["revision"] != args["expected_revision"]:
                raise ValueError("综述已更新，请重新读取后再引用图片")
            values["figures"] = [*values["figures"], pair]
            editing.save(db, "card", card_id, model["version"], values)
            return {"id": card_id, "revision": row["revision"] + 1}
    if name == "show_topic":
        comparisons.validate(TOOLS[name]["inputSchema"], args, "topic lookup")
        with library(database, readonly=True) as db:
            row = db.execute(
                """SELECT t.id,t.name,p.directory,s.summary FROM topics t
                JOIN projects p ON p.id=t.project_id LEFT JOIN topic_summaries s ON s.topic_id=t.id WHERE t.id=?""",
                (args["topic_id"],),
            ).fetchone()
            return (
                dict(row) | {"branches": branches.list_topic(db, row["id"])}
                if row
                else None
            )
    if name == "set_recording_preferences":
        if not isinstance(args, dict) or args.keys() != {
            "markdown",
            "expected_revision",
        }:
            raise ValueError("Invalid recording preferences")
        with library(database) as db:
            return libraries.settings_payload(db, database)[
                "library"
            ] | libraries.save_rules(db, **args)
    if name == "assign_tag":
        comparisons.validate(TOOLS[name]["inputSchema"], args, "assign_tag")
        with library(database) as db:
            if not activity.settings(db)["agent_tags"]:
                raise ValueError("设置中未允许 Agent 自主添加标签")
            tags.add(db, args["kind"], args["id"], args["tag"])
            return {"tags": tags.names(db, args["kind"], args["id"])}
    if name == "show_branch":
        validate = TOOLS[name]["inputSchema"]
        comparisons.validate(validate, args, "branch lookup")
        with library(database, readonly=True) as db:
            return branches.detail(db, args["branch_id"])
    if name == "save_branch":
        with library(database) as db:
            return branches.save(db, platform, args)
    if name == "save_comparison":
        with library(database) as db:
            return comparisons.save(db, platform, args)
    schema = TOOLS[name]["inputSchema"]
    if (
        not isinstance(args, dict)
        or not set(schema["required"]) <= args.keys() <= schema["properties"].keys()
    ):
        raise ValueError("Invalid tool arguments")
    for key, value in args.items():
        expected = bool if key in BOOLEAN_FIELDS else str
        if not isinstance(value, expected) or (
            expected is str and not value.strip() and key != "query"
        ):
            raise ValueError(f"Invalid {key}")
    if name == "record":
        return record(database, platform=platform, **args)
    with library(
        database,
        readonly=name
        in (
            "show",
            "search",
            "get_settings",
            "list_branches",
            "show_branch",
            "show_topic",
        ),
    ) as db:
        if name == "list_branches":
            return branches.find(db, **args)
        if name == "get_settings":
            return libraries.settings_payload(db, database)
        if name == "set_abstract":
            return set_abstract(db, platform=platform, **args)
        if name == "summarize_session":
            return summarize_session(db, platform=platform, **args)
        if name == "search" and ("tag" in args or "kind" in args):
            if not args.get("tag") or args.get("query"):
                raise ValueError("Use tag with optional kind, or use query alone")
            return tags.search(db, args["tag"], args.get("kind"))
        if name in ("show", "search"):
            return {"show": show, "search": search}[name](db, **args)
        return {
            "correct_link": correct_link,
            "merge": merge,
            "describe_topic": describe_topic,
        }[name](db, platform=platform, **args)


def handle(database, message, platform="codex"):
    if not isinstance(message, dict) or "id" not in message:
        return None
    response = {"jsonrpc": "2.0", "id": message["id"]}
    method = message.get("method")
    params = message.get("params", {})
    if not isinstance(params, dict):
        return response | {"error": {"code": -32602, "message": "Invalid params"}}
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version
            if version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
            else "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "papertrail", "version": "1.0"},
        }
    elif method == "tools/list":
        result = {
            "tools": [
                tool_schema(tool, follows_main=database is None)
                for tool in TOOLS.values()
            ]
        }
    elif method == "tools/call":
        try:
            if database is None:
                database, params = main_call_target(params)
            value = call(database, params, platform)
            name = params.get("name")
            content = (
                {"type": "image", **value}
                if name == "read_figure"
                else {"type": "text", "text": json.dumps(value, ensure_ascii=False)}
            )
            result = {"content": [content]}
        except (ValueError, TypeError, sqlite3.Error, OSError) as exc:
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        else:
            try:
                with library(database) as db:
                    harnesses.observe(db, platform)
            except (sqlite3.Error, OSError):
                # A read-only library can still serve MCP queries.
                print(
                    "PaperTrail could not update MCP connection status.",
                    file=sys.stderr,
                )
    elif method == "ping":
        result = {}
    else:
        return response | {"error": {"code": -32601, "message": "Unknown method"}}
    return response | {"result": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--database", type=Path)
    target.add_argument("--main-library", action="store_true")
    parser.add_argument("--platform", type=harnesses.platform_id, default="codex")
    args = parser.parse_args()
    if os.name != "nt":
        os.umask(0o077)
    if args.main_library:
        libraries.initialize(libraries.catalogue_path(), initial_database())
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        try:
            response = handle(args.database, json.loads(line), args.platform)
        except json.JSONDecodeError:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Invalid JSON"},
            }
        if response is not None:
            print(json.dumps(response), flush=True)
