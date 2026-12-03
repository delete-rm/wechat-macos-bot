import os
import tempfile
import time
import unittest

from botlib import bulletin, decisions, kb, notice


class BulletinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = time.time()
        self.key = "group:b@chatroom"

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty(self):
        data = bulletin.build(chat_key=self.key, now=self.now)
        self.assertEqual(data["text"], "")

    def test_confirmed_decision_only(self):
        class Fake:
            def collect(self, **_kwargs):
                return [
                    {"text": "周五发版", "confirmed": True, "senders": ["老板"], "when": "12-01"},
                    {"text": "可能换方案", "confirmed": False, "senders": ["小李"], "when": "12-02"},
                ]

        data = bulletin.build(decisions=Fake(), chat_key=self.key, now=self.now)
        self.assertIn("周五发版", data["text"])
        self.assertNotIn("可能换方案", data["text"])

    def test_kb_recent_only(self):
        book = kb.KnowledgeBase(os.path.join(self.tmp.name, "kb.json"))
        book.learn("报名", "找群主拿报名表", chat_key=self.key)
        data = bulletin.build(kb=book, chat_key=self.key, now=self.now)
        self.assertIn("报名", data["text"])
        self.assertIn("找群主拿报名表", data["text"])

    def test_has_title_and_date(self):
        book = kb.KnowledgeBase(os.path.join(self.tmp.name, "kb.json"))
        book.learn("规则", "禁止广告", chat_key=self.key)
        data = bulletin.build(kb=book, chat_key=self.key, now=self.now, title="本周公告")
        self.assertTrue(data["text"].startswith("【本周公告】"))

    def test_notice_only_not_duplicated(self):
        book = notice.NoticeBook(os.path.join(self.tmp.name, "n.json"))
        book.add(self.key, "公告：周六团建\n九点集合\n带身份证\n不要迟到", ts=self.now - 60)
        data = bulletin.build(notices=book, chat_key=self.key, now=self.now)
        self.assertIn("其他", data["text"])


if __name__ == "__main__":
    unittest.main()
