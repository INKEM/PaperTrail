import struct
import sys
import unittest
import zlib
from base64 import b64encode
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))

import figures
import test_comparisons
from library import library, show
from server import call, handle
from web import figure_markup


def png():
    def chunk(name, payload):
        prefix = struct.pack(">I", len(payload)) + name
        return prefix + payload + struct.pack(">I", zlib.crc32(name + payload))

    return b64encode(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x19\x60\x5a"))
        + chunk(b"IEND", b"")
    ).decode()


class FigureTests(unittest.TestCase):
    setUp = test_comparisons.ComparisonTests.setUp
    save = test_comparisons.ComparisonTests.save

    def test_figure_legend_uses_only_caption_and_source(self):
        figure = {"id": "0" * 32, "filename": "source.png", "caption": "", "source": ""}
        self.assertNotIn("figcaption", figure_markup(figure))
        self.assertNotIn("source.png", figure_markup(figure | {"source": "图 2"}))
        self.assertIn(
            "<figcaption><small>图 2</small></figcaption>",
            figure_markup(figure | {"source": "图 2"}),
        )
        self.assertIn(
            "<figcaption>实验轨迹</figcaption>",
            figure_markup(figure | {"caption": "实验轨迹"}),
        )

    def test_images_survive_card_revisions_and_duplicate_bytes(self):
        card = self.save()
        with library(self.db) as db:
            figure = figures.store(db, png(), "one.png", "first caption")
            other = figures.store(db, png(), "two.png", "second caption")
            self.assertNotEqual(figure["id"], other["id"])
            self.assertEqual(
                db.execute("SELECT count(*) FROM figure_bytes").fetchone()[0], 1
            )
            targets = list(figures.targets(db, card["id"]).values())
            dimension, point = targets[:2]
            figures.replace_placements(
                db,
                card["id"],
                [
                    {"id": figure["id"], "target": dimension["key"]},
                    {"id": other["id"], "target": point["key"]},
                ],
            )
        self.save(expected_revision=1, event_key="2", overview="new overview")
        with library(self.db, readonly=True) as db:
            result = show(db, "pt:1")["comparisons"][0]
            self.assertTrue(all(f["location"] for f in result["figures"]))
        dimensions = [*self.doc["dimensions"]]
        first = dimensions[0]
        dimensions[0] = first | {
            "points": [first["points"][0] | {"claim": "updated"}, *first["points"][1:]]
        }
        self.save(expected_revision=2, event_key="3", dimensions=dimensions)
        with library(self.db, readonly=True) as db:
            result = show(db, "pt:2")["comparisons"][0]
            self.assertTrue(result["figures"][0]["location"])
            self.assertIsNone(result["figures"][1]["location"])
            self.assertEqual(result["figures"][1]["caption"], "second caption")

    def test_mcp_read_and_reject_cross_library_references(self):
        stored = call(
            self.db,
            {"name": "store_figure", "arguments": {"encoded": png(), "source": "图 2"}},
        )
        params = {"name": "read_figure", "arguments": {"figure_id": stored["id"]}}
        request = {"id": 1, "method": "tools/call", "params": params}
        item = handle(self.db, request)["result"]["content"][0]
        self.assertEqual(
            item, {"type": "image", "mimeType": "image/png", "data": png()}
        )
        other = self.db.with_name("other")
        self.assertTrue(handle(other, request)["result"]["isError"])
        with self.assertRaisesRegex(ValueError, "本库"):
            call(
                other,
                {
                    "name": "record",
                    "arguments": {
                        "paper": "Another paper",
                        "cwd": self.doc["cwd"],
                        "note": stored["marker"],
                        "session_id": "test",
                        "event_key": "other",
                        "category": "method",
                    },
                },
            )
        with library(self.db) as db, self.assertRaisesRegex(ValueError, "PNG"):
            figures.store(db, b64encode(b"<svg/>").decode())
