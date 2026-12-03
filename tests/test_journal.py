"""每日归档：写入、列表、读取、越界日期和过期清理。"""

import os
import tempfile
import time
import unittest

from botlib import journal


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_then_read(self):
        path = journal.write(self.state, "2026-12-04", "今天群里定了周五发版。")
        self.assertTrue(path.endswith("2026-12-04.md"))
        text = journal.read(self.state, "2026-12-04")
        self.assertIn("2026-12-04", text)
        self.assertIn("周五发版", text)

    def test_empty_body_writes_nothing(self):
        self.assertEqual(journal.write(self.state, "2026-12-04", "   "), "")
        self.assertEqual(journal.read(self.state, "2026-12-04"), "")

    def test_list_is_newest_first(self):
        for day in ("2026-12-01", "2026-12-03", "2026-12-02"):
            journal.write(self.state, day, f"{day} 摘要")
        days = [row["day"] for row in journal.list_days(self.state)]
        self.assertEqual(days, ["2026-12-03", "2026-12-02", "2026-12-01"])

    def test_read_rejects_path_traversal(self):
        self.assertEqual(journal.read(self.state, "../../etc/passwd"), "")
        self.assertEqual(journal.read(self.state, "2026-12-04/../../x"), "")

    def test_prune_removes_old_files_only(self):
        fresh = journal.write(self.state, "2026-12-04", "新的一天")
        old = journal.write(self.state, "2020-01-01", "很旧的归档")
        past = time.time() - 800 * 86400
        os.utime(old, (past, past))
        removed = journal.prune(self.state, keep_days=365)
        self.assertEqual(removed, 1)
        self.assertTrue(os.path.exists(fresh))
        self.assertFalse(os.path.exists(old))

    def test_prune_ignores_other_files(self):
        keep = os.path.join(self.state, "journal", "notes.txt")
        journal.write(self.state, "2026-12-04", "正文")
        with open(keep, "w", encoding="utf-8") as handle:
            handle.write("别的文件")
        past = time.time() - 800 * 86400
        os.utime(keep, (past, past))
        journal.prune(self.state, keep_days=30)
        self.assertTrue(os.path.exists(keep))


if __name__ == "__main__":
    unittest.main()
