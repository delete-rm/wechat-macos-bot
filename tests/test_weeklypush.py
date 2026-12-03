import os
import tempfile
import time
import unittest

from botlib import weeklypush


def at(year, month, day, hour, minute):
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


class WeeklyPushTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_weekly_")
        self.state = weeklypush.WeeklyState(os.path.join(self.dir, "w.json"))

    def test_parse_weekday_names_and_numbers(self):
        self.assertEqual(weeklypush.parse_weekday("周日"), 6)
        self.assertEqual(weeklypush.parse_weekday("星期一"), 0)
        self.assertEqual(weeklypush.parse_weekday("fri"), 4)
        self.assertEqual(weeklypush.parse_weekday("3"), 3)
        self.assertEqual(weeklypush.parse_weekday("瞎写", default=2), 2)
        self.assertEqual(weeklypush.parse_weekday("9", default=5), 5)

    def test_due_only_on_configured_weekday(self):
        # 2026-12-06 是周日。
        sunday = at(2026, 12, 6, 18, 5)
        monday = at(2026, 12, 7, 18, 5)
        self.assertTrue(weeklypush.due(sunday, "周日", "18:00")[0])
        self.assertFalse(weeklypush.due(monday, "周日", "18:00")[0])

    def test_due_respects_grace(self):
        sunday = at(2026, 12, 6, 18, 30)
        self.assertTrue(weeklypush.due(sunday, "周日", "18:00", 60)[0])
        self.assertFalse(weeklypush.due(sunday, "周日", "18:00", 10)[0])

    def test_due_before_target_does_not_fire(self):
        sunday = at(2026, 12, 6, 17, 50)
        self.assertFalse(weeklypush.due(sunday, "周日", "18:00")[0])

    def test_mark_prevents_second_send_same_day(self):
        now = at(2026, 12, 6, 18, 5)
        self.assertFalse(self.state.sent_today("group:g1", now))
        self.state.mark("group:g1", now)
        self.assertTrue(self.state.sent_today("group:g1", now))
        self.assertFalse(self.state.sent_today("group:g2", now))
        next_week = now + 7 * 86400
        self.assertFalse(self.state.sent_today("group:g1", next_week))

    def test_state_survives_reload(self):
        now = at(2026, 12, 6, 18, 5)
        self.state.mark("group:g1", now)
        again = weeklypush.WeeklyState(os.path.join(self.dir, "w.json"))
        self.assertTrue(again.sent_today("group:g1", now))

    def test_broken_state_file_recovers(self):
        path = os.path.join(self.dir, "broken.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("]]]")
        state = weeklypush.WeeklyState(path)
        self.assertFalse(state.sent_today("group:g1"))
        state.mark("group:g1")
        self.assertTrue(state.sent_today("group:g1"))


if __name__ == "__main__":
    unittest.main()
