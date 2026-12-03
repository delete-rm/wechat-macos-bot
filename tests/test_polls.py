"""群投票统计：发起句识别、选项解析、计票、去重和窗口边界。"""

import unittest

from botlib import polls


NOW = 1_800_000_000


class FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def events_since(self, since=0, **_kwargs):
        return [row for row in self.rows if float(row.get("ts") or 0) >= since]


def msg(who, text, offset):
    return {"sender": who, "text": text, "ts": NOW + offset, "role": "user"}


class PromptTests(unittest.TestCase):
    def test_recognizes_kou1(self):
        self.assertTrue(polls.is_prompt("周六去的扣1"))

    def test_recognizes_choice(self):
        self.assertTrue(polls.is_prompt("选 A 还是 B？"))

    def test_normal_chat_is_not_prompt(self):
        self.assertFalse(polls.is_prompt("今天天气不错"))
        self.assertFalse(polls.is_prompt("我扣了 1 分"))


class OptionTests(unittest.TestCase):
    def test_parse_numbered_options(self):
        options = polls.parse_options("投票：\n1. 周五\n2. 周六\n3. 都行")
        self.assertEqual([opt["label"] for opt in options], ["1", "2", "3"])
        self.assertEqual(options[1]["text"], "周六")

    def test_parse_letter_options(self):
        options = polls.parse_options("A. 吃火锅\nB. 吃烤肉")
        self.assertEqual([opt["text"] for opt in options], ["吃火锅", "吃烤肉"])

    def test_single_option_is_not_enough(self):
        self.assertEqual(polls.parse_options("1. 周五"), [])


class CountTests(unittest.TestCase):
    def test_counts_kou1(self):
        rows = [
            msg("老板", "周六去的扣1", 0),
            msg("小夏", "1", 30),
            msg("阿明", "+1", 60),
            msg("老王", "2", 90),
        ]
        result = polls.latest(FakeStore(rows), now=NOW + 200)
        self.assertEqual(result["total"], 3)
        buckets = {item["label"]: item for item in result["buckets"]}
        self.assertEqual(buckets["yes"]["count"], 2)
        self.assertEqual(buckets["no"]["count"], 1)

    def test_letter_choice_counts(self):
        rows = [
            msg("老板", "A. 吃火锅\nB. 吃烤肉", 0),
            msg("小夏", "A", 30),
            msg("阿明", "选B", 60),
            msg("老王", "吃火锅", 90),
        ]
        result = polls.latest(FakeStore(rows), now=NOW + 200)
        buckets = {item["label"]: item for item in result["buckets"]}
        self.assertEqual(buckets["A"]["count"], 2)
        self.assertEqual(buckets["B"]["count"], 1)

    def test_last_vote_wins(self):
        rows = [
            msg("老板", "周六去的扣1", 0),
            msg("小夏", "1", 30),
            msg("小夏", "2", 60),
        ]
        result = polls.latest(FakeStore(rows), now=NOW + 200)
        self.assertEqual(result["total"], 1)
        buckets = {item["label"]: item for item in result["buckets"]}
        self.assertEqual(buckets["no"]["count"], 1)

    def test_votes_after_window_ignored(self):
        rows = [
            msg("老板", "周六去的扣1", 0),
            msg("小夏", "1", 3 * 3600),
        ]
        result = polls.latest(FakeStore(rows), now=NOW + 4 * 3600)
        self.assertEqual(result["total"], 0)

    def test_next_prompt_stops_counting(self):
        rows = [
            msg("老板", "周六去的扣1", 0),
            msg("小夏", "1", 30),
            msg("阿明", "周日去的扣1", 60),
            msg("老王", "1", 90),
        ]
        results = polls.collect(FakeStore(rows), now=NOW + 200)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["total"], 1)
        self.assertEqual(results[1]["total"], 1)

    def test_render_lists_people(self):
        rows = [
            msg("老板", "周六去的扣1", 0),
            msg("小夏", "1", 30),
        ]
        result = polls.latest(FakeStore(rows), now=NOW + 200)
        text = polls.render(result)
        self.assertIn("小夏", text)
        self.assertIn("共 1 人", text)


if __name__ == "__main__":
    unittest.main()
