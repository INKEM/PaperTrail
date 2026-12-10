"""Exercise PaperTrail from real Codex app-server sessions outside the repository."""

import argparse
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import tempfile


PHASE = Path(__file__).resolve().parent
PAPER = "arXiv:1706.03762"


class Codex:
    def __init__(self, process):
        self.process = process
        self.next_id = 0

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def receive(self):
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Codex app-server closed its connection")
        return json.loads(line)

    def request(self, method, params):
        self.next_id += 1
        self.send({"id": self.next_id, "method": method, "params": params})
        while True:
            reply = self.receive()
            if reply.get("id") == self.next_id:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']['message']}")
                return reply["result"]

    def start(self, cwd):
        response = self.request("thread/start", {
            "cwd": str(cwd),
            "approvalPolicy": "never",
            "sandbox": "workspace-write",
            "ephemeral": True,
        })
        return response["thread"]["id"]

    def turn(self, thread, prompt):
        response = self.request("turn/start", {
            "threadId": thread,
            "input": [{"type": "text", "text": prompt}],
            "effort": "low",
        })
        turn_id = response["turn"]["id"]
        while True:
            message = self.receive()
            if message.get("method") != "turn/completed":
                continue
            params = message["params"]
            if params["threadId"] == thread and params["turn"]["id"] == turn_id:
                turn = params["turn"]
                if turn["status"] != "completed":
                    raise RuntimeError(f"Turn {turn_id} {turn['status']}: {turn.get('error')}")
                return turn_id


def records(database):
    if not database.exists():
        return []
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY id")]


def run(codex, root, database):
    reader = root / "reading"
    reader.mkdir()
    developer = root / "development"
    subprocess.run(["git", "init", "--quiet", str(developer)], check=True)
    reading = codex.start(reader)
    development = codex.start(developer)
    cases = [
        ("paper link", reading, reader, "mention",
         "https://arxiv.org/abs/1706.03762 这篇论文里的多头注意力到底把什么拆成多个头？简单讲讲。"),
        ("follow-up", reading, reader, "reading_note",
         "那它为什么还要给每个头单独做线性投影？"),
        ("ordinary development", development, developer, None,
         "给我们的 Python 文档检索评估器建议两个缓存目录名。只给名字。"),
        ("project reference", development, developer, "project_reference",
         "顺便，评估器想用 arXiv:1706.03762 的缩放点积当作打分基线。这个选择有什么局限？"),
    ]
    failures = []
    for name, thread, cwd, expected, prompt in cases:
        before = records(database)
        turn = codex.turn(thread, prompt)
        after = records(database)
        added = after[len(before):]
        passed = added == [] if expected is None else (
            len(added) == 1
            and added[0]["kind"] == expected
            and added[0]["paper"].casefold() == PAPER.casefold()
            and added[0]["cwd"] == str(cwd)
            and added[0]["session_id"] == thread
        )
        print(json.dumps({"case": name, "passed": passed, "thread": thread, "turn": turn,
                          "new_records": added}, ensure_ascii=False), flush=True)
        if not passed:
            failures.append(name)
    if failures:
        raise RuntimeError("Unexpected probe results: " + ", ".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default="codex")
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="papertrail-phase0-", dir="/tmp")).resolve()
    data = root / "probe-data"
    data.mkdir(mode=0o700)
    runtime = root / "codex-state"
    runtime.mkdir(mode=0o700)
    database = data / "events.sqlite3"
    prefix = shlex.join([sys.executable, str(PHASE / "probe.py"), "--database", str(database)])
    instructions = (PHASE / "trigger.txt").read_text().format(
        skill=PHASE / "papertrail-probe" / "SKILL.md", capture=f"the local command prefix `{prefix}`",
    )
    overrides = {
        "developer_instructions": instructions,
        "sqlite_home": str(runtime),
        "log_dir": str(runtime),
        "sandbox_workspace_write.writable_roots": [str(data)],
    }
    command = [args.codex, "app-server", "--stdio", "--disable", "apps", "--disable", "plugins",
               "-c", "mcp_servers={}", "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
               "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
               "-c", "sandbox_workspace_write.network_access=false"]
    for key, value in overrides.items():
        command.extend(("-c", f"{key}={json.dumps(value, ensure_ascii=False)}"))

    env = os.environ.copy()
    env.pop("CODEX_THREAD_ID", None)
    print(f"Evidence directory: {root}", flush=True)
    with (runtime / "stderr.log").open("w") as stderr, subprocess.Popen(
        command, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=stderr, text=True, encoding="utf-8",
    ) as process:
        try:
            codex = Codex(process)
            codex.request("initialize", {"clientInfo": {"name": "papertrail-phase0", "version": "0.1.0"}})
            codex.send({"method": "initialized"})
            run(codex, root, database)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
