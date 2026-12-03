import os
import tempfile
import time
import unittest

from botlib import brain, guide, kb


CHAT = "group:guide@chatroom"
OTHER = "group:other@chatroom"
CANNED = "怎么报名？"
ANSWER = "找群主拉你进报名表"


class GuideTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_guide_")
        self.store = brain.Brain(self.dir)
        self.book = kb.KnowledgeBase(os.path.join(self.dir, "kb.json"))
        self.now = time.time()

    def _seed_faq(self):
        for index in range(3):
            self.store.index(CHAT, {
                "chat_name": "周末群", "role": "user", "sender": f"人{index}",
                "text": CANNED, "ts": self.now - 3600 + index * 10,
                "message_id": f"q{index}",
            })
            self.store.index(CHAT, {
                "chat_name": "周末群", "role": "user", "sender": "老王",
                "text": ANSWER, "ts": self.now - 3500 + index * 10,
                "message_id": f"a{index}",
            })

    def test_kb_rules_come_first(self):
        self.book.learn("群规", "禁止广告", chat_key=CHAT)
        self._seed_faq()
        result = guide.build(self.store, self.book, chat_key=CHAT, now=self.now)
        self.assertIn("群规与固定信息", result["text"])
        self.assertIn("禁止广告", result["text"])
        self.assertGreaterEqual(result["stats"]["kb"], 1)

    def test_faq_section_only_from_same_chat(self):
        self.book.learn("群规", "禁止广告", chat_key=CHAT)
        self._seed_faq()
        result = guide.build(self.store, self.book, chat_key=CHAT, now=self.now)
        self.assertIn("新人常问", result["text"])
        self.assertIn("报名", result["text"])

    def test_other_chat_kb_not_leaked(self):
        self.book.learn("群规", "隔壁群的秘密规则", chat_key=OTHER)
        self.book.learn("群规", "禁止广告", chat_key=CHAT)
        result = guide.build(self.store, self.book, chat_key=CHAT, now=self.now)
        self.assertNotIn("隔壁群的秘密规则", result["text"])

    def test_empty_group_gets_helpful_message(self):
        result = guide.build(self.store, self.book, chat_key=CHAT, now=self.now)
        self.assertIn("还没有可用的群规", result["text"])
        self.assertIn("记住", result["text"])
        self.assertEqual(result["sections"], [])

    def test_limits_kb_items(self):
        for index in range(20):
            self.book.learn(f"规则{index}", f"内容{index}", chat_key=CHAT)
        result = guide.build(self.store, self.book, chat_key=CHAT, now=self.now)
        self.assertLessEqual(result["stats"]["kb"], guide.MAX_KB)
        self.assertLessEqual(result["text"].count("\n- "), guide.MAX_KB
                             + guide.MAX_FAQ + guide.MAX_DECISIONS)

    def test_broken_store_does_not_crash(self):
        class Broken:
            def events_since(self, *args, **kwargs):
                raise RuntimeError("boom")

        result = guide.build(Broken(), self.book, chat_key=CHAT, now=self.now)
        self.assertIn("新人指南", result["text"])


if __name__ == "__main__":
    unittest.main()
