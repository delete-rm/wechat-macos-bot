"""群知识库：记住/忘掉解析、检索打分、覆盖与落盘。"""

import os
import tempfile
import unittest

from botlib import kb


class ParseTests(unittest.TestCase):
    def test_learn_with_title(self):
        data = kb.parse_learn("记住 发版：每周五下午发版")
        self.assertEqual(data["title"], "发版")
        self.assertIn("每周五", data["body"])

    def test_learn_without_title(self):
        data = kb.parse_learn("记一下 群里的报到时间是每天早上九点")
        self.assertIn("报到时间", data["title"])
        self.assertIn("九点", data["body"])

    def test_learn_ignores_normal_chat(self):
        self.assertIsNone(kb.parse_learn("我记住你说的了"))
        self.assertIsNone(kb.parse_learn("记住"))

    def test_forget(self):
        self.assertEqual(kb.parse_forget("忘掉 发版"), "发版")
        self.assertEqual(kb.parse_forget("今天天气不错"), "")


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "kb.json")
        self.book = kb.KnowledgeBase(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_learn_and_find(self):
        self.book.learn("发版", "每周五下午四点发版", chat_key="group:a")
        hit = self.book.find("什么时候发版？", chat_key="group:a")
        self.assertIsNotNone(hit)
        self.assertIn("周五", hit["body"])

    def test_find_does_not_cross_chat(self):
        self.book.learn("发版", "每周五发版", chat_key="group:a")
        self.assertIsNone(self.book.find("什么时候发版", chat_key="group:b"))

    def test_global_knowledge_visible_everywhere(self):
        self.book.learn("称呼", "叫我小明就行", chat_key="")
        self.assertIsNotNone(self.book.find("怎么称呼你", chat_key="group:b"))

    def test_same_title_overwrites(self):
        self.book.learn("发版", "周五发版", chat_key="group:a")
        self.book.learn("发版", "改成周四发版", chat_key="group:a")
        items = self.book.list(chat_key="group:a")
        self.assertEqual(len(items), 1)
        self.assertIn("周四", items[0]["body"])

    def test_forget_by_title(self):
        self.book.learn("发版", "周五发版")
        self.assertTrue(self.book.forget("发版"))
        self.assertEqual(self.book.list(), [])

    def test_persist(self):
        self.book.learn("发版", "周五发版")
        again = kb.KnowledgeBase(self.path)
        self.assertEqual(len(again.list()), 1)

    def test_broken_file_recovers(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("坏掉")
        self.assertEqual(kb.KnowledgeBase(self.path).list(), [])

    def test_low_overlap_returns_none(self):
        self.book.learn("发版", "每周五下午四点发版", chat_key="group:a")
        self.assertIsNone(self.book.find("今天吃什么", chat_key="group:a"))

    def test_parse_announcement_handles_mixed_styles(self):
        rows = kb.parse_announcement(
            "发版：每周五下午四点\n"
            "1. 报名：找群主拿报名表\n"
            "- 群规：禁止广告\n"
            "每周五下午四点发版\n"
            "\n"
            "：：\n"
        )
        self.assertEqual(
            rows,
            [
                ("发版", "每周五下午四点"),
                ("报名", "找群主拿报名表"),
                ("群规", "禁止广告"),
                ("每周五下午四点发版", "每周五下午四点发版"),
            ],
        )

    def test_parse_announcement_strips_bullets_and_blank_lines(self):
        rows = kb.parse_announcement("• 值班：周三小夏\n\n② 备用：周四老王\n")
        self.assertEqual(rows[0], ("值班", "周三小夏"))
        self.assertEqual(rows[1], ("备用", "周四老王"))

    def test_parse_announcement_ignores_punctuation_only(self):
        self.assertEqual(kb.parse_announcement("：\n，\n。\n\n"), [])

    def test_learn_many_writes_all(self):
        count, saved = self.book.learn_many(
            [("发版", "周五"), ("报名", "找群主")], chat_key="group:a"
        )
        self.assertEqual(count, 2)
        self.assertEqual(len(saved), 2)
        self.assertEqual(len(self.book.list(chat_key="group:a")), 2)


if __name__ == "__main__":
    unittest.main()
