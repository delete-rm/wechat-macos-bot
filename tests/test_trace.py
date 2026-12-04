import os
import tempfile
import unittest

from botlib import trace


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "trace.jsonl")
        self.book = trace.Trace(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_blocks_are_lengths_only(self):
        data = trace.prompt_blocks(
            persona="你是群友",
            memory_text="昨天聊了发版",
            incoming="今天发版吗",
            images=1,
        )
        labels = [block["label"] for block in data["blocks"]]
        self.assertIn("人设", labels)
        self.assertIn("本轮消息", labels)
        self.assertEqual(data["images"], 1)
        self.assertGreater(data["total_chars"], 0)
        self.assertNotIn("昨天", str(data))

    def test_zero_blocks_are_omitted(self):
        data = trace.prompt_blocks(persona="x", incoming="y")
        for block in data["blocks"]:
            self.assertGreater(block["chars"], 0)

    def test_add_and_recent_newest_first(self):
        self.book.add({"key": "a", "total_chars": 10})
        self.book.add({"key": "b", "total_chars": 20})
        rows = self.book.recent(10)
        self.assertEqual([row["key"] for row in rows], ["b", "a"])
        self.assertTrue(rows[0]["ts"])

    def test_summary_average(self):
        self.book.add({
            "blocks": [{"label": "记忆", "chars": 100}, {"label": "历史", "chars": 300}],
            "model_ms": 1000,
        })
        self.book.add({
            "blocks": [{"label": "记忆", "chars": 200}],
            "model_ms": 3000,
        })
        data = self.book.summary()
        self.assertEqual(data["turns"], 2)
        self.assertEqual(data["avg_blocks"]["记忆"], 150)
        self.assertEqual(data["avg_model_ms"], 2000)
        self.assertEqual(data["slowest_ms"], 3000)

    def test_corrupt_line_is_skipped(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write('{"key":"ok"}\nnot json\n')
        rows = self.book.recent(10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["key"], "ok")

    def test_clear(self):
        self.book.add({"key": "a"})
        self.assertTrue(self.book.clear())
        self.assertEqual(self.book.recent(), [])


if __name__ == "__main__":
    unittest.main()
