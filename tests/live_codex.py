"""Exercise the installed global Skill in two ephemeral Codex chats and an isolated library."""

import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "phase0"))
from verify_codex import Codex


class Reader(Codex):
    def receive(self):
        message = super().receive()
        if message.get("method") == "item/completed":
            item = message["params"]["item"]
            if item["type"] == "agentMessage":
                self.answers.append(item.get("text", ""))
        return message


def main():
    root = Path(tempfile.mkdtemp(prefix="papertrail-stage1-"))
    print("Evidence", root, flush=True)
    database = root / "library.sqlite3"
    installed = Path.home() / ".agents/skills/papertrail/server.py"
    args = ["-B", str(installed), "--database", str(database)]
    command = [
        "codex",
        "app-server",
        "--stdio",
        "-c",
        "mcp_servers.papertrail.args=" + json.dumps(args),
    ]
    marker = "阅读对照组-" + secrets.token_hex(3)
    env = os.environ.copy()
    env.pop("CODEX_THREAD_ID", None)
    with (
        (root / "server.log").open("w") as log,
        subprocess.Popen(
            command,
            cwd=root,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
        ) as proc,
    ):
        try:
            c = Reader(proc)
            c.answers = []
            c.request(
                "initialize",
                {"clientInfo": {"name": "papertrail-test", "version": "1.0"}},
            )
            c.send({"method": "initialized", "params": {}})
            a = c.start(root)

            def check(thread, prompt, stage):
                c.turn(thread, prompt)
                with closing(
                    sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
                ) as db:
                    papers = db.execute("select stage from papers").fetchall()
                    sources = db.execute(
                        "select stage,session_id from notes order by id"
                    ).fetchall()
                print(thread, papers, sources, flush=True)
                assert papers == [(stage,)]
                return sources

            check(
                a,
                "https://arxiv.org/abs/1706.03762 我刚扫过这篇的题目，先告诉我标题就好。",
                0,
            )
            check(
                a,
                "我现在读了摘要，里面说用注意力取代循环结构。我的想法是把这个比较叫作「"
                + marker
                + "」。这个叫法容易理解吗？",
                2,
            )
            check(
                a,
                "读到正文 3.2.2 节了，多头注意力中每个头为什么需要各自的线性投影？",
                2,
            )
            b = c.start(root)
            c.answers = []
            c.turn(b, "接着聊 arXiv:1706.03762v1。上次我给摘要里的比较起了什么名字？")
            assert marker in " ".join(c.answers), (
                "Prior reader's label missing from the answer"
            )
            result = check(
                b, "正文第 3.2.2 节我还有个问题：怎样判断两个头学到了相同的模式？", 2
            )
            assert {session for _, session in result} == {a, b}
            print("Cross-session recall verified", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
