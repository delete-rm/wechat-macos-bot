"""用量账本：记账、汇总、按模型拆分、每日曲线与预算。"""

import os
import tempfile
import time
import unittest

from botlib import usage


CFG = {
    "usage_input_price": 1.0,
    "usage_output_price": 2.0,
}


class UsageBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = usage.UsageBook(os.path.join(self.tmp.name, "usage.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_cost_of(self):
        cost = usage.cost_of(CFG, "m", 1_000_000, 500_000)
        self.assertAlmostEqual(cost, 2.0, places=6)

    def test_record_and_summary(self):
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 500}, "m")
        self.book.record(CFG, {"input_tokens": 2000, "output_tokens": 1000}, "m")
        summary = self.book.summary()
        self.assertEqual(summary["calls"], 2)
        self.assertEqual(summary["prompt_tokens"], 3000)
        self.assertEqual(summary["completion_tokens"], 1500)
        self.assertAlmostEqual(summary["cost"], 0.006, places=6)
        self.assertEqual(summary["failed"], 0)

    def test_failure_recorded(self):
        self.book.record(CFG, {}, "m", ok=False, ms=120)
        summary = self.book.summary()
        self.assertEqual(summary["calls"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["cost"], 0.0)

    def test_summary_scopes_to_chat(self):
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 0},
                         "m", chat_key="group:a")
        self.book.record(CFG, {"prompt_tokens": 3000, "completion_tokens": 0},
                         "m", chat_key="group:b")
        only_a = self.book.summary(chat_key="group:a")
        self.assertEqual(only_a["prompt_tokens"], 1000)
        rows = self.book.by_chat()
        self.assertEqual({row["chat_key"] for row in rows}, {"group:a", "group:b"})

    def test_ignores_empty_usage(self):
        self.assertEqual(self.book.record(CFG, {}, "m"), 0.0)
        self.assertEqual(self.book.summary()["calls"], 0)

    def test_by_model(self):
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 0}, "a")
        self.book.record(CFG, {"prompt_tokens": 500, "completion_tokens": 0}, "b")
        rows = self.book.by_model()
        self.assertGreaterEqual(len(rows), 2)
        self.assertEqual({row["model"] for row in rows}, {"a", "b"})

    def test_per_model_price_override(self):
        cfg = {"usage_prices": {"*": {"input": 1, "output": 1},
                                "cheap": {"input": 0.5, "output": 0.5}}}
        self.assertAlmostEqual(usage.cost_of(cfg, "cheap", 1_000_000, 0), 0.5)
        self.assertAlmostEqual(usage.cost_of(cfg, "other", 1_000_000, 0), 1.0)

    def test_daily_buckets(self):
        now = time.time()
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 0}, "m", now=now)
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 0}, "m",
                         now=now - 86400)
        rows = self.book.daily(days=3)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum(row["calls"] for row in rows), 2)

    def test_prune_keeps_recent(self):
        now = time.time()
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 0}, "m", now=now)
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 0}, "m",
                         now=now - 500 * 86400)
        self.book.prune(keep_days=400)
        self.assertEqual(self.book.summary()["calls"], 1)

    def test_today_and_budget(self):
        budget = 0.01
        cfg = dict(CFG, usage_daily_budget=budget)
        self.book.record(cfg, {"prompt_tokens": 2000, "completion_tokens": 1000}, "m")
        spent = usage.today_cost(self.book)
        self.assertAlmostEqual(spent, 0.004, places=6)
        self.assertLess(spent, budget)
        self.book.record(cfg, {"prompt_tokens": 8000, "completion_tokens": 4000}, "m")
        self.assertGreater(usage.today_cost(self.book), budget)

    def test_csv_report_has_no_prompt_text(self):
        self.book.record(CFG, {"prompt_tokens": 1000, "completion_tokens": 500},
                         "m", chat_key="group:a")
        text = usage.csv_report(self.book, days=7)
        lines = [line for line in text.strip().splitlines() if line]
        self.assertEqual(len(lines), 2)
        self.assertIn("prompt_tokens", lines[0])
        self.assertIn("group:a", lines[1])
        self.assertIn("0.002000", lines[1])


if __name__ == "__main__":
    unittest.main()
