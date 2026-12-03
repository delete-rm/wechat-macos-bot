import os
import tempfile
import time
import unittest

from botlib import arbitrate
from botlib import brain


class ParseRequestTests(unittest.TestCase):
    def test_two_names(self):
        self.assertEqual(
            arbitrate.parse_request("帮我评评理 @小王 @小李 谁对"), ["小王", "小李"]
        )

    def test_needs_two(self):
        self.assertIsNone(arbitrate.parse_request("帮我评评理 @小王"))

    def test_not_a_request(self):
        self.assertIsNone(arbitrate.parse_request("@小王 @小李 晚上吃啥"))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = brain.Brain(self.tmp.name)
        self.key = "group:arg@chatroom"
        now = time.time()
        rows = [
            ("小王", "这个方案周五肯定做不完，别硬上", now - 300),
            ("小李", "周五可以先上核心功能，周末再补", now - 280),
            ("小王", "核心功能也要测两天，周五上太冒险", now - 240),
            ("小李", "那你说什么时候上，不能一直拖", now - 200),
        ]
        for who, text, ts in rows:
            self.store.index(self.key, {
                "role": "user", "sender": who, "text": text, "ts": ts,
                "message_id": f"m-{ts}",
            })

    def tearDown(self):
        self.tmp.cleanup()

    def test_gather_and_render(self):
        data, _rows = arbitrate.gather(
            self.store, self.key, [("小王", "小王"), ("小李", "小李")]
        )
        self.assertEqual(len(data["小王"]), 2)
        text = arbitrate.render("小王", "小李", data["小王"], data["小李"])
        self.assertIn("不判对错", text)
        self.assertIn("【小王】", text)
        self.assertIn("周五", text)

    def test_empty_side(self):
        text = arbitrate.render("小王", "路人", [], [])
        self.assertIn("没有留下可引用的原话", text)

    def test_no_verdict_words(self):
        data, _rows = arbitrate.gather(
            self.store, self.key, [("小王", "小王"), ("小李", "小李")]
        )
        text = arbitrate.render("小王", "小李", data["小王"], data["小李"])
        for word in ("你错了", "他是对的", "应该道歉"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
