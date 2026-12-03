import json
import os
import tempfile
import time
import unittest

from botlib import glance, kb, notice


class GlanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = kb.KnowledgeBase(os.path.join(self.tmp.name, "kb.json"))
        self.notices = notice.NoticeBook(os.path.join(self.tmp.name, "notices.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_returns_blank(self):
        self.assertEqual(glance.build(chat_key="group:a"), "")

    def test_kb_section(self):
        self.kb.learn("报名", "找群主拿报名表", chat_key="group:a")
        text = glance.build(kb=self.kb, chat_key="group:a")
        self.assertIn("群知识库", text)
        self.assertIn("找群主拿报名表", text)

    def test_notice_section(self):
        self.notices.add("group:a", "公告：本周五发版，记得提前合并分支。", sender="群主")
        text = glance.build(notices=self.notices, chat_key="group:a")
        self.assertIn("最新公告", text)
        self.assertIn("本周五发版", text)

    def test_other_chat_isolated(self):
        self.kb.learn("报名", "找群主拿报名表", chat_key="group:a")
        self.assertEqual(glance.build(kb=self.kb, chat_key="group:b"), "")

    def test_global_kb_visible_everywhere(self):
        self.kb.learn("群规", "禁止广告", chat_key="")
        text = glance.build(kb=self.kb, chat_key="group:x")
        self.assertIn("禁止广告", text)

    def test_char_limit(self):
        for i in range(40):
            self.kb.learn(f"条目{i}", "内容" * 40, chat_key="group:a")
        text = glance.build(kb=self.kb, chat_key="group:a", max_chars=200)
        self.assertLessEqual(len(text), 200)

    def test_broken_book_does_not_raise(self):
        class Broken:
            def list(self, _key=""):
                raise RuntimeError("boom")

            def latest(self, _key):
                raise RuntimeError("boom")

        text = glance.build(kb=Broken(), notices=Broken(), chat_key="group:a")
        self.assertEqual(text, "")


if __name__ == "__main__":
    unittest.main()
