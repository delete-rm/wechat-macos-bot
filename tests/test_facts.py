"""结构化事实：只抽第一人称陈述，同类更新保留历史。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import facts


class ExtractTests(unittest.TestCase):
    def test_residence(self):
        self.assertEqual(facts.extract("我住在杭州")["object"], "杭州")
        self.assertEqual(facts.extract("我家住上海浦东")["object"], "上海浦东")

    def test_residence_with_time_is_more_confident(self):
        plain = facts.extract("我住在杭州")
        current = facts.extract("我现在住在杭州")
        self.assertGreater(current["confidence"], plain["confidence"])

    def test_pet_name_is_split(self):
        self.assertEqual(facts.extract("我养了一只猫叫团子")["object"], "猫（团子）")

    def test_job_and_workplace(self):
        self.assertEqual(facts.extract("我是一名后端工程师")["object"], "后端工程师")
        self.assertEqual(facts.extract("我是产品经理")["object"], "产品经理")
        self.assertEqual(facts.extract("我在字节跳动工作")["object"], "字节跳动")

    def test_diet_and_allergy(self):
        self.assertEqual(facts.extract("我不吃香菜")["predicate"], "忌口")
        self.assertEqual(facts.extract("我对花生过敏")["object"], "花生")

    def test_third_person_is_ignored(self):
        for text in ("我同事住在杭州", "他说他养了猫", "这个方案明天上线"):
            self.assertIsNone(facts.extract(text), text)

    def test_question_is_ignored(self):
        self.assertIsNone(facts.extract("我住在哪？"))
        self.assertIsNone(facts.extract("我喜欢什么来着"))

    def test_too_long_is_ignored(self):
        self.assertIsNone(facts.extract("我住在" + "很长" * 200))


class FactBookTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "facts.json")
        self.book = facts.FactBook(self.path, clock=lambda: 1000)

    def test_learn_and_list(self):
        self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "杭州"})
        items = self.book.list()
        self.assertEqual(items[0]["object"], "杭州")

    def test_same_value_increments_hits(self):
        for _ in range(3):
            self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "杭州"})
        self.assertEqual(self.book.list()[0]["hits"], 3)
        self.assertEqual(len(self.book.list()), 1)

    def test_new_value_moves_old_to_history(self):
        self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "杭州"})
        self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "上海"})
        row = self.book.list()[0]
        self.assertEqual(row["object"], "上海")
        self.assertEqual(row["history"][0]["object"], "杭州")

    def test_different_chats_are_separate(self):
        self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "杭州"})
        self.book.learn("阿明", "group:g2", {"predicate": "居住地", "object": "上海"})
        self.assertEqual(len(self.book.list("阿明")), 2)

    def test_forget_and_clear(self):
        entry = self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "杭州"})
        self.assertTrue(self.book.forget(entry["id"]))
        self.assertEqual(self.book.stats()["total"], 0)
        self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "杭州"})
        self.book.clear()
        self.assertEqual(self.book.stats()["total"], 0)

    def test_render_and_render_many(self):
        self.book.learn("阿明", "group:g1", {"predicate": "居住地", "object": "杭州"})
        self.book.learn("阿明", "group:g1", {"predicate": "职业", "object": "后端工程师"})
        text = self.book.render("阿明")
        self.assertIn("居住地：杭州", text)
        self.assertIn("职业：后端工程师", text)
        many = self.book.render_many(["阿明", "查无此人", "阿明"])
        self.assertEqual(many.count("阿明"), 1)

    def test_empty_subject_is_rejected(self):
        self.assertIsNone(self.book.learn("", "group:g1", {"predicate": "居住地", "object": "杭州"}))


if __name__ == "__main__":
    unittest.main()

