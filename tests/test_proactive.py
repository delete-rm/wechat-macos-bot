"""主动能力：承诺解析、跟进去重、摘要边界、撤回告警。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import digest, followup, notify
from botlib.brain import Brain


def day_at(base, days, hour=11):
    local = time.localtime(base + days * 86400)
    return time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, hour, 0, 0, 0, 0, -1
    ))


class PromiseParseTests(unittest.TestCase):
    def setUp(self):
        # 2026-12-04 10:00 周四
        self.now = time.mktime((2026, 12, 4, 10, 0, 0, 0, 0, -1))

    def test_relative_tomorrow(self):
        parsed = followup.parse("我明天把报价发你", now=self.now)
        self.assertIsNotNone(parsed)
        self.assertEqual(
            time.strftime("%Y-%m-%d", time.localtime(parsed["day"])), "2026-12-05"
        )

    def test_next_weekday(self):
        parsed = followup.parse("下周三搬家", now=self.now)
        self.assertIsNotNone(parsed)
        self.assertEqual(
            time.strftime("%Y-%m-%d", time.localtime(parsed["day"])), "2026-12-09"
        )

    def test_bare_weekday_means_this_week(self):
        # 2026-12-04 是周五；写「今天」应落在同一天。
        parsed = followup.parse("今天交材料", now=self.now)
        self.assertEqual(
            time.strftime("%Y-%m-%d", time.localtime(parsed["day"])), "2026-12-04"
        )

    def test_subject_is_taken_before_verb(self):
        parsed = followup.parse("明天发你", now=self.now)
        self.assertEqual(parsed["owner"], "我")
        parsed = followup.parse("你明天发我", now=self.now)
        self.assertEqual(parsed["owner"], "你")

    def test_third_party_statement_is_ignored(self):
        self.assertIsNone(followup.parse("这个方案明天上线", now=self.now))

    def test_completed_is_ignored(self):
        self.assertIsNone(followup.parse("我已经搬完了", now=self.now))

    def test_vague_time_is_ignored(self):
        self.assertIsNone(followup.parse("改天一起吃饭", now=self.now))
        self.assertIsNone(followup.parse("以后再说", now=self.now))


class FollowUpBookTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "followups.json")
        self.now = time.mktime((2026, 12, 4, 10, 0, 0, 0, 0, -1))
        self.book = followup.FollowUpBook(self.path, clock=lambda: self.now)
        self.parsed = followup.parse("我明天交材料", now=self.now)

    def test_duplicate_is_not_added_twice(self):
        self.assertTrue(self.book.add("group:g1", "阿明", self.parsed))
        self.assertIsNone(self.book.add("group:g1", "阿明", self.parsed))

    def test_same_sentence_in_other_chat_is_separate(self):
        self.book.add("group:g1", "阿明", self.parsed)
        self.assertTrue(self.book.add("group:g2", "阿明", self.parsed))

    def test_not_due_on_same_day(self):
        self.book.add("group:g1", "阿明", self.parsed)
        due = self.book.due(now=day_at(self.now, 0), grace_days=2)
        self.assertEqual(due, [])

    def test_due_next_morning(self):
        self.book.add("group:g1", "阿明", self.parsed)
        due = self.book.due(now=day_at(self.now, 1), grace_days=2)
        self.assertEqual(len(due), 1)
        self.assertIn("交材料", due[0]["topic"])

    def test_quiet_hours_never_fire(self):
        self.book.add("group:g1", "阿明", self.parsed)
        self.assertEqual(self.book.due(now=day_at(self.now, 1, hour=3)), [])

    def test_expired_after_grace(self):
        self.book.add("group:g1", "阿明", self.parsed)
        self.assertEqual(self.book.due(now=day_at(self.now, 10), grace_days=2), [])
        self.assertEqual(self.book.stats()["expired"], 1)

    def test_prompted_does_not_repeat(self):
        entry = self.book.add("group:g1", "阿明", self.parsed)
        self.book.mark(entry["id"], "prompted")
        self.assertEqual(self.book.due(now=day_at(self.now, 1)), [])
        self.assertEqual(self.book.stats()["prompted"], 1)

    def test_prompt_mentions_topic(self):
        entry = self.book.add("group:g1", "阿明", self.parsed)
        text = followup.build_prompt(entry)
        self.assertIn("交材料", text)
        self.assertIn("2026-12-05", text)


class DigestTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def add(self, chat, text, *, role="user", sender="A", ago=0):
        self.store.index(chat, {
            "text": text, "role": role, "sender": sender,
            "ts": self.now - ago, "message_id": f"{chat}-{text}-{ago}",
            "chat_name": chat.split(":")[-1],
        })

    def test_empty_digest_says_no_messages(self):
        self.assertIn("没有新消息", digest.fallback_text([], now=self.now))

    def test_only_today_is_collected(self):
        self.add("group:g1", "今天的", ago=60)
        self.add("group:g1", "两天前的", ago=2 * 86400)
        buckets = digest.collect(self.store, now=self.now)
        self.assertEqual(sum(b["count"] for b in buckets), 1)

    def test_chat_filter_only_keeps_listed(self):
        self.add("group:g1", "一群的话")
        self.add("group:g2", "二群的话")
        buckets = digest.collect(self.store, now=self.now, chats={"group:g2"})
        self.assertEqual([b["key"] for b in buckets], ["group:g2"])

    def test_render_keeps_counts_with_model_text(self):
        self.add("group:g1", "一条")
        buckets = digest.collect(self.store, now=self.now)
        text = digest.render(buckets, "模型写的小结")
        self.assertIn("模型写的小结", text)
        self.assertIn("1 个会话 / 1 条", text)


class NotifyTests(unittest.TestCase):
    def test_target_normalization(self):
        self.assertEqual(notify.target_of("group:abc"), ("abc", True))
        self.assertEqual(notify.target_of("user:wxid_a"), ("wxid_a", False))
        self.assertEqual(notify.target_of("abc@chatroom"), ("abc@chatroom", True))
        self.assertEqual(notify.target_of("  "), ("", False))

    def test_target_list_dedupes_and_flags(self):
        good, bad = notify.target_list("wxid_a,wxid_a,group:x,has space")
        self.assertEqual(good, [("wxid_a", False), ("x", True)])
        self.assertEqual(bad, ["has space"])

    def test_recall_alert_is_off_by_default(self):
        self.assertFalse(notify.recall_alert({}, None, revoker="", chat_name="", text="x"))

    def test_watch_alert_requires_target(self):
        self.assertFalse(notify.watch_alert(
            {"watch_enabled": True}, None, chat_name="", sender="", text="x", terms=["x"]
        ))

    def test_one_line_collapses_newlines(self):
        self.assertEqual(notify.one_line("a\n\nb"), "a b")


if __name__ == "__main__":
    unittest.main()

