"""群内洞察与订阅：纯本地聚合，不依赖网络或模型。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import insight
from botlib.brain import Brain


class TokenTests(unittest.TestCase):
    def test_stop_words_are_dropped(self):
        tokens = insight._tokens("这个 那个 现在 然后 好的")
        self.assertFalse(tokens & insight.STOP)

    def test_short_words_are_dropped(self):
        self.assertEqual(insight._tokens("好 啊 嗯"), set())

    def test_english_is_lowered(self):
        self.assertIn("typeerror", insight._tokens("TypeError"))

    def test_long_sentence_keeps_meaningful_phrases(self):
        tokens = insight._tokens("周末有人去爬山吗")
        self.assertIn("爬山", tokens)
        self.assertIn("周末", tokens)


class HotspotTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def add(self, sender, text, *, ago=0, role="user", chat="group:g1"):
        self.store.index(chat, {
            "text": text,
            "sender": sender,
            "role": role,
            "ts": self.now - ago,
            "message_id": f"{sender}-{text}-{ago}",
            "chat_name": "测试群",
        })

    def test_word_used_by_two_people_ranks(self):
        self.add("A", "明天去爬山")
        self.add("B", "爬山带上我")
        words = insight.hotspots(self.store, days=3, now=self.now)
        ranked = [row["word"] for row in words]
        self.assertIn("爬山", ranked)

    def test_one_person_spamming_does_not_rank(self):
        for index in range(20):
            self.add("A", f"刷屏词{index}", ago=index)
        words = insight.hotspots(self.store, days=3, now=self.now)
        self.assertFalse([row for row in words if row["word"].startswith("刷屏词")])

    def test_bot_messages_are_ignored(self):
        self.add("A", "报价单发了")
        self.add("bot", "报价单发了", role="bot")
        words = insight.hotspots(self.store, days=3, now=self.now)
        self.assertFalse([row for row in words if row["word"] == "报价单"])

    def test_old_messages_are_excluded(self):
        self.add("A", "去年的项目复盘", ago=10 * 86400)
        self.add("B", "去年的项目复盘", ago=10 * 86400)
        self.assertEqual(insight.hotspots(self.store, days=3, now=self.now), [])

    def test_overlapping_fragments_are_suppressed(self):
        self.add("A", "下周三搬家")
        self.add("B", "下周三搬家叫我")
        words = [row["word"] for row in insight.hotspots(self.store, days=3, now=self.now)]
        self.assertIn("下周三", words)
        self.assertNotIn("周三", words)
        self.assertNotIn("下周", words)


class PulseTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def test_empty_returns_zeroes(self):
        data = insight.pulse(self.store, days=7, now=self.now)
        self.assertEqual(len(data["counts"]), 7)
        self.assertEqual(sum(data["counts"]), 0)
        self.assertEqual(
            data["labels"][-1], time.strftime("%m-%d", time.localtime(self.now))
        )

    def test_counts_all_messages_and_people_excludes_bot(self):
        self.store.index("group:g1", {
            "text": "在吗", "sender": "A", "role": "user",
            "ts": self.now - 60, "message_id": "1",
        })
        self.store.index("group:g1", {
            "text": "在", "sender": "bot", "role": "bot",
            "ts": self.now - 30, "message_id": "2",
        })
        data = insight.pulse(self.store, days=7, now=self.now)
        self.assertEqual(sum(data["counts"]), 2)
        self.assertEqual(data["people"][-1], 1)

    def test_timerange_stats_group_by_chat(self):
        for index in range(3):
            self.store.index("group:g1", {
                "text": f"消息{index}", "sender": f"U{index}", "role": "user",
                "ts": self.now - 60 * index, "message_id": f"a{index}",
                "chat_name": "一群",
            })
        rows = insight.timerange_stats(self.store, days=7, now=self.now)
        self.assertEqual(rows[0]["key"], "group:g1")
        self.assertEqual(rows[0]["count"], 3)
        self.assertEqual(rows[0]["people"], 3)


class WatchBookTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "watches.json")
        self.book = insight.WatchBook(self.path)

    def test_add_and_list(self):
        entry = self.book.add("招聘", ["招聘", "内推"])
        self.assertTrue(entry["id"])
        items = self.book.list()
        self.assertEqual(items[0]["terms"], ["招聘", "内推"])

    def test_empty_terms_rejected(self):
        self.assertIsNone(self.book.add("空", [" ", ""]))

    def test_remove(self):
        entry = self.book.add("招聘", ["招聘"])
        self.assertTrue(self.book.remove(entry["id"]))
        self.assertFalse(self.book.remove(entry["id"]))

    def test_mark_hit_persists(self):
        entry = self.book.add("招聘", ["招聘"])
        self.book.mark_hit(entry["id"], when=1000)
        row = self.book.list()[0]
        self.assertEqual(row["hits"], 1)
        self.assertEqual(row["last_hit"], 1000)

    def test_scope_and_terms(self):
        watch = {"id": "1", "terms": ["报价", "合同"], "chat_key": "group:a"}
        self.assertTrue(insight.match_watches([watch], "group:a", "合同发你了"))
        self.assertFalse(insight.match_watches([watch], "group:b", "合同发你了"))
        self.assertFalse(insight.match_watches([watch], "group:a", ""))

    def test_global_rule_matches_every_chat(self):
        watch = {"id": "1", "terms": ["报价"], "chat_key": ""}
        self.assertTrue(insight.match_watches([watch], "group:b", "报价呢"))

    def test_match_returns_which_term(self):
        watch = {"id": "1", "terms": ["报价", "合同"], "chat_key": ""}
        _rule, terms = insight.match_watches([watch], "group:a", "合同和报价")[0]
        self.assertEqual(set(terms), {"报价", "合同"})


class PersonCardTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)

    def test_missing_person_returns_none(self):
        self.assertIsNone(self.store.profile_card("查无此人"))

    def test_card_aggregates_recent_and_chats(self):
        now = time.time()
        for index in range(3):
            self.store.index("group:g1", {
                "text": f"第{index}条", "sender": "阿明", "role": "user",
                "ts": now - 60 * index, "message_id": f"m{index}",
                "chat_name": "一群",
            })
        card = self.store.profile_card("阿明")
        self.assertEqual(card["total"], 3)
        self.assertEqual(card["recent"][0]["text"], "第0条")
        self.assertEqual(card["chats"][0]["name"], "一群")

    def test_card_scope_does_not_leak_other_chats(self):
        now = time.time()
        self.store.index("group:g1", {
            "text": "一群的话", "sender": "阿明", "role": "user",
            "ts": now, "message_id": "s1", "chat_name": "一群",
        })
        self.store.index("user:wxid_a", {
            "text": "私聊的话", "sender": "阿明", "role": "user",
            "ts": now, "message_id": "s2", "chat_name": "私聊",
        })
        card = self.store.profile_card("阿明", chat_key="group:g1")
        self.assertEqual(card["total"], 1)
        self.assertEqual(card["recent"][0]["text"], "一群的话")


class MediaSearchTests(unittest.TestCase):
    def setUp(self):
        self.store = Brain(tempfile.mkdtemp())
        now = time.time()
        self.store.index("group:g1", {
            "text": "[语音 5s] 明天下午三点开会", "sender": "阿明",
            "role": "user", "ts": now, "message_id": "v1",
            "media_kind": "record", "chat_name": "项目群",
        })
        self.store.index("group:g1", {
            "text": "明天下午三点开会别迟到", "sender": "小夏",
            "role": "user", "ts": now, "message_id": "t1",
            "chat_name": "项目群",
        })
        self.store.index("group:g1", {
            "text": "[表情包] 无语", "sender": "老王",
            "role": "user", "ts": now, "message_id": "s1",
            "media_kind": "sticker", "chat_name": "项目群",
        })

    def test_voice_search_only_returns_voice(self):
        rows = insight.voice_search(self.store, "开会")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["media_kind"], "record")

    def test_voice_search_requires_query_in_transcript(self):
        self.assertEqual(insight.voice_search(self.store, "不存在的词"), [])

    def test_sticker_search_by_meaning(self):
        rows = insight.sticker_search(self.store, "无语")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["media_kind"], "sticker")

    def test_sticker_search_does_not_return_text(self):
        self.assertEqual(insight.sticker_search(self.store, "开会"), [])


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def test_timeline_returns_context_around_target(self):
        ids = []
        for index in range(5):
            ids.append(self.store.index("group:g1", {
                "text": f"第{index}句", "sender": "A", "role": "user",
                "ts": self.now + index, "message_id": f"t{index}",
            }))
        rows = self.store.timeline(ids[2], before=1, after=1)
        self.assertEqual([row["text"] for row in rows], ["第1句", "第2句", "第3句"])
        self.assertTrue(rows[1]["target"])

    def test_missing_event_returns_empty(self):
        self.assertEqual(self.store.timeline(999999), [])


class ChatIndexTests(unittest.TestCase):
    def test_chat_index_returns_chats_from_archive(self):
        root = tempfile.mkdtemp()
        store = Brain(root)
        now = time.time()
        store.index("group:g1", {
            "text": "在吗", "sender": "A", "role": "user",
            "ts": now, "message_id": "c1", "chat_name": "项目群",
        })
        rows = store.chat_index()
        self.assertEqual(rows[0]["key"], "group:g1")
        self.assertEqual(rows[0]["name"], "项目群")
        self.assertEqual(rows[0]["count"], 1)


if __name__ == "__main__":
    unittest.main()

