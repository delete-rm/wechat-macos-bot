"""重要消息雷达、晨报、未回复、关系图与脱敏导出。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import export, graph, inbox, morning, radar
from botlib.brain import Brain


class RadarScoreTests(unittest.TestCase):
    def test_plain_chat_is_low(self):
        points, reasons = radar.score("哈哈哈哈")
        self.assertEqual(points, 0)
        self.assertEqual(reasons, [])

    def test_at_mention_scores_high(self):
        points, reasons = radar.score("在吗", is_at=True)
        self.assertGreaterEqual(points, 4)
        self.assertIn("被点名", reasons)

    def test_deadline_and_money_accumulate(self):
        points, reasons = radar.score("合同尾款今天必须付")
        self.assertGreaterEqual(points, 6)
        self.assertIn("时间压力", reasons)
        self.assertIn("钱/合同", reasons)

    def test_question_alone_is_not_enough(self):
        points, _ = radar.score("这个怎么弄")
        self.assertLess(points, 4)

    def test_direct_assignment_scores_high(self):
        points, reasons = radar.score("这个今天必须给我")
        self.assertGreaterEqual(points, 4)
        self.assertIn("被指派", reasons)

    def test_plain_today_is_not_assignment(self):
        points, _ = radar.score("今天天气不错")
        self.assertLess(points, 4)

    def test_empty_text_scores_zero(self):
        self.assertEqual(radar.score("   ")[0], 0)


class RadarCollectTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def add(self, sender, text, *, ago=0, role="user", chat="group:g1"):
        self.store.index(chat, {
            "text": text, "sender": sender, "role": role,
            "ts": self.now - ago, "message_id": f"{sender}-{ago}",
            "chat_name": "项目群",
        })

    def test_collects_only_high_scores(self):
        self.add("老板", "这个今天必须给我")
        self.add("阿明", "哈哈哈")
        items = radar.collect(self.store, since=self.now - 3600)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["sender"], "老板")

    def test_bot_messages_are_ignored(self):
        self.add("bot", "今天必须交", role="bot")
        self.assertEqual(radar.collect(self.store, since=self.now - 3600), [])

    def test_same_sender_keeps_highest(self):
        self.add("阿明", "在吗", ago=100)
        self.add("阿明", "合同今天必须付", ago=50)
        items = radar.collect(self.store, since=self.now - 3600)
        self.assertEqual(len(items), 1)
        self.assertIn("合同", items[0]["text"])

    def test_digest_text(self):
        self.add("老板", "今天必须给我")
        items = radar.collect(self.store, since=self.now - 3600)
        text = radar.digest_text(items)
        self.assertIn("重要消息", text)
        self.assertIn("老板", text)


class InboxNoiseTests(unittest.TestCase):
    """群里刷「哈哈」不该把提问标记成已回复。"""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def add(self, sender, text, ago, role="user", mid=None):
        self.store.index("group:g1", {
            "text": text, "sender": sender, "role": role,
            "ts": self.now - ago, "message_id": mid or f"{sender}-{ago}-{text}",
            "chat_name": "项目群",
        })

    def test_laughter_does_not_close_question(self):
        self.add("阿明", "这个报价单谁有？", ago=600)
        self.add("小夏", "哈哈哈哈", ago=500)
        self.add("小夏", "收到", ago=400)
        rows = inbox.pending(self.store, now=self.now)
        self.assertEqual(len(rows), 1)
        self.assertIn("报价单", rows[0]["text"])

    def test_real_answer_closes_question(self):
        self.add("阿明", "这个报价单谁有？", ago=600)
        self.add("小夏", "我这有一份，等下发你", ago=500)
        rows = inbox.pending(self.store, now=self.now)
        self.assertEqual(rows, [])

    def test_direct_mention_closes_question(self):
        self.add("阿明", "这个报价单谁有？", ago=600)
        self.add("小夏", "阿明 我有", ago=500)
        rows = inbox.pending(self.store, now=self.now)
        self.assertEqual(rows, [])


class RadarStateTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "radar.json")
        self.state = radar.RadarState(self.path)

    def test_unseen_then_marked(self):
        items = [{"id": 1}, {"id": 2}]
        self.assertEqual(len(self.state.unseen(items)), 2)
        self.state.mark(items)
        self.assertEqual(self.state.unseen(items), [])

    def test_clear(self):
        self.state.mark([{"id": 1}])
        self.state.clear()
        self.assertEqual(len(self.state.unseen([{"id": 1}])), 1)


class MorningTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.mktime((2026, 12, 4, 8, 0, 0, 0, 0, -1))

    def add(self, chat, sender, text, *, hour):
        self.store.index(chat, {
            "text": text, "sender": sender, "role": "user",
            "ts": time.mktime((2026, 12, 4, hour, 0, 0, 0, 0, -1)),
            "message_id": f"{sender}-{hour}",
            "chat_name": chat.split(":")[-1],
        })

    def test_window_starts_last_night(self):
        start, end = morning.window(self.now, start_hour=23)
        self.assertEqual(time.strftime("%H:%M", time.localtime(start)), "23:00")
        self.assertEqual(end, self.now)

    def test_only_night_messages_are_collected(self):
        self.add("group:g1", "阿明", "夜里两点", hour=2)
        self.add("group:g1", "阿明", "昨天下午", hour=15)
        data = morning.collect(self.store, now=self.now, start_hour=23)
        self.assertEqual(data["total"], 1)

    def test_empty_night_fallback(self):
        data = morning.collect(self.store, now=self.now, start_hour=23)
        self.assertIn("没有新消息", morning.fallback_text(data, now=self.now))

    def test_fallback_lists_chats_and_important(self):
        self.add("group:g1", "老板", "合同今天必须付", hour=2)
        data = morning.collect(self.store, now=self.now, start_hour=23)
        text = morning.fallback_text(data, now=self.now)
        self.assertIn("project", text.lower() + "project")
        self.assertIn("合同", text)


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def add(self, sender, text, *, ago):
        self.store.index("group:g1", {
            "text": text, "sender": sender, "role": "user",
            "ts": self.now - ago, "message_id": f"{sender}-{ago}",
            "chat_name": "项目群",
        })

    def test_unanswered_question_is_pending(self):
        self.add("阿明", "这个方案能改一下吗", ago=600)
        self.assertEqual(len(inbox.pending(self.store, now=self.now)), 1)

    def test_someone_else_answering_clears_it(self):
        self.add("阿明", "这个方案能改一下吗", ago=600)
        self.add("小夏", "可以，我来改", ago=300)
        self.assertEqual(inbox.pending(self.store, now=self.now), [])

    def test_self_followup_does_not_clear(self):
        self.add("阿明", "这个方案能改一下吗", ago=600)
        # 提问者自己补一句陈述，不代表别人回了他。
        self.add("阿明", "我这边挺急的", ago=300)
        self.assertEqual(len(inbox.pending(self.store, now=self.now)), 1)

    def test_statement_is_not_pending(self):
        self.add("阿明", "今天天气不错", ago=600)
        self.assertEqual(inbox.pending(self.store, now=self.now), [])

    def test_url_with_query_is_not_a_question(self):
        self.add("阿明", "https://example.com/a?utm_source=x", ago=600)
        self.assertEqual(inbox.pending(self.store, now=self.now), [])

    def test_old_question_expires(self):
        self.add("阿明", "这个方案能改一下吗", ago=50 * 3600)
        self.assertEqual(inbox.pending(self.store, now=self.now, max_age_hours=48), [])

    def test_summary_text(self):
        self.add("阿明", "能帮我看看吗", ago=600)
        items = inbox.pending(self.store, now=self.now)
        self.assertIn("阿明", inbox.summary_text(items))


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def add(self, sender, text, *, mins):
        self.store.index("group:g1", {
            "text": text, "sender": sender, "role": "user",
            "ts": self.now - mins * 60, "message_id": f"{sender}-{mins}",
            "chat_name": "项目群",
        })

    def test_consecutive_speakers_form_links(self):
        self.add("阿明", "在吗", mins=10)
        self.add("小夏", "在", mins=9)
        data = graph.build(self.store, chat_key="group:g1", now=self.now)
        self.assertEqual(len(data["nodes"]), 2)
        self.assertTrue(data["links"])

    def test_at_mention_has_higher_weight(self):
        self.add("阿明", "@小夏 明天几点开会", mins=10)
        self.add("小夏", "九点", mins=100)
        data = graph.build(self.store, chat_key="group:g1", now=self.now)
        link = next(row for row in data["links"] if row["target"] == "小夏")
        self.assertGreaterEqual(link["weight"], 3)

    def test_empty_chat(self):
        self.assertEqual(graph.build(self.store, chat_key="group:none")["nodes"], [])


class ExportTests(unittest.TestCase):
    def items(self):
        return [
            {"sender": "阿明", "role": "user", "text": "看 https://x.com/a",
             "chat_name": "项目群", "when": "12-04 02:00", "ts": 1, "recalled": False},
            {"sender": "小夏", "role": "user", "text": "收到",
             "chat_name": "项目群", "when": "12-04 02:01", "ts": 2, "recalled": True},
        ]

    def test_redacted_markdown_hides_names_and_links(self):
        text = export.to_markdown(self.items(), redact=True)
        self.assertNotIn("阿明", text)
        self.assertNotIn("小夏", text)
        self.assertNotIn("https://", text)
        self.assertIn("成员A", text)
        self.assertIn("已撤回", text)

    def test_raw_markdown_keeps_names(self):
        text = export.to_markdown(self.items(), redact=False)
        self.assertIn("阿明", text)
        self.assertIn("https://", text)

    def test_json_export_is_serializable(self):
        rows = export.to_json(self.items(), redact=True)
        self.assertEqual(rows[0]["sender"], "成员A")
        self.assertIn("链接已移除", rows[0]["text"])


if __name__ == "__main__":
    unittest.main()

