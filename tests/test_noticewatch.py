import unittest

from botlib import noticewatch


class NoticeWatchTests(unittest.TestCase):
    def test_added_and_removed(self):
        text = noticewatch.format_change("项目群", {
            "added": ["十点集合"], "removed": ["九点集合"],
        })
        self.assertIn("📢 群公告有更新：项目群", text)
        self.assertIn("+ 十点集合", text)
        self.assertIn("- 九点集合", text)

    def test_empty(self):
        self.assertEqual(noticewatch.format_change("群", None), "")
        self.assertEqual(noticewatch.format_change("群", {"added": [], "removed": []}), "")

    def test_truncated(self):
        text = noticewatch.format_change("群", {
            "added": [f"第{i}条改动" for i in range(50)], "removed": [],
        })
        self.assertLessEqual(len(text), noticewatch.MAX_LENGTH)
        self.assertIn("还有更多改动", text)

    def test_long_line_clipped(self):
        text = noticewatch.format_change("群", {"added": ["x" * 500], "removed": []})
        self.assertNotIn("x" * 200, text)


if __name__ == "__main__":
    unittest.main()
