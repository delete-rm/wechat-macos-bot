import os
import tempfile
import time
import unittest

from botlib import brain, onthisday


CHAT = "group:memories@chatroom"


def stamp(year, month, day, hour=12, minute=0):
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


class OnThisDayTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_otd_")
        self.store = brain.Brain(self.dir)
        self.now = stamp(2026, 12, 4, 20, 0)

    def _add(self, year, text, *, sender="阿明", hour=12, chat=CHAT):
        moment = stamp(year, 12, 4, hour, 0)
        self.store.index(chat, {
            "chat_name": "老群",
            "role": "user",
            "sender": sender,
            "text": text,
            "ts": moment,
            "message_id": f"{year}-{hour}-{text[:6]}",
        })
        return moment

    def test_finds_same_day_last_year(self):
        self._add(2025, "今天在西湖边上，风好大")
        data = onthisday.collect(self.store, chat_key=CHAT, now=self.now)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["year"], 2025)
        self.assertIn("西湖", data[0]["items"][0]["text"])
        self.assertEqual(data[0]["items"][0]["sender"], "阿明")

    def test_ignores_other_days(self):
        self.store.index(CHAT, {
            "chat_name": "老群", "role": "user", "sender": "阿明",
            "text": "这是前一天的", "ts": stamp(2025, 12, 3, 12),
            "message_id": "other-day",
        })
        data = onthisday.collect(self.store, chat_key=CHAT, now=self.now)
        self.assertEqual(data, [])

    def test_other_chat_not_included(self):
        self._add(2025, "隔壁群的秘密", chat="group:other@chatroom")
        self.assertEqual(onthisday.collect(self.store, chat_key=CHAT, now=self.now), [])

    def test_filters_noise(self):
        self._add(2025, "哈哈哈")
        self._add(2025, "[图片]")
        self._add(2025, "短")
        self.assertEqual(onthisday.collect(self.store, chat_key=CHAT, now=self.now), [])

    def test_multiple_years_newest_first(self):
        self._add(2024, "前年这天在搬家")
        self._add(2025, "去年这天在加班")
        data = onthisday.collect(self.store, chat_key=CHAT, now=self.now)
        self.assertEqual([row["year"] for row in data], [2025, 2024])

    def test_limits_per_year(self):
        for hour in range(9, 20):
            self._add(2025, f"第 {hour} 点的长消息内容", hour=hour)
        data = onthisday.collect(self.store, chat_key=CHAT, now=self.now, per_year=3)
        self.assertEqual(len(data[0]["items"]), 3)

    def test_bot_messages_skipped(self):
        self.store.index(CHAT, {
            "chat_name": "老群", "role": "bot", "sender": "bot",
            "text": "这是我去年说的话", "ts": stamp(2025, 12, 4, 12),
            "message_id": "bot-1",
        })
        self.assertEqual(onthisday.collect(self.store, chat_key=CHAT, now=self.now), [])

    def test_render_and_empty(self):
        self.assertEqual(onthisday.render([]), "")
        self._add(2025, "那天我们定了发版时间")
        text = onthisday.render(
            onthisday.collect(self.store, chat_key=CHAT, now=self.now)
        )
        self.assertIn("往年今天", text)
        self.assertIn("2025", text)
        self.assertIn("发版时间", text)
        self.assertIn("本地档案", text)


if __name__ == "__main__":
    unittest.main()
