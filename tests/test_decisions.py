"""群决策账本：句式识别、问句过滤、确认标记和去重。"""

import unittest

from botlib import decisions


class FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def events_since(self, since=0, **_kwargs):
        return [row for row in self.rows if float(row.get("ts") or 0) >= since]


NOW = 1_800_000_000


def row(sender, text, offset):
    return {"sender": sender, "text": text, "ts": NOW + offset, "role": "user"}


class DecisionTests(unittest.TestCase):
    def test_recognizes_decision(self):
        store = FakeStore([row("老板", "那就定周五发版", 0)])
        items = decisions.collect(store, days=2, now=NOW + 100)
        self.assertEqual(len(items), 1)
        self.assertIn("周五发版", items[0]["text"])
        self.assertFalse(items[0]["confirmed"])

    def test_ignores_question(self):
        store = FakeStore([row("小夏", "那就定了吗？", 0)])
        self.assertEqual(decisions.collect(store, days=2, now=NOW + 100), [])

    def test_ignores_hedging_sentence(self):
        store = FakeStore([row("小夏", "我觉得可以定一下方案", 0)])
        self.assertEqual(decisions.collect(store, days=2, now=NOW + 100), [])

    def test_confirmation_marks_decision(self):
        store = FakeStore([
            row("老板", "就按 A 方案来", 0),
            row("小夏", "好", 60),
        ])
        items = decisions.collect(store, days=2, now=NOW + 200)
        self.assertTrue(items[0]["confirmed"])
        self.assertEqual(items[0]["confirmers"], ["小夏"])

    def test_same_speaker_is_not_confirmation(self):
        store = FakeStore([
            row("老板", "就按 A 方案来", 0),
            row("老板", "好", 30),
        ])
        items = decisions.collect(store, days=2, now=NOW + 100)
        self.assertFalse(items[0]["confirmed"])

    def test_late_reply_is_not_confirmation(self):
        store = FakeStore([
            row("老板", "就按 A 方案来", 0),
            row("小夏", "好", 3600),
        ])
        items = decisions.collect(store, days=2, now=NOW + 4000)
        self.assertFalse(items[0]["confirmed"])

    def test_duplicate_decision_merges(self):
        store = FakeStore([
            row("老板", "那就定周五发版", 0),
            row("小夏", "那就定周五发版", 30),
        ])
        items = decisions.collect(store, days=2, now=NOW + 100)
        self.assertEqual(len(items), 1)
        self.assertEqual(sorted(items[0]["senders"]), sorted(["老板", "小夏"]))

    def test_render_marks_status(self):
        store = FakeStore([row("老板", "结论是下周一上线", 0)])
        items = decisions.collect(store, days=2, now=NOW + 60)
        text = decisions.render(items, "产品群")
        self.assertIn("待确认", text)
        self.assertIn("下周一上线", text)

    def test_render_empty(self):
        self.assertIn("还没有", decisions.render([], "产品群"))

    def test_relevant_matches_keyword(self):
        store = FakeStore([
            row("老板", "就按报价单 B 来", 0),
            row("老板", "结论是周五发版", 10),
        ])
        hits = decisions.relevant(store, "报价", days=30, now=NOW + 100)
        self.assertEqual(len(hits), 1)
        self.assertIn("报价单", hits[0]["text"])


class ConflictTests(unittest.TestCase):
    def test_same_topic_different_time_is_conflict(self):
        store = FakeStore([
            row("老板", "那就定周五发版", 0),
            row("小夏", "好", 60),
            row("老板", "那就定周四发版", 7200),
            row("小夏", "好", 7260),
        ])
        items = decisions.conflicts(store, days=3, now=NOW + 8000)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["before"]["text"], "周五发版")
        self.assertEqual(items[0]["after"]["text"], "周四发版")

    def test_within_30_minutes_is_not_conflict(self):
        store = FakeStore([
            row("老板", "那就定周五发版", 0),
            row("老板", "那就定周四发版", 600),
        ])
        self.assertEqual(decisions.conflicts(store, days=3, now=NOW + 1200), [])

    def test_unrelated_topics_are_not_conflict(self):
        store = FakeStore([
            row("老板", "那就定周五发版", 0),
            row("老板", "结论是下周一上线", 7200),
        ])
        self.assertEqual(decisions.conflicts(store, days=3, now=NOW + 8000), [])

    def test_duplicate_wording_is_not_conflict(self):
        store = FakeStore([
            row("老板", "那就定周五发版", 0),
            row("小夏", "那就定周五发版", 7200),
        ])
        self.assertEqual(decisions.conflicts(store, days=3, now=NOW + 8000), [])

    def test_render(self):
        store = FakeStore([
            row("老板", "那就定周五发版", 0),
            row("老板", "那就定周四发版", 7200),
        ])
        items = decisions.conflicts(store, days=3, now=NOW + 8000)
        text = decisions.render_conflicts(items)
        self.assertIn("周五发版", text)
        self.assertIn("周四发版", text)


if __name__ == "__main__":
    unittest.main()
