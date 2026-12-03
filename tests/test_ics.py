import time
import unittest

from botlib import ics


def at(year, month, day, hour=9, minute=0):
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


class IcsTests(unittest.TestCase):
    def test_builds_followup_and_schedule(self):
        text, count = ics.build(
            [{
                "id": "f1", "day": at(2026, 12, 10), "topic": "发版",
                "owner": "阿明", "verb": "发", "chat_name": "周末群",
            }],
            [{"id": "s1", "due": at(2026, 12, 9, 10, 30), "text": "开会"}],
            now=at(2026, 12, 4),
        )
        self.assertEqual(count, 2)
        self.assertIn("BEGIN:VCALENDAR", text)
        self.assertIn("END:VCALENDAR", text)
        self.assertEqual(text.count("BEGIN:VEVENT"), 2)
        self.assertIn("DTSTART;VALUE=DATE:20261210", text)
        self.assertIn("SUMMARY:[阿明] 发版", text)
        self.assertIn("BEGIN:VALARM", text)
        self.assertIn("TRIGGER:-PT10M", text)

    def test_escapes_special_characters(self):
        text, _ = ics.build([{
            "day": at(2026, 12, 10), "topic": "发版,带钥匙;顺便\\看",
        }], now=at(2026, 12, 4))
        self.assertIn("\\,", text)
        self.assertIn("\\;", text)
        self.assertIn("\\\\", text)

    def test_skips_empty_rows(self):
        text, count = ics.build(
            [{"day": 0, "topic": "没有日期"}, {"day": at(2026, 12, 10), "topic": ""}],
            [{"due": 0, "text": "没有时间"}, {"due": at(2026, 12, 9), "text": ""}],
        )
        self.assertEqual(count, 0)
        self.assertNotIn("BEGIN:VEVENT", text)

    def test_folds_long_lines_by_utf8_bytes(self):
        text, _ = ics.build([{
            "day": at(2026, 12, 10), "topic": "很长的中文标题" * 20,
        }], now=at(2026, 12, 4))
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)

    def test_uses_crlf(self):
        text, _ = ics.build([{
            "day": at(2026, 12, 10), "topic": "发版",
        }], now=at(2026, 12, 4))
        self.assertIn("\r\n", text)
        self.assertTrue(text.endswith("\r\n"))

    def test_empty_calendar_is_valid(self):
        text, count = ics.build()
        self.assertEqual(count, 0)
        self.assertIn("BEGIN:VCALENDAR", text)
        self.assertIn("END:VCALENDAR", text)


if __name__ == "__main__":
    unittest.main()
