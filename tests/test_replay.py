"""错过回放：窗口推断、重要消息取舍、结论和未回复归并。"""

import unittest

from botlib import replay


NOW = 1_800_000_000


class FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def events_since(self, since=0, **_kwargs):
        return [row for row in self.rows if float(row.get("ts") or 0) >= since]


def msg(who, text, offset, role="user", **extra):
    row = {"sender": who, "text": text, "ts": NOW + offset, "role": role}
    row.update(extra)
    return row


class ReplayTests(unittest.TestCase):
    def test_explicit_hours_used(self):
        rows = [msg("老板", "这个今天下班前给我", -30 * 60)]
        data = replay.build(FakeStore(rows), hours=2, now=NOW)
        self.assertFalse(data["inferred"])
        self.assertEqual(data["hours"], 2.0)

    def test_inferred_from_own_last_message(self):
        rows = [
            msg("我", "我先去开会", -3 * 3600, role="bot"),
            msg("老板", "这个今天下班前给我", -3600),
        ]
        data = replay.build(FakeStore(rows), hours=0, now=NOW)
        self.assertTrue(data["inferred"])
        self.assertAlmostEqual(data["hours"], 3.0, delta=0.2)

    def test_urgent_message_is_picked(self):
        rows = [msg("老板", "这个方案今天下班前能给我吗", -600)]
        data = replay.build(FakeStore(rows), hours=2, now=NOW)
        self.assertEqual(len(data["items"]), 1)
        self.assertIn("时间压力", data["items"][0]["reasons"])

    def test_chitchat_is_dropped(self):
        rows = [msg("老王", "哈哈哈哈", -600)]
        data = replay.build(FakeStore(rows), hours=2, now=NOW)
        self.assertEqual(data["items"], [])

    def test_at_me_comes_first(self):
        rows = [
            msg("老板", "这个今天必须交", -900),
            msg("小夏", "@我 在吗", -600),
        ]
        data = replay.build(FakeStore(rows), hours=2, now=NOW)
        self.assertTrue(data["items"][0]["at_me"])

    def test_render_reports_empty_clearly(self):
        data = replay.build(FakeStore([]), hours=1, now=NOW)
        self.assertIn("没有特别需要", replay.render(data))

    def test_render_humanizes_hours(self):
        data = replay.build(FakeStore([]), hours=2, now=NOW)
        self.assertIn("2 小时", replay.render(data))


if __name__ == "__main__":
    unittest.main()
