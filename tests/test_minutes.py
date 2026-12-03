"""群聊纪要：按人归并、问句/承诺/结论抽取、无数据时的措辞。"""

import unittest

from botlib import minutes


NOW = 1_800_000_000


class FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def events_since(self, since=0, **_kwargs):
        return [row for row in self.rows if float(row.get("ts") or 0) >= since]


def msg(who, text, offset):
    return {"sender": who, "text": text, "ts": NOW + offset, "role": "user"}


class MinutesTests(unittest.TestCase):
    def test_counts_people_and_messages(self):
        rows = [
            msg("老板", "这个方案有点问题", 0),
            msg("小夏", "哪里有问题？", 60),
            msg("老板", "首页太慢", 120),
        ]
        data = minutes.build(FakeStore(rows), chat_key="group:a", hours=3, now=NOW + 200)
        self.assertEqual(data["stats"]["messages"], 3)
        self.assertEqual(data["stats"]["people"], 2)

    def test_question_is_collected(self):
        rows = [msg("小夏", "明天几点开会？", 0)]
        data = minutes.build(FakeStore(rows), chat_key="group:a", hours=3, now=NOW + 100)
        self.assertEqual(len(data["questions"]), 1)
        self.assertIn("几点", data["questions"][0]["text"])

    def test_decision_is_collected(self):
        rows = [
            msg("老板", "那就定周五发版", 0),
            msg("小夏", "好", 30),
        ]
        data = minutes.build(FakeStore(rows), chat_key="group:a", hours=3, now=NOW + 100)
        self.assertEqual(len(data["decisions"]), 1)
        self.assertIn("周五发版", data["decisions"][0]["text"])

    def test_old_decision_outside_window_is_dropped(self):
        rows = [
            msg("老板", "那就定周五发版", -6 * 3600),
            msg("小夏", "好", -6 * 3600 + 30),
            msg("阿明", "今晚吃什么", 0),
        ]
        data = minutes.build(FakeStore(rows), chat_key="group:a", hours=1, now=NOW + 100)
        self.assertEqual(data["decisions"], [])

    def test_render_mentions_summary(self):
        data = {
            "hours": 3,
            "stats": {"messages": 2, "people": 1},
            "decisions": [],
            "promises": [],
            "questions": [],
        }
        text = minutes.render(data, "大家讨论了发版时间。")
        self.assertIn("大家讨论了发版时间", text)

    def test_render_without_content(self):
        data = {
            "hours": 3,
            "stats": {"messages": 0, "people": 0},
            "decisions": [],
            "promises": [],
            "questions": [],
        }
        self.assertIn("没有明确的结论", minutes.render(data))

    def test_prompt_mentions_people(self):
        data = {
            "people": [{"name": "小夏", "count": 3, "topics": ["首页太慢"]}],
            "decisions": [],
            "promises": [],
        }
        prompt = minutes.build_prompt(data)
        self.assertIn("小夏", prompt)
        self.assertIn("首页太慢", prompt)
        self.assertIn("不要编造", prompt)


if __name__ == "__main__":
    unittest.main()
