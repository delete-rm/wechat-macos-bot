import time
import unittest

from botlib import remind


NOW = time.mktime((2026, 12, 4, 10, 0, 0, 0, 0, -1))  # 周五 10:00


def label(ts):
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


class ParseTimeTests(unittest.TestCase):
    def test_relative_minutes(self):
        due, text = remind.parse_time("30 分钟后提醒我关火", now=NOW)
        self.assertEqual(label(due), "12-04 10:30")
        self.assertIn("30", text)

    def test_relative_hours_chinese(self):
        due, _ = remind.parse_time("两小时后叫我收衣服", now=NOW)
        self.assertEqual(label(due), "12-04 12:00")

    def test_tomorrow_afternoon(self):
        due, _ = remind.parse_time("明天下午三点开会", now=NOW)
        self.assertEqual(label(due), "12-05 15:00")

    def test_tomorrow_hhmm(self):
        due, _ = remind.parse_time("明天 15:30 交材料", now=NOW)
        self.assertEqual(label(due), "12-05 15:30")

    def test_evening_half_hour(self):
        due, _ = remind.parse_time("晚上八点半吃药", now=NOW)
        self.assertEqual(label(due), "12-04 20:30")

    def test_date_this_year(self):
        due, _ = remind.parse_time("12月20号 9点抢票", now=NOW)
        self.assertEqual(label(due), "12-20 09:00")

    def test_past_time_without_date_rolls_to_tomorrow(self):
        due, _ = remind.parse_time("9点提醒我", now=NOW)
        self.assertEqual(label(due), "12-05 09:00")

    def test_past_explicit_today_rejected(self):
        due, _ = remind.parse_time("今天 9 点提醒我", now=NOW)
        self.assertEqual(due, 0)

    def test_weekday_without_time_defaults_afternoon(self):
        due, _ = remind.parse_time("下周三提醒我开会", now=NOW)
        self.assertEqual(label(due), "12-09 15:00")

    def test_no_time_returns_zero(self):
        self.assertEqual(remind.parse_time("提醒我一下", now=NOW), (0, ""))
        self.assertEqual(remind.parse_time("", now=NOW), (0, ""))


class ParseTests(unittest.TestCase):
    def test_full_sentence(self):
        result = remind.parse("提醒我明天下午三点开会", now=NOW)
        self.assertIsNotNone(result)
        self.assertEqual(result["task"], "开会")
        self.assertEqual(result["when"], "12-05 15:00")

    def test_task_prefix_before_trigger(self):
        result = remind.parse("明天 15:30 提醒我交材料", now=NOW)
        self.assertEqual(result["task"], "交材料")

    def test_requires_trigger(self):
        self.assertIsNone(remind.parse("明天下午三点开会", now=NOW))

    def test_requires_task(self):
        self.assertIsNone(remind.parse("提醒我明天下午三点", now=NOW))

    def test_too_long_ignored(self):
        self.assertIsNone(remind.parse("提醒我明天" + "很长" * 100, now=NOW))

    def test_human_delta(self):
        self.assertIn("分钟", remind.human_delta(NOW + 600, now=NOW))
        self.assertIn("小时", remind.human_delta(NOW + 7200, now=NOW))
        self.assertIn("天", remind.human_delta(NOW + 3 * 86400, now=NOW))


if __name__ == "__main__":
    unittest.main()
