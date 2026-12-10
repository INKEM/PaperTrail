"""Map identities, per-topic evidence aggregation and entry-point context."""

import re
import sys
import tempfile
import unittest
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
import branches
import research_map
from library import capture, library
from web import page


class ResearchMapTests(unittest.TestCase):
    def test_shared_paper_and_scoped_sources(self):
        with (
            tempfile.TemporaryDirectory() as root,
            library(Path(root) / "library.db") as db,
        ):
            base = {
                "cwd": root,
                "session_id": "s",
                "kind": "project_reference",
                "note": "<observed>",
                "category": "method",
            }
            record = capture(db, paper="shared", topic="A", **base)
            capture(
                db,
                paper=record["paper"],
                topic="B",
                event_key="other",
                relation="adopt",
                **base,
            )
            distinct = capture(db, paper="only B", topic="B", **base)
            entry = db.execute(
                "SELECT id FROM reading_entries WHERE note_id=?", (record["note_id"],)
            ).fetchone()[0]
            point = {
                "entry_id": entry,
                "origin": "paper",
                "observation": "条件",
                "impact": "解释适用边界",
            }
            change = {
                "cwd": root,
                "session_id": "s",
                "reason": "提出问题",
                "topic": "A",
            }
            branches.save(
                db,
                "codex",
                change
                | {
                    "question": "上位问题",
                    "event_key": "b1",
                    "evidence": [point, point | {"impact": "第二个条件"}],
                },
            )
            branches.save(
                db,
                "codex",
                change
                | {
                    "question": "独立问题",
                    "event_key": "b2",
                    "relations": [
                        {"target": 1, "kind": "related", "reason": "解释同一现象"}
                    ],
                },
            )
            model = research_map.build(db)
            papers = [n for n in model["nodes"] if n["type"] == "paper"]
            self.assertEqual({n["type"] for n in model["nodes"]}, {"paper", "branch"})
            self.assertEqual(len(papers), 2)
            self.assertEqual(papers[0]["groups"], [1, 2])
            self.assertEqual(
                {e["id"] for e in model["edges"]},
                {
                    "p1-evidence-b1",
                    "b1-related-b2",
                },
            )
            scope = research_map.build(db, 1)
            self.assertEqual({n["id"] for n in scope["nodes"]}, {"p1", "b1", "b2"})
            direct = next(n for n in scope["nodes"] if n["id"] == "p1")
            self.assertEqual([p["label"] for p in direct["items"]], ["参考"])
            self.assertIn(f"note={entry}#entry-{entry}", direct["items"][0]["url"])
            self.assertEqual(len(scope["edges"][0]["items"]), 2)
            self.assertIn("#entry-", scope["edges"][0]["items"][0]["url"])
            self.assertNotIn(distinct["paper"], [n["title"] for n in scope["nodes"]])

            def render(**params):
                return page(
                    db,
                    Path(root) / "library.db",
                    {k: [str(v)] for k, v in params.items()},
                )

            self.assertNotIn(
                "tab=topics&amp;id=1&amp;selected=p1-evidence-b1",
                render(tab="papers", id=1, view="notes", note=entry),
            )
            self.assertIn(
                "tab=topics&amp;id=1&amp;selected=b1", render(tab="topics", branch=1)
            )
            self.assertNotIn(
                "tab=topics&amp;id=2&amp;selected=p1",
                render(tab="papers", id=1, scope=2),
            )
            self.assertIn(
                'aria-controls="map-details" aria-selected="true"',
                render(tab="papers", id=1, view="graph", scope=2),
            )
            self.assertIn('id="map-canvas"', render(tab="topics", id=1, view="graph"))
            topic = render(tab="topics", id=1)
            self.assertIn('id="map-canvas"', topic.split('<article id="detail"')[1])
            self.assertNotIn('href="/?tab=map', topic)
            self.assertIn('id="map-canvas"', render(tab="map", scope=1, selected="b1"))
            self.assertIn('id="map-inspector"', topic)
            self.assertIn('aria-controls="map-summary" aria-selected="true"', topic)
            self.assertIn("点击任意节点或连线查看详情。", topic)
            self.assertNotIn('aria-label="课题模式"', topic)
            listing = render(tab="topics", id=1, view="text")
            self.assertIn('id="map-canvas"', listing)
            for state in ({"selected": "b1"}, {"inspector": "details"}):
                self.assertIn(
                    'aria-controls="map-details" aria-selected="true"',
                    render(tab="topics", id=1, **state),
                )
            legacy = render(tab="map", selected="t2-adopt-p1")
            self.assertIn('data-record="2"', legacy)
            self.assertIn("&quot;selected&quot;: &quot;p1&quot;", legacy)
            legacy = render(tab="topics", id=2, selected="t2")
            self.assertIn('aria-controls="map-summary" aria-selected="true"', legacy)
            direct = render(tab="papers", id=1, view="notes", note=entry)
            self.assertIn('aria-label="文献域面包屑"', direct)
            self.assertNotIn("域来源面包屑", direct)
            self.assertNotIn('class="route-bar"', render(tab="papers", id=1))
            # Older shared note URLs used the selected edge for both destinations.
            edge_route = "/?tab=topics&id=1&q=A&order=title&selected=p1-evidence-b1"
            for root in (edge_route, "/?tab=papers&id=1&order=title"):
                note = render(
                    tab="papers",
                    id=1,
                    view="notes",
                    note=entry,
                    **{"from": edge_route, "list": root},
                )
                primary = note.split('aria-label="文献域面包屑">')[1].split("</nav>")[0]
                secondary = note.split('aria-label="课题域来源面包屑">')[1].split(
                    "</nav>"
                )[0]
                self.assertLess(note.index(primary), note.index(secondary))
                self.assertIn(">笔记列表</a>", primary)
                self.assertIn(">课题</a>", secondary)
                self.assertIn(">子问题</a>", secondary)
                self.assertIn('aria-current="page">笔记</span>', secondary)
                notes = parse_qs(
                    urlsplit(unescape(re.findall(r'href="([^"]+)"', primary)[0])).query
                )
                source = parse_qs(
                    urlsplit(
                        unescape(re.findall(r'href="([^"]+)"', secondary)[-1])
                    ).query
                )
                self.assertEqual(notes["view"], ["notes"])
                self.assertNotIn("note", notes)
                self.assertEqual(source["selected"], ["p1-evidence-b1"])
                self.assertEqual(source["q"], ["A"])
                self.assertEqual(source["order"], ["title"])
                self.assertNotIn("返回起始", note)
                self.assertNotIn("返回笔记列表", note)
            for entry in ("b1", "p1"):
                detail = render(tab="topics", id=1, view="text", entry=entry)
                self.assertIn("课题检索结果", detail)
                if entry == "b1":
                    self.assertIn('aria-label="课题域面包屑"', detail)
                    self.assertNotIn("域来源面包屑", detail)
                else:
                    self.assertIn("返回课题地图", detail)
                self.assertNotIn("此课题中未找到", detail)
                self.assertNotIn('class="topic-entry"', detail)
            self.assertIn(
                "此课题中未找到", render(tab="topics", id=1, view="text", entry="p2")
            )

    def test_shared_cross_library_route_keeps_filtered_sidebar_and_source(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "library.db"
            with library(path) as db:
                capture(
                    db,
                    cwd=root,
                    session_id="s",
                    kind="project_reference",
                    paper="Navigation example",
                    topic="Source topic",
                    note="Evidence",
                )
                start = "/?tab=papers&id=1&q=Navigation&order=title"
                route = {
                    "tab": ["topics"],
                    "id": ["1"],
                    "list": [start],
                    "from": [start],
                }
                html = page(db, path, route)
                self.assertIn('data-library="papers"', html)
                self.assertIn('data-asset="topics"', html)
                self.assertIn('value="Navigation"', html)
                self.assertIn('aria-label="文献域来源面包屑"', html)
                self.assertIn('title="Navigation example">文献</a>', html)
                self.assertNotIn("返回起始", html)
                self.assertIn('引用文献 <span class="count-badge">1</span>', html)
                self.assertIn(
                    'class="open-related icon-action with-icon" target="_blank"', html
                )
                missing = page(db, path, route | {"id": ["999"]})
                self.assertIn("该课题已被移除或不存在", missing)
                self.assertIn('aria-label="文献域来源面包屑"', missing)
                self.assertNotIn("返回起始", missing)
                invalid = page(
                    db,
                    path,
                    route
                    | {"list": ["https://example.org"], "from": ["//example.org"]},
                )
                self.assertNotIn("example.org", invalid)
                self.assertIn('data-library="topics"', invalid)
