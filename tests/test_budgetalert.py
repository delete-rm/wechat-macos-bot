"""预算预警：档位、每天一次、失败不记账。

不联网、不发消息：只测纯状态机。
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import budgetalert


class LevelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = [1_800_000_000.0]
        self.book = budgetalert.BudgetAlerts(self.tmp.name, clock=lambda: self.clock[0])

    def test_below_70_no_alert(self):
        self.assertEqual(self.book.level_for(6.9, 10), 0.0)
        self.assertEqual(self.book.due(6.9, 10), (0.0, ""))

    def test_70_and_90_levels(self):
        self.assertEqual(self.book.level_for(7.0, 10), 0.7)
        self.assertEqual(self.book.level_for(8.9, 10), 0.7)
        self.assertEqual(self.book.level_for(9.0, 10), 0.9)
        self.assertEqual(self.book.level_for(10, 10), 0.9)

    def test_no_budget_never_alerts(self):
        self.assertEqual(self.book.level_for(100, 0), 0.0)
        self.assertEqual(self.book.due(0, 10), (0.0, ""))

    def test_each_level_once_per_day(self):
        level, text = self.book.due(7.2, 10)
        self.assertEqual(level, 0.7)
        self.assertIn("70%", text)
        self.book.mark(level)
        self.assertEqual(self.book.due(7.5, 10), (0.0, ""))
        # 到 90% 仍是新的一档，要提醒。
        level90, text90 = self.book.due(9.4, 10)
        self.assertEqual(level90, 0.9)
        self.assertIn("90%", text90)
        self.book.mark(level90)
        self.assertEqual(self.book.due(9.9, 10), (0.0, ""))

    def test_jumping_straight_to_90_only_says_90(self):
        level, text = self.book.due(9.5, 10)
        self.assertEqual(level, 0.9)
        self.assertIn("90%", text)
        self.assertNotIn("70%", text)

    def test_persisted_across_restart(self):
        level, _ = self.book.due(8.0, 10)
        self.book.mark(level)
        again = budgetalert.BudgetAlerts(self.tmp.name, clock=lambda: self.clock[0])
        self.assertEqual(again.due(8.0, 10), (0.0, ""))

    def test_new_day_alerts_again(self):
        level, _ = self.book.due(7.5, 10)
        self.book.mark(level)
        self.clock[0] += 86400
        again = budgetalert.BudgetAlerts(self.tmp.name, clock=lambda: self.clock[0])
        self.assertEqual(again.due(7.5, 10)[0], 0.7)


if __name__ == "__main__":
    unittest.main()
