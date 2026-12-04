"""分条发送：拆分规则、条数上限、失败只补发剩余。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import pacing


class SplitTests(unittest.TestCase):
    def test_short_reply_not_split(self):
        self.assertFalse(pacing.should_split("在的，刚看到。"))
        self.assertEqual(pacing.split("在的，刚看到。"), ["在的，刚看到。"])

    def test_two_sentences_split(self):
        text = "明天下午三点开会。地点还是老地方，别迟到。"
        self.assertTrue(pacing.should_split(text))
        parts = pacing.split(text)
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(part.endswith(("。", "！", "？")) for part in parts))

    def test_respects_bubble_max(self):
        text = "第一句。第二句。第三句。第四句。第五句。"
        parts = pacing.split(text, max_bubbles=3)
        self.assertLessEqual(len(parts), 3)
        self.assertEqual("".join(parts), text.replace(" ", ""))

    def test_no_content_lost(self):
        text = "这个配置要改一下，因为 state_dir 指错了；改回来之后重启就好。"
        parts = pacing.split(text)
        self.assertEqual("".join(parts), text)

    def test_long_sentence_hard_split(self):
        text = "啊" * 200
        parts = pacing.split(text, max_chars=50, max_bubbles=3)
        self.assertTrue(parts)
        # 条数和「不丢内容」优先；这种情况下每条会略超 max_chars。
        self.assertLessEqual(len(parts), 3)
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(len(part) <= 70 for part in parts))

    def test_empty(self):
        self.assertEqual(pacing.split(""), [])

    def test_typing_delay_bounds(self):
        self.assertEqual(pacing.typing_delay(""), 0.0)
        self.assertLessEqual(pacing.typing_delay("啊" * 1000), 2.5)
        self.assertGreater(pacing.typing_delay("你好呀"), 0.0)


if __name__ == "__main__":
    unittest.main()


class DedupeTests(unittest.TestCase):
    def setUp(self):
        from botlib.session import Window

        self.window = Window("group:g", "group")

    def test_identical_reply_detected(self):
        self.window.add_reply("明天下午三点开会")
        self.assertTrue(self.window.recent_reply("明天下午三点开会。"))

    def test_different_reply_allowed(self):
        self.window.add_reply("明天下午三点开会")
        self.assertFalse(self.window.recent_reply("改成四点吧"))

    def test_short_phrases_not_confused(self):
        self.window.add_reply("好的")
        self.assertFalse(self.window.recent_reply("好的谢谢"))
