import os
import tempfile
import time
import unittest

from botlib import agenda, brain, decisions


class AgendaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = brain.Brain(self.tmp.name)
        self.key = "group:agenda@chatroom"
        self.now = time.time()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, sender, text, *, offset=-3600, message_id=None):
        self.store.index(self.key, {
            "role": "user", "sender": sender, "text": text,
            "ts": self.now + offset, "message_id": message_id or f"m-{offset}",
        })

    def test_empty(self):
        data = agenda.build(self.store, self.key, now=self.now)
        self.assertEqual(data["text"], "")
        self.assertEqual(data["counts"], {
            "decisions": 0, "broken": 0, "questions": 0, "followups": 0,
        })

    def test_decisions_section(self):
        self.add("老板", "那就定周五发版", offset=-3000)
        self.add("小李", "好", offset=-2900)
        data = agenda.build(self.store, self.key, now=self.now)
        self.assertIn("已经定下来的", data["text"])
        self.assertIn("周五发版", data["text"])
        self.assertGreaterEqual(data["counts"]["decisions"], 1)

    def test_unanswered_question_section(self):
        self.add("小夏", "报名表在哪里拿？", offset=-1800, message_id="q1")
        data = agenda.build(self.store, self.key, now=self.now)
        self.assertIn("还没人接的问题", data["text"])

    def test_sections_capped(self):
        for i in range(30):
            self.add("老板", f"那就定周{i % 5 + 1}发版", offset=-3000 - i * 10,
                     message_id=f"d{i}")
        data = agenda.build(self.store, self.key, now=self.now)
        self.assertLessEqual(data["counts"]["decisions"], agenda.MAX_DECISIONS)

    def test_other_chat_not_mixed(self):
        other = "group:other@chatroom"
        self.store.index(other, {
            "role": "user", "sender": "别人", "text": "那就定周一发版",
            "ts": self.now - 3000, "message_id": "x1",
        })
        data = agenda.build(self.store, self.key, now=self.now)
        self.assertNotIn("周一发版", data["text"])


if __name__ == "__main__":
    unittest.main()
