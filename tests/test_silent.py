import os
import tempfile
import time
import unittest

from botlib import brain, silent


class SilentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = brain.Brain(self.tmp.name)
        self.key = "group:s@chatroom"
        self.now = time.time()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, sender, text, offset):
        self.store.index(self.key, {
            "role": "user", "sender": sender, "text": text,
            "ts": self.now + offset, "message_id": f"m-{sender}-{offset}",
        })

    def test_silent_sorted_first(self):
        self.add("活跃", "今天聊了很多", -600)
        self.add("安静", "很久以前说过一次", -20 * 86400)
        data = silent.build(self.store, self.key, days=30, now=self.now)
        self.assertEqual(data["rows"][0]["name"], "安静")
        self.assertGreater(data["rows"][0]["silent_days"], data["rows"][1]["silent_days"])

    def test_wxid_hidden(self):
        self.add("wxid_secret", "在吗", -600)
        data = silent.build(self.store, self.key, days=30, now=self.now)
        self.assertEqual(data["rows"], [])

    def test_empty(self):
        data = silent.build(self.store, self.key, days=30, now=self.now)
        self.assertEqual(data["rows"], [])
        self.assertIn("还没有", silent.render(data))

    def test_only_active_before(self):
        self.add("说过一次", "hi", -20 * 86400)
        self.add("常说话", "hi", -20 * 86400)
        for i in range(4):
            self.add("常说话", f"第{i}次", -600 - i)
        data = silent.build(
            self.store, self.key, days=30, now=self.now, only_active_before=True
        )
        names = [row["name"] for row in data["rows"]]
        self.assertIn("常说话", names)
        self.assertNotIn("说过一次", names)

    def test_render_limit(self):
        for i in range(20):
            self.add(f"人{i}", "hi", -20 * 86400 + i)
        data = silent.build(self.store, self.key, days=30, now=self.now, limit=50)
        text = silent.render(data, limit=5)
        self.assertIn("另有", text)


if __name__ == "__main__":
    unittest.main()
