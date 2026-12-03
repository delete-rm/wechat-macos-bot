import os
import tempfile
import time
import unittest

from botlib import handoff


class FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def events_since(self, since, chat_key="", limit=20000, max_chars=400):
        return [row for row in self.rows if row.get("chat_key") == chat_key]


def row(event_id, text, *, sender="阿明", ts=None, role="user", key="group:g1"):
    return {
        "id": event_id,
        "chat_key": key,
        "chat_name": "周末群",
        "sender": sender,
        "text": text,
        "ts": time.time() if ts is None else ts,
        "role": role,
        "when": "12-04 02:10",
    }


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_handoff_")
        self.book = handoff.HandoffBook(os.path.join(self.dir, "handoff.json"))
        self.now = time.time()

    def test_collects_only_unanswered_questions(self):
        store = FakeStore([
            row(1, "周六几点集合？"),
            row(2, "有人知道怎么报名吗？", sender="小夏"),
            # 同一个人追问不算「别人替我答了」；第一条被小夏接上，所以只剩第二条。
            row(3, "就是那个报名表", sender="小夏"),
        ])
        text, items = handoff.collect(store, self.book, "group:g1", now=self.now)
        self.assertEqual([item["id"] for item in items], [2])
        self.assertIn("怎么报名", text)
        self.assertIn("还没人接", text)

    def test_same_question_only_injected_once(self):
        store = FakeStore([row(1, "周六几点集合？")])
        first, items = handoff.collect(store, self.book, "group:g1", now=self.now)
        self.assertTrue(first)
        self.assertEqual(len(items), 1)
        second, more = handoff.collect(store, self.book, "group:g1", now=self.now)
        self.assertEqual(second, "")
        self.assertEqual(more, [])

    def test_other_chat_does_not_leak(self):
        store = FakeStore([
            row(1, "这也太晚了吧？", key="group:other"),
            row(2, "这个怎么弄？", key="group:g1"),
        ])
        text, items = handoff.collect(store, self.book, "group:g1", now=self.now)
        self.assertEqual([item["id"] for item in items], [2])
        self.assertNotIn("这也太晚", text)

    def test_answered_by_bot_is_skipped(self):
        store = FakeStore([
            row(1, "这个能修吗？"),
            row(2, "能，我看了", sender="bot", role="bot"),
        ])
        text, items = handoff.collect(store, self.book, "group:g1", now=self.now)
        self.assertEqual((text, items), ("", []))

    def test_limits_items(self):
        store = FakeStore([
            row(index, f"问题 {index} 怎么办？", ts=self.now - 3600 + index)
            for index in range(1, 10)
        ])
        text, items = handoff.collect(
            store, self.book, "group:g1", now=self.now, max_items=3
        )
        self.assertEqual(len(items), 3)
        self.assertEqual(text.count("- 阿明"), 3)

    def test_forget_allows_reinject(self):
        store = FakeStore([row(1, "几点开始？")])
        handoff.collect(store, self.book, "group:g1", now=self.now)
        self.book.forget([1])
        text, items = handoff.collect(store, self.book, "group:g1", now=self.now)
        self.assertEqual([item["id"] for item in items], [1])
        self.assertTrue(text)

    def test_broken_state_file_falls_back(self):
        path = os.path.join(self.dir, "broken.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        book = handoff.HandoffBook(path)
        text, items = handoff.collect(
            FakeStore([row(1, "在吗？")]), book, "group:g1", now=self.now
        )
        self.assertEqual(len(items), 1)
        self.assertTrue(text)

    def test_empty_chat_key_returns_nothing(self):
        store = FakeStore([row(1, "在吗？")])
        self.assertEqual(handoff.collect(store, self.book, "", now=self.now), ("", []))


if __name__ == "__main__":
    unittest.main()
