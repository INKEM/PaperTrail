import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
import activity
import followups
from attachments import archive_directory
from journal import REPORT_MARKDOWN, Journal, period, save_report_text
from library import capture, library, set_reading_stage, show
from server import call
from test_pdf import pdf
from web import page


class JournalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "library.db"

    def test_report_metric_details_follow_the_full_grid(self):
        with library(self.path) as db:
            model = Journal(db, self.path)
            for key in ("added", "repeat", "active"):
                html = model.calendar("week", {"metric": key})
                groups = html.split('class="report-statistics"', 1)[1]
                self.assertLess(
                    groups.index(f'data-metric="{key}"'),
                    groups.index('id="report-list"'),
                )
                self.assertIn('</section></div><section id="report-list"', groups)
                self.assertEqual(html.count('id="report-list"'), 1)
            html = model.calendar("week", {"metric": "read"})
            self.assertLess(
                html.index('id="report-list"'), html.index('class="report-statistics"')
            )

    def test_followup_admission_and_reader_disposition_preserve_source(self):
        args = {
            "cwd": str(self.root),
            "topic": "性能",
            "session_id": "reader",
            "event_key": "new",
            "question": "两篇论文的性能能否直接比较",
            "reason": "阅读两篇论文",
            "pending": "指标的统计口径待核实",
        }
        saved = call(self.path, {"name": "save_branch", "arguments": args})
        source = f"branch:{saved['branch_id']}"
        with library(self.path, readonly=True) as db:
            self.assertEqual(Journal(db, self.path).list_followups()["count"], 0)
        updated = call(
            self.path,
            {
                "name": "save_branch",
                "arguments": args
                | {
                    "branch_id": saved["branch_id"],
                    "expected_revision": saved["revision"],
                    "event_key": "qualify",
                    "follow_up": {
                        "impact": "决定性能差值是否有意义",
                        "next_step": "核对论文中两种指标的分母",
                    },
                },
            },
        )
        with library(self.path) as db:
            followups.dispose(db, source, "deferred", "open", "等待附件")
            with self.assertRaisesRegex(ValueError, "状态已更新"):
                followups.dispose(db, source, "dropped", "open", "")
            self.assertEqual(Journal(db, self.path).overview()["pending"], [])
        call(
            self.path,
            {
                "name": "save_branch",
                "arguments": args
                | {
                    "event_key": "evidence",
                    "branch_id": saved["branch_id"],
                    "expected_revision": updated["revision"],
                    "understanding": "分母可能不同",
                },
            },
        )
        with library(self.path) as db:
            match = Journal(db, self.path).list_followups("统计口径")["items"][0]
            self.assertEqual(
                (match["state"], match["reason"]), ("deferred", "等待附件")
            )
            self.assertEqual(match["question"], args["pending"])
            params = {"tab": ["journal"], "view": ["total"]}
            html = page(db, self.path, params)
            self.assertIn('aria-label="事务清单，0 条待处理"', html)
            self.assertIn("<h3>事务清单</h3>", html)
            exported = page(db, self.path, params | {"export": ["report"]})
            self.assertIn("<h3>事务清单</h3>", exported)
            followups.dispose(db, source, "open", "deferred", "")
            self.assertEqual(len(Journal(db, self.path).overview()["pending"]), 1)
            html = page(db, self.path, params)
            self.assertIn('aria-label="事务清单，1 条待处理"', html)
            self.assertIn('metric=pending#report-list"', html)
            activity.save_settings(db, {"pending_items": False})
            self.assertNotIn('aria-label="事务清单，', page(db, self.path, params))

    def test_discussed_paper_keeps_earlier_classified_note_link(self):
        with library(self.path) as db:
            for turn, fields in enumerate(
                ({"category": "method", "note_title": "早期笔记"}, {}), 1
            ):
                capture(
                    db,
                    paper="测试论文" if turn == 1 else "pt:1",
                    note="讨论证据",
                    cwd=str(self.root),
                    session_id=str(turn),
                    stage="reading",
                    timestamp=f"2026-12-10T0{turn}:00:00Z",
                    **fields,
                )
            report = Journal(db, self.path)
            html = report.calendar("week", {"date": "2026-12-10", "metric": "read"})
            self.assertIn('id="report-note-report-list-1"', html)
            self.assertIn("早期笔记", html)
            self.assertEqual(
                len(report.report(date(2026, 12, 7), date(2026, 12, 14))["read"]), 1
            )

    def test_overview_keeps_finished_papers_separate_from_completed_followups(self):
        with library(self.path) as db:
            capture(
                db,
                paper="已读完的论文",
                note="读者确认读完",
                cwd=str(self.root),
                session_id="reader",
                stage="finished",
                finished_confirmed=True,
            )
            for paper in ("第一篇参考", "第二篇参考"):
                result = capture(
                    db,
                    paper=paper,
                    note="可用于研究对照",
                    cwd=str(self.root),
                    session_id="reader",
                    kind="project_reference",
                    ambiguous=True,
                    reason="需要确认属于哪项对照",
                )
                followups.dispose(
                    db, f"link:{result['note_id']}", "done", "open", "已处理"
                )
            model = Journal(db, self.path)
            html = model.calendar("total", {"followup_status": "done"})
            self.assertIn('data-metric="done" data-count="1"', html)
            self.assertIn('data-state="done" data-count="2"', html)
            self.assertEqual(
                [item.name for item in model.overview()["done"]], ["已读完的论文"]
            )

    def test_period_followup_list_across_dispositions(self):
        with library(self.path) as db:
            result = capture(
                db,
                paper="项目参考",
                note="可用于研究对照",
                cwd=str(self.root),
                session_id="reader",
                kind="project_reference",
                ambiguous=True,
                reason="需要确认属于哪项对照",
                timestamp="2024-12-10T02:00:00Z",
            )
            source = f"link:{result['note_id']}"
            followups.dispose(db, source, "deferred", "open", "等评估结果")
            followups.dispose(db, source, "dropped", "deferred", "取消这项对照")
            model = Journal(db, self.path)
            self.assertIn(
                'data-state="dropped" data-count="1"', model.calendar("total", {})
            )
            for view in ("week", "month", "year"):
                html = model.calendar(view, {"date": model.now.isoformat()})
                self.assertIn('data-metric="transaction_added" data-count="0"', html)
                self.assertIn('data-metric="transaction_closed" data-count="1"', html)
                self.assertIn('class="report-detail followup-list"', html)
            html = model.calendar(
                "month", {"date": model.now.isoformat(), "metric": "transaction_closed"}
            )
            self.assertIn("取消这项对照", html)
            followups.dispose(db, source, "open", "dropped", "")
            self.assertEqual(
                len(
                    Journal(db, self.path).period_transactions(
                        model.now, model.now + timedelta(days=1)
                    )["closed"]
                ),
                1,
            )

    def test_transaction_ranges_use_local_calendar_boundaries(self):
        with library(self.path) as db:
            activity.save_settings(
                db, {"timezone": "Asia/Shanghai", "week_start": "monday"}
            )
            for index, (timestamp, state) in enumerate(
                (
                    ("2025-12-28T15:59:00Z", "dropped"),
                    ("2025-12-28T16:00:00Z", "deferred"),
                    ("2025-12-31T16:00:00Z", "open"),
                    ("2026-01-04T16:00:00Z", "done"),
                    ("2026-01-31T16:00:00Z", "deferred"),
                    ("2026-12-31T16:00:00Z", "open"),
                )
            ):
                result = capture(
                    db,
                    paper=f"边界文献 {index}",
                    note="本次需要确定用途",
                    cwd=str(self.root),
                    session_id="reader",
                    event_key=str(index),
                    kind="project_reference",
                    ambiguous=True,
                    reason="待确定两个课题之一",
                    timestamp=timestamp,
                )
                if state in ("done", "dropped"):
                    followups.record_event(
                        db,
                        f"link:{result['note_id']}",
                        "closed",
                        "历史结案",
                        at=timestamp,
                    )
            model = Journal(db, self.path)
            for view, counts in (
                ("week", (2, 0)),
                ("month", (2, 1)),
                ("year", (3, 1)),
            ):
                with self.subTest(view=view):
                    html = model.calendar(view, {"date": "2026-01-01"})
                    for kind, count in zip(("added", "closed"), counts):
                        self.assertIn(
                            f'data-metric="transaction_{kind}" data-count="{count}"',
                            html,
                        )

    def test_report_body_shares_period_and_revision_with_agent(self):
        def read(view, day, *, database=self.path):
            return call(
                database,
                {
                    "name": "read_report",
                    "arguments": {"view": view, "date": day},
                },
            )

        def save(report, body):
            return call(
                self.path,
                {
                    "name": "save_report_text",
                    "arguments": {
                        "report_id": report["report_id"],
                        "expected_revision": report["revision"],
                        "body": body,
                    },
                },
            )

        # Existing libraries gain the table at their first report write.
        with library(self.path) as db:
            db.execute("DROP TABLE report_text")
        initial = read("week", "2026-12-10")
        self.assertEqual(initial["revision"], 0)
        self.assertEqual(initial["metrics"]["read"]["count"], 0)
        edited = save(initial, "研究记录\n\n<一段正文>")
        self.assertEqual(read("week", "2026-12-11")["body"], edited["body"])
        self.assertEqual(read("week", "2026-12-17")["body"], "")
        self.assertEqual(read("month", "2026-12-10")["body"], "")
        self.assertEqual(read("total", "2026-12-10")["body"], "")
        self.assertEqual(
            read("week", "2026-12-10", database=self.root / "other.db")["body"], ""
        )
        with self.assertRaisesRegex(ValueError, "报告正文已更新"):
            save(initial, "过期正文")
        with library(self.path, readonly=True) as db:
            report = Journal(db, self.path)
            html = report.calendar("week", {"date": "2026-12-10"})
            self.assertIn('data-edit="report"', html)
            self.assertIn("&lt;一段正文&gt;", html)
            html = report.calendar("week", {"date": "2026-12-10", "export": "report"})
            self.assertIn("&lt;一段正文&gt;", html)
            self.assertNotIn('data-edit="report"', html)
        self.assertEqual(save(edited, "")["body"], "")

    @unittest.skipUnless(REPORT_MARKDOWN is not None, "Markdown parser unavailable")
    def test_report_renders_markdown_in_page_and_export(self):
        source = (
            "## 本期回顾\n\n"
            "- **研究进展**\n"
            "- [原文](https://example.org/)\n\n"
            "> 原始判断\n\n"
            "| 文献 | 状态 |\n| --- | --- |\n| ~~待看~~ | 已读 |\n\n"
            "```\n实验记录\n```\n\n"
            "<span>原始标记</span>\n\n"
            "[本地文件](file:///tmp/papertrail.md)"
        )
        with library(self.path) as db:
            report = Journal(db, self.path).read_report("week", "2026-12-10")
            edited = save_report_text(
                db, report["report_id"], 0, source, platform="web"
            )
        self.assertEqual(edited["body"], source)
        with library(self.path, readonly=True) as db:
            journal = Journal(db, self.path)
            for exporting in ("", "report"):
                html = journal.calendar(
                    "week", {"date": "2026-12-10", "export": exporting}
                )
                for marker in (
                    "<h4>本期回顾</h4>",
                    "<ul>",
                    "<strong>研究进展</strong>",
                    '<a href="https://example.org/">原文</a>',
                    "<blockquote>",
                    "<table>",
                    "<s>待看</s>",
                    "<pre><code>实验记录",
                    "&lt;span&gt;原始标记&lt;/span&gt;",
                ):
                    self.assertIn(marker, html)
                self.assertNotIn('href="file:', html)

    def test_appearance_defaults_and_persists(self):
        with library(self.path) as db:
            self.assertEqual(activity.settings(db)["color_theme"], "system")
            self.assertEqual(activity.settings(db)["color_palette"], "green")
            for theme in ("dark", "light", "system"):
                activity.save_settings(db, {"color_theme": theme})
                html = page(db, self.path, {"tab": ["settings"]})
                self.assertIn(f'data-theme="{theme}"', html)
                self.assertIn(f'<option value="{theme}" selected>', html)
            with self.assertRaises(ValueError):
                activity.save_settings(db, {"color_theme": "custom"})
            activity.save_settings(db, {"color_palette": "miku"})
            html = page(db, self.path, {"tab": ["settings"]})
            self.assertIn('data-theme="system" data-palette="miku"', html)
            self.assertIn('value="miku" aria-label="初音未来" checked', html)
            self.assertLess(
                html.index('data-swatch="green"'), html.index('data-swatch="miku"')
            )
            with self.assertRaises(ValueError):
                activity.save_settings(db, {"color_palette": "custom"})

    def test_manual_completion_counts_once_without_a_reading_session(self):
        with library(self.path) as db:
            activity.save_settings(db, {"timezone": "Asia/Shanghai"})

            def record(paper, time, event, stage="undiscussed"):
                return capture(
                    db,
                    paper=paper,
                    timestamp=time,
                    cwd=str(self.root),
                    session_id="test",
                    note=event,
                    event_key=event,
                    stage=stage,
                    finished_confirmed=stage == "finished",
                )["paper"]

            manual = record("Manual", "2026-12-06T12:00:00+08:00", "mention A")
            earlier = record("Earlier", "2026-12-06T12:00:00+08:00", "mention B")
            already = record(
                "Already", "2026-12-06T13:00:00+08:00", "done C", "finished"
            )
            before = show(db, manual)
            for paper in (manual, manual, earlier, already):
                set_reading_stage(db, paper, "finished")
            with self.assertRaisesRegex(ValueError, "找不到"):
                set_reading_stage(db, "pt:9999", "finished")
            db.execute(
                "UPDATE activity_events SET at=? WHERE kind='manual_finish'",
                ("2026-12-07T00:30:00+08:00",),
            )
            after = show(db, manual)
            self.assertEqual(after["stage"], "finished")
            self.assertEqual(after["notes"], before["notes"])
            self.assertEqual(after["sessions"], before["sessions"])
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM activity_events WHERE kind='manual_finish'"
                ).fetchone()[0],
                2,
            )
            self.assertIn(
                "手动标记为已读完", Journal(db, self.path).recent({"platform": "web"})
            )
            record(earlier, "2026-12-06T15:00:00+08:00", "done B", "finished")
            record(manual, "2026-12-08T00:01:00+08:00", "done A", "finished")
            model = Journal(db, self.path)
            before_mark = model.report(date(2026, 12, 6), date(2026, 12, 7))
            on_mark = model.report(date(2026, 12, 7), date(2026, 12, 8))
            after_mark = model.report(date(2026, 12, 8), date(2026, 12, 9))
            self.assertEqual(
                {r[0] for r in before_mark["finished"]}, {"Earlier", "Already"}
            )
            self.assertEqual([r[0] for r in on_mark["finished"]], ["Manual"])
            self.assertFalse(on_mark.get("read"))
            self.assertFalse(after_mark.get("finished"))

    def test_explicit_reading_status_preserves_history_and_rejects_old_retries(self):
        with library(self.path) as db:
            params = {"cwd": str(self.root), "session_id": "test", "note": "测试"}
            unread = capture(db, paper="Unread", event_key="unread", **params)["paper"]
            reading = capture(
                db, paper="Reading", event_key="reading", stage="reading", **params
            )["paper"]
            confirmed = capture(db, paper="Confirmed", event_key="before", **params)[
                "paper"
            ]

            set_reading_stage(db, unread, "reading", event_key="start")
            self.assertEqual(show(db, unread)["stage"], "reading")
            set_reading_stage(db, unread, "finished", event_key="first")
            set_reading_stage(db, unread, "undiscussed", event_key="reset")
            set_reading_stage(db, unread, "finished", event_key="first")
            self.assertEqual(show(db, unread)["stage"], "undiscussed")
            self.assertFalse(Journal(db, self.path).first_finished)

            pid = set_reading_stage(db, unread, "finished", event_key="second")
            set_reading_stage(db, unread, "undiscussed", event_key="reset")
            self.assertEqual(show(db, unread)["stage"], "finished")
            self.assertEqual(
                Journal(db, self.path).first_finished[pid]["text"], "手动标记为已读完"
            )

            pid = set_reading_stage(db, reading, "finished")
            db.execute(
                """UPDATE activity_events SET detail=json_object('text','旧手动记录','previous_stage',2)
                   WHERE paper_id=? AND kind='manual_finish'""",
                (pid,),
            )
            set_reading_stage(db, reading, "reading")
            self.assertEqual(show(db, reading)["stage"], "reading")
            self.assertNotIn(pid, Journal(db, self.path).first_finished)

            capture(
                db,
                paper=confirmed,
                event_key="after",
                stage="finished",
                finished_confirmed=True,
                **params,
            )
            notes = show(db, confirmed)["notes"]
            pid = set_reading_stage(db, confirmed, "undiscussed")
            self.assertEqual(show(db, confirmed)["stage"], "undiscussed")
            self.assertEqual(show(db, confirmed)["notes"], notes)
            self.assertEqual(Journal(db, self.path).first_finished[pid]["kind"], "read")
            self.assertIn(
                "由已读完改为未讨论",
                Journal(db, self.path).recent({"action": "manual_stage"}),
            )
            with self.assertRaisesRegex(ValueError, "阅读状态无效"):
                set_reading_stage(db, confirmed, "invalid")

    def test_calendar_boundaries_and_distinct_drilldowns(self):
        with library(self.path) as db:
            activity.save_settings(
                db, {"timezone": "Asia/Shanghai", "week_start": "sunday"}
            )
            defaults = {
                "cwd": str(self.root),
                "session_id": "session",
                "turn_id": "batch",
                "note": "内容",
            }

            def note(paper, ts, key, **kwargs):
                return capture(
                    db, paper=paper, timestamp=ts, event_key=key, **defaults, **kwargs
                )["paper"]

            a = note("A", "2026-12-05T16:02:00Z", "first", recommendation="原因")
            b = note("B", "2026-12-05T16:02:01Z", "second", recommendation="另一原因")
            note(a, "2026-12-06T01:00:00Z", "read", stage="reading")
            note(a, "2026-12-06T01:01:00Z", "again", stage="reading")
            note(a, "2026-12-06T02:00:00Z", "repeat", recommendation="复查")
            note(
                b,
                "2026-12-12T16:00:00Z",
                "future",
                stage="finished",
                finished_confirmed=True,
            )
            model = Journal(db, self.path)
            start, end = period("week", date(2026, 12, 7), "sunday")
            stats = model.report(start, end)
            for key, count in (
                ("added", 2),
                ("first_rec", 2),
                ("repeat", 1),
                ("read", 1),
                ("converted", 1),
                ("finished", 0),
            ):
                self.assertEqual(len(stats.get(key, [])), count, key)
            self.assertEqual(stats["read"][0][1], "/?tab=papers&id=1")
            for view in ("recent", "week", "month", "year", "total"):
                html = page(
                    db,
                    self.path,
                    {
                        "tab": ["journal"],
                        "view": [view],
                        "date": ["2026-12-07"],
                        "metric": ["read"],
                    },
                )
                self.assertIn("日志视图", html)
            self.assertIn("推荐文献 2", model.recent({}))

    def test_historical_record_keeps_ingestion_and_report_period_separate(self):
        with library(self.path) as db:
            activity.save_settings(db, {"timezone": "Asia/Shanghai"})
        args = {
            "paper": "历史记录样例",
            "cwd": str(self.root),
            "session_id": "s",
            "event_key": "old",
            "note": "旧讨论",
            "stage": "reading",
            "occurred_at": "2021-01-01",
        }
        record = {"name": "record", "arguments": args}
        first = call(self.path, record)
        original = call(
            self.path, {"name": "show", "arguments": {"paper": first["paper"]}}
        )["notes"][0]
        self.assertFalse(call(self.path, record)["created"])
        with self.assertRaisesRegex(ValueError, "讨论时间"):
            call(
                self.path,
                {
                    "name": "record",
                    "arguments": args
                    | {"event_key": "bad", "occurred_at": "2021-01-01T01:00:00"},
                },
            )
        with library(self.path, readonly=True) as db:
            note = show(db, first["paper"])["notes"][0]
            self.assertEqual(note, original)
            self.assertEqual(note["occurred_at"], "2020-12-31T16:00:00+00:00")
            self.assertGreater(note["ingested_at"], note["occurred_at"])
            report = Journal(db, self.path)
            for view in ("week", "month", "year"):
                self.assertEqual(
                    report.read_report(view, "2021-01-01")["metrics"]["started"][
                        "count"
                    ],
                    1,
                )
                self.assertEqual(
                    report.read_report(view)["metrics"]["started"]["count"], 0
                )
            html = report.recent({"action": "read"})
            self.assertIn("原讨论于 2021-01-01 00:00", html)
            self.assertIn(report.now.isoformat(), html)
        with library(self.path) as db:
            set_reading_stage(db, first["paper"], "undiscussed")
            capture(
                db,
                **(
                    args
                    | {
                        "paper": first["paper"],
                        "event_key": "second-old",
                        "stage": "finished",
                        "finished_confirmed": True,
                    }
                ),
            )
            self.assertEqual(show(db, first["paper"])["stage"], "undiscussed")

    def test_pdf_and_translation_prefs_for_both_platforms(self):
        for platform in ("codex", "dsh"):
            with self.subTest(platform=platform), patch("attachments.fill_metadata"):
                p = self.root / (platform + ".sqlite3")
                doc = self.root / (platform + ".pdf")
                pdf(doc, b"<< /Title (Local paper) >>")

                def invoke(tool, db_path=p, agent_platform=platform, **args):
                    return call(
                        db_path, {"name": tool, "arguments": args}, agent_platform
                    )

                with library(p) as db:
                    activity.save_settings(
                        db,
                        {
                            "archive_pdf": False,
                            "translate": False,
                            "recommendations": False,
                        },
                    )
                obs = {
                    "session_id": "reader",
                    "event_key": "pdf",
                    "cwd": str(self.root),
                    "note": "PDF",
                }
                self.assertIn(
                    "skipped",
                    invoke("record", paper="Fallback", recommendation="原因", **obs),
                )
                pid = invoke("record", paper=str(doc), pdf_path=str(doc), **obs)[
                    "paper"
                ]
                self.assertFalse(list(archive_directory(p).glob("*.pdf")))
                abstract = {
                    "paper": pid,
                    "original": "Original.",
                    "source": "PDF",
                    "translation": "译文",
                }
                self.assertFalse(invoke("set_abstract", **abstract)["translated"])
                with library(p) as db:
                    activity.save_settings(db, {"archive_pdf": True, "translate": True})
                unknown = self.root / (platform + "-retry.pdf")
                with self.assertRaises(FileNotFoundError):
                    invoke(
                        "record",
                        paper=pid,
                        pdf_path=str(unknown),
                        **(obs | {"event_key": "retry"}),
                    )
                unknown.write_bytes(doc.read_bytes())
                for _ in range(2):
                    invoke(
                        "record",
                        paper=pid,
                        pdf_path=str(unknown),
                        **(obs | {"event_key": "retry"}),
                    )
                self.assertTrue(invoke("set_abstract", **abstract)["translated"])
                with library(p) as db:
                    self.assertEqual(
                        [
                            tuple(r)
                            for r in db.execute(
                                "SELECT status FROM activity_events WHERE kind='pdf'"
                            )
                        ],
                        [("ok",)],
                    )
                    self.assertEqual(len(Journal(db, p).overview()["pdfs"]), 1)
                    activity.save_settings(db, {"abstract_language": "translation"})
                    self.assertIn('data-abstract="original" hidden', page(db, p, {}))
                    with self.assertRaises(ValueError):
                        activity.save_settings(db, {"timezone": "Mars/Station"})
