import os
import tempfile
import time
import unittest

from botlib import slang


CHAT = "group:slang@chatroom"
OTHER = "group:other@chatroom"


class ParseTests(unittest.TestCase):
    def test_basic_definitions(self):
        self.assertEqual(
            slang.parse_definition("DSH 就是 DeepSeek Harness"),
            ("DSH", "DeepSeek Harness"),
        )
        self.assertEqual(
            slang.parse_definition("小章鱼指的是奶龙那个表情包"),
            ("小章鱼", "奶龙那个表情包"),
        )
        self.assertEqual(
            slang.parse_definition("WC 全称是 WeChat"),
            ("WC", "WeChat"),
        )

    def test_abbreviation_sentence(self):
        self.assertEqual(
            slang.parse_definition("ASAP 是 as soon as possible 的缩写"),
            ("ASAP", "as soon as possible"),
        )

    def test_rejects_pronouns_and_opinions(self):
        self.assertIsNone(slang.parse_definition("这个就是那个"))
        self.assertIsNone(slang.parse_definition("我觉得就是好"))
        self.assertIsNone(slang.parse_definition("这个方案就是不行"))

    def test_rejects_generic_meta_terms(self):
        self.assertIsNone(slang.parse_definition("我们组的代号就是搬砖"))
        self.assertIsNone(slang.parse_definition("名字就是小夏"))

    def test_rejects_plain_statement(self):
        self.assertIsNone(slang.parse_definition("我明天要去杭州"))
        self.assertIsNone(slang.parse_definition(""))

    def test_strips_at_prefix(self):
        self.assertEqual(
            slang.parse_definition("@小夏 DSH 就是 DeepSeek Harness"),
            ("DSH", "DeepSeek Harness"),
        )

    def test_question_parsing(self):
        self.assertEqual(slang.parse_question("DSH 是什么"), "DSH")
        self.assertEqual(slang.parse_question("@bot magpie 是什么意思"), "magpie")
        self.assertEqual(slang.parse_question("那玩意是啥意思"), "")
        self.assertEqual(slang.parse_question("今天吃什么"), "")


class BookTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_slang_")
        self.path = os.path.join(self.dir, "slang.json")
        self.book = slang.SlangBook(self.path)

    def test_learn_and_find(self):
        self.book.learn("DSH", "DeepSeek Harness", chat_key=CHAT, by="阿明")
        item = self.book.find("DSH", chat_key=CHAT)
        self.assertIsNotNone(item)
        self.assertEqual(item["body"], "DeepSeek Harness")
        self.assertEqual(item["by"], "阿明")

    def test_update_same_term(self):
        self.book.learn("DSH", "旧解释", chat_key=CHAT)
        self.book.learn("DSH", "新解释", chat_key=CHAT)
        self.assertEqual(len(self.book.list(CHAT)), 1)
        self.assertEqual(self.book.find("DSH", CHAT)["body"], "新解释")

    def test_chat_isolation(self):
        self.book.learn("DSH", "这个群的解释", chat_key=CHAT)
        self.assertIsNone(self.book.find("DSH", chat_key=OTHER))

    def test_global_entry_visible_everywhere(self):
        self.book.learn("DSH", "全局解释")
        self.assertIsNotNone(self.book.find("DSH", chat_key=OTHER))

    def test_prefix_question_hits(self):
        self.book.learn("奶龙", "黄色的小恐龙表情包", chat_key=CHAT)
        self.assertIsNotNone(self.book.find("奶龙梗", CHAT))

    def test_forget(self):
        self.book.learn("DSH", "DeepSeek Harness", chat_key=CHAT)
        self.assertTrue(self.book.forget("DSH"))
        self.assertIsNone(self.book.find("DSH", CHAT))
        self.assertFalse(self.book.forget("不存在"))

    def test_persist_and_reload(self):
        self.book.learn("DSH", "DeepSeek Harness", chat_key=CHAT)
        again = slang.SlangBook(self.path)
        self.assertEqual(len(again.list(CHAT)), 1)

    def test_broken_file_recovers(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{{")
        self.assertEqual(slang.SlangBook(self.path).list(), [])

    def test_render(self):
        self.book.learn("DSH", "DeepSeek Harness", chat_key=CHAT, by="阿明")
        text = slang.render(self.book.find("DSH", CHAT))
        self.assertIn("「DSH」=DeepSeek Harness", text)
        self.assertIn("阿明", text)
        self.assertEqual(slang.render(None), "")


if __name__ == "__main__":
    unittest.main()
