import os
import tempfile
import time
import unittest

from botlib import roster


class ParseTests(unittest.TestCase):
    def test_create(self):
        self.assertEqual(roster.parse_create("发起接龙 周六爬山"), "周六爬山")
        self.assertEqual(roster.parse_create("发起接龙：周六爬山"), "周六爬山")
        self.assertIsNone(roster.parse_create("随便聊聊"))

    def test_entry_with_index(self):
        self.assertEqual(roster.parse_entry("3. 小明"), ("小明", 0))
        self.assertEqual(roster.parse_entry("3、小明 +1"), ("小明", 1))

    def test_entry_with_plus(self):
        self.assertEqual(roster.parse_entry("小红+2"), ("小红", 2))
        self.assertEqual(roster.parse_entry("小红 ＋1"), ("小红", 1))

    def test_ack_is_not_entry(self):
        for text in ("收到", "好的", "OK", "1", "3."):
            self.assertIsNone(roster.parse_entry(text), text)

    def test_list_and_cancel(self):
        self.assertTrue(roster.is_list_ask("名单"))
        self.assertTrue(roster.is_list_ask("现在有谁？"))
        self.assertTrue(roster.is_cancel("取消"))
        self.assertTrue(roster.is_cancel("不去了"))
        self.assertFalse(roster.is_cancel("取消订单"))


class BookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "r.json")
        self.book = roster.RosterBook(self.path)
        self.key = "group:r@chatroom"
        self.book.start(self.key, "周六爬山")

    def tearDown(self):
        self.tmp.cleanup()

    def test_join(self):
        got, added, extra = self.book.join(self.key, "wxid_a", "小明 +1")
        self.assertTrue(added)
        self.assertEqual(extra, 1)
        self.assertEqual(len(got["people"]), 1)

    def test_repeat_join_updates(self):
        self.book.join(self.key, "wxid_a", "小明")
        got, added, _extra = self.book.join(self.key, "wxid_a", "小明 +2")
        self.assertFalse(added)
        self.assertEqual(len(got["people"]), 1)
        self.assertEqual(got["people"][0]["extra"], 2)

    def test_leave(self):
        self.book.join(self.key, "wxid_a", "小明")
        got, removed = self.book.leave(self.key, "wxid_a")
        self.assertTrue(removed)
        self.assertEqual(got["people"], [])

    def test_render_total_includes_plus(self):
        self.book.join(self.key, "wxid_a", "小明 +1")
        self.book.join(self.key, "wxid_b", "小红")
        text = roster.render_list(self.book.active(self.key))
        self.assertIn("2 人报名，共 3 人", text)

    def test_persist(self):
        self.book.join(self.key, "wxid_a", "小明")
        again = roster.RosterBook(self.path)
        self.assertEqual(again.active(self.key)["people"][0]["name"], "小明")

    def test_expired_pruned(self):
        item = self.book.active(self.key)
        item["created"] = time.time() - roster.MAX_AGE - 10
        self.book._save()
        self.assertIsNone(self.book.active(self.key))


if __name__ == "__main__":
    unittest.main()
