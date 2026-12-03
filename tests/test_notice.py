import os
import tempfile
import time
import unittest

from botlib import notice
from botlib import kb as kb_mod


CHAT = "group:notice@chatroom"
OTHER = "group:other@chatroom"
V1 = "公告：本周六团建\n集合时间：上午九点\n地点：公司楼下\n请准时到，迟到不等。\n带身份证。"
V2 = "公告：本周六团建\n集合时间：上午十点\n地点：公司楼下\n请准时到，迟到不等。\n带身份证。\n新增：结束后聚餐。"


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_notice_")
        self.book = notice.NoticeBook(os.path.join(self.dir, "n.json"))

    def test_looks_like_notice(self):
        self.assertTrue(notice.looks_like_notice(V1))
        self.assertFalse(notice.looks_like_notice("在吗"))
        self.assertFalse(notice.looks_like_notice("好的" * 3))
        self.assertTrue(notice.looks_like_notice("通知：明天上午十点开会，地点在 B 会议室，请所有人准时参加，不要迟到。"))

    def test_duplicate_forward_not_stored_twice(self):
        self.assertIsNotNone(self.book.add(CHAT, V1, ts=100))
        self.assertIsNone(self.book.add(CHAT, V1, ts=200))
        self.assertEqual(len(self.book.versions(CHAT)), 1)

    def test_diff_reports_changed_line(self):
        self.book.add(CHAT, V1, sender="老板", ts=100)
        self.book.add(CHAT, V2, sender="老板", ts=200)
        data = self.book.diff(CHAT)
        self.assertIn("集合时间：上午十点", data["added"])
        self.assertIn("集合时间：上午九点", data["removed"])
        self.assertIn("新增：结束后聚餐。", data["added"])

    def test_diff_with_single_version(self):
        self.book.add(CHAT, V1)
        self.assertIsNone(self.book.diff(CHAT))

    def test_chat_isolation(self):
        self.book.add(CHAT, V1, ts=100)
        self.assertEqual(self.book.versions(OTHER), [])
        self.assertEqual(notice.render_latest(self.book, OTHER), "")

    def test_render_latest_and_diff(self):
        self.book.add(CHAT, V1, sender="老板", ts=100)
        self.book.add(CHAT, V2, sender="老板", ts=200)
        latest = notice.render_latest(self.book, CHAT)
        self.assertIn("最新公告", latest)
        self.assertIn("上午十点", latest)
        diff = notice.render_diff(self.book, CHAT)
        self.assertIn("公告变化", diff)
        self.assertIn("+ 集合时间：上午十点", diff)
        self.assertIn("- 集合时间：上午九点", diff)

    def test_render_diff_without_history(self):
        self.assertIn("还没有两次公告记录", notice.render_diff(self.book, CHAT))

    def test_versions_capped(self):
        for index in range(50):
            self.book.add(CHAT, V1 + f"\n版本 {index}", ts=index)
        self.assertLessEqual(len(self.book.versions(CHAT, 100)), notice.MAX_VERSIONS)

    def test_broken_file_recovers(self):
        path = os.path.join(self.dir, "broken.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{")
        self.assertEqual(notice.NoticeBook(path).versions(CHAT), [])


if __name__ == "__main__":
    unittest.main()


class NoticeToKnowledgeBaseTests(unittest.TestCase):
    """新版本公告要顺手拆进知识库，之后能直接回答「怎么报名」。"""

    def setUp(self):
        import bot

        self.bot = bot
        self.tmp = tempfile.TemporaryDirectory()
        self._saved_notices = bot.NOTICES
        self._saved_kb = bot.KB
        self._saved_cfg = dict(bot.CFG)
        bot.NOTICES = notice.NoticeBook(os.path.join(self.tmp.name, "n.json"))
        bot.KB = kb_mod.KnowledgeBase(os.path.join(self.tmp.name, "kb.json"))
        bot.CFG["notice_track_enabled"] = True
        bot.CFG["notice_to_kb"] = True

    def tearDown(self):
        self.bot.NOTICES = self._saved_notices
        self.bot.KB = self._saved_kb
        self.bot.CFG.clear()
        self.bot.CFG.update(self._saved_cfg)
        self.tmp.cleanup()

    def test_announcement_lines_land_in_kb(self):
        text = "公告\n报名：找群主拿报名表\n发版：每周五下午四点"
        self.bot._track_notice("group:1@chatroom", {"text": text, "sender_name": "群主"})
        items = self.bot.KB.list("group:1@chatroom")
        titles = [item["title"] for item in items]
        self.assertIn("报名", titles)
        self.assertIn("发版", titles)

    def test_duplicate_announcement_does_not_duplicate_kb(self):
        text = "公告\n报名：找群主拿报名表"
        msg = {"text": text, "sender_name": "群主"}
        self.bot._track_notice("group:1@chatroom", msg)
        self.bot._track_notice("group:1@chatroom", msg)
        self.assertEqual(len(self.bot.KB.list("group:1@chatroom")), 1)
