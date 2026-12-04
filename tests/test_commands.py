"""微信内管理命令：解析、时长换算、静音范围和落盘。"""

import os
import tempfile
import unittest

from botlib import commands


NOW = 1_800_000_000


class ParseTests(unittest.TestCase):
    def test_mute_with_hours(self):
        command = commands.parse("安静 2 小时")
        self.assertEqual(command["action"], "mute")
        self.assertEqual(command["seconds"], 7200)

    def test_mute_with_minutes(self):
        command = commands.parse("静音30分钟")
        self.assertEqual(command["seconds"], 1800)

    def test_mute_default_is_one_hour(self):
        command = commands.parse("闭嘴")
        self.assertEqual(command["seconds"], 3600)

    def test_unmute(self):
        self.assertEqual(commands.parse("恢复")["action"], "unmute")
        self.assertEqual(commands.parse("可以说话了")["action"], "unmute")

    def test_status(self):
        self.assertEqual(commands.parse("状态")["action"], "status")

    def test_usage(self):
        for text in ("用量", "今天花了多少", "token 用量", "额度"):
            self.assertEqual(commands.parse(text)["action"], "usage", text)

    def test_budget(self):
        self.assertEqual(commands.parse("预算 5")["amount"], 5.0)
        self.assertEqual(commands.parse("每日预算改成 2.5")["amount"], 2.5)
        self.assertEqual(commands.parse("预算 3 元")["amount"], 3.0)
        self.assertIsNone(commands.parse("预算")["amount"])
        self.assertEqual(commands.parse("预算 0")["amount"], 0.0)

    def test_help(self):
        for text in ("帮助", "help", "菜单", "能干什么"):
            self.assertEqual(commands.parse(text)["action"], "help", text)

    def test_check(self):
        self.assertEqual(commands.parse("体检")["action"], "check")
        self.assertEqual(commands.parse("检查配置")["action"], "check")

    def test_normal_chat_is_ignored(self):
        for text in ("今天好安静", "我先恢复一下状态", "在吗？"):
            self.assertIsNone(commands.parse(text), text)

    def test_human_readable(self):
        self.assertIn("小时", commands.human(7200))
        self.assertIn("分钟", commands.human(300))


class MuteBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "mute.json")
        self.book = commands.MuteBook(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_global_mute(self):
        self.book.mute(3600, now=NOW)
        muted, remain = self.book.muted("group:a", now=NOW + 60)
        self.assertTrue(muted)
        self.assertGreater(remain, 3000)

    def test_expires(self):
        self.book.mute(60, now=NOW)
        muted, _remain = self.book.muted("group:a", now=NOW + 120)
        self.assertFalse(muted)

    def test_chat_mute_does_not_hit_other_chat(self):
        self.book.mute(3600, chat_key="group:a", now=NOW)
        self.assertTrue(self.book.muted("group:a", now=NOW + 60)[0])
        self.assertFalse(self.book.muted("group:b", now=NOW + 60)[0])

    def test_unmute_all(self):
        self.book.mute(3600, now=NOW)
        self.book.mute(3600, chat_key="group:a", now=NOW)
        self.book.unmute()
        self.assertFalse(self.book.muted("group:a", now=NOW + 60)[0])

    def test_persist(self):
        self.book.mute(3600, now=NOW)
        again = commands.MuteBook(self.path)
        self.assertTrue(again.muted("group:a", now=NOW + 60)[0])

    def test_broken_file_recovers(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("不是 json")
        book = commands.MuteBook(self.path)
        self.assertFalse(book.muted("group:a", now=NOW)[0])


if __name__ == "__main__":
    unittest.main()
