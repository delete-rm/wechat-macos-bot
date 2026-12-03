"""群周报：统计、环比、活跃人和渲染。"""

import unittest

from botlib import groupweekly


NOW = 1_800_000_000
CHAT = "group:week@chatroom"


class FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def events_since(self, since=0, until=None, **kwargs):
        rows = [
            row for row in self.rows
            if float(row.get("ts") or 0) >= since
            and (until is None or float(row.get("ts") or 0) <= until)
        ]
        if kwargs.get("chat_key"):
            rows = [row for row in rows if row.get("chat_key") == kwargs["chat_key"]]
        return rows


def msg(who, text, offset, chat=CHAT):
    return {
        "sender": who, "text": text, "ts": NOW + offset,
        "role": "user", "chat_key": chat,
    }


class WeeklyTests(unittest.TestCase):
    def test_this_week_versus_last(self):
        rows = [
            msg("小夏", "这周聊了三次", -2 * 86400),
            msg("阿明", "我也在", -2 * 86400 + 60),
            msg("老王", "上周只有一条", -9 * 86400),
        ]
        data = groupweekly.build(FakeStore(rows), chat_key=CHAT, now=NOW)
        self.assertEqual(data["messages"], 2)
        self.assertEqual(data["people"], 2)
        self.assertEqual(data["previous"]["messages"], 1)
        self.assertEqual(data["messages_delta"], 100.0)

    def test_no_previous_week(self):
        rows = [msg("小夏", "只有这周", -86400)]
        data = groupweekly.build(FakeStore(rows), chat_key=CHAT, now=NOW)
        self.assertIsNone(data["messages_delta"])
        self.assertIn("上周没有数据", groupweekly.render(data))

    def test_peak_hour(self):
        import time

        rows = [
            msg("小夏", "a", -86400 + 3600 * 9),
            msg("阿明", "b", -86400 + 3600 * 9 + 60),
        ]
        data = groupweekly.build(FakeStore(rows), chat_key=CHAT, now=NOW)
        expected = time.localtime(NOW - 86400 + 3600 * 9).tm_hour
        self.assertEqual(data["peak_hour"], expected)

    def test_render_lists_conclusions(self):
        rows = [
            msg("老板", "那就定周五发版", -86400),
            msg("小夏", "好", -86400 + 30),
        ]
        data = groupweekly.build(FakeStore(rows), chat_key=CHAT, now=NOW)
        text = groupweekly.render(data)
        self.assertIn("本周结论", text)
        self.assertIn("周五发版", text)

    def test_bot_messages_are_ignored(self):
        rows = [
            msg("小夏", "真人", -86400),
            {**msg("bot", "我的回复", -86300), "role": "bot"},
        ]
        data = groupweekly.build(FakeStore(rows), chat_key=CHAT, now=NOW)
        self.assertEqual(data["messages"], 1)


if __name__ == "__main__":
    unittest.main()
