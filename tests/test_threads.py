"""话题脉络与链接仓库。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import links, threads
from botlib.brain import Brain


class ThreadTests(unittest.TestCase):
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

    def test_related_messages_cluster(self):
        self.add("老板", "这个方案今天能改完吗", mins=50)
        self.add("小夏", "方案我下午改，先对一下需求", mins=45)
        self.add("老板", "需求就是首页性能", mins=40)
        self.add("阿明", "性能这块我看了，主要是图片太大", mins=35)
        topics = threads.build(self.store, chat_key="group:g1", now=self.now)
        self.assertEqual(len(topics), 1)
        self.assertEqual(topics[0]["count"], 4)
        self.assertEqual(topics[0]["people"], ["小夏", "老板", "阿明"])

    def test_single_person_monologue_is_not_a_topic(self):
        for index in range(6):
            self.add("阿明", f"方案的事情我想了想第{index}版", mins=60 - index)
        self.assertEqual(threads.build(self.store, chat_key="group:g1", now=self.now), [])

    def test_short_burst_is_not_a_topic(self):
        self.add("阿明", "方案先这样", mins=20)
        self.add("小夏", "方案行", mins=19)
        self.assertEqual(threads.build(self.store, chat_key="group:g1", now=self.now), [])

    def test_far_apart_messages_do_not_merge(self):
        for index in range(4):
            self.add("阿明" if index % 2 else "小夏", "方案继续改", mins=500 + index * 180)
        topics = threads.build(self.store, chat_key="group:g1", now=self.now)
        self.assertLessEqual(len(topics), 2)

    def test_render_reads_naturally(self):
        self.add("老板", "这个方案今天能改完吗", mins=50)
        self.add("小夏", "方案我下午改，先对一下需求", mins=45)
        self.add("老板", "需求就是首页性能", mins=40)
        self.add("阿明", "性能这块我看了，主要是图片太大", mins=35)
        topics = threads.build(self.store, chat_key="group:g1", now=self.now)
        text = threads.render(topics)
        self.assertIn("大概在聊", text)

    def test_empty_chat(self):
        self.assertEqual(threads.build(self.store, chat_key="group:none"), [])


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store = Brain(self.root)
        self.now = time.time()

    def add(self, sender, text, *, mins=1, chat="group:g1", name="项目群"):
        self.store.index(chat, {
            "text": text, "sender": sender, "role": "user",
            "ts": self.now - mins * 60, "message_id": f"{sender}-{mins}-{chat}",
            "chat_name": name,
        })

    def test_tracking_parameters_are_stripped(self):
        self.assertEqual(
            links.normalize("https://example.com/a?utm_source=x&id=1"),
            "https://example.com/a?id=1",
        )

    def test_trailing_punctuation_is_stripped(self):
        self.assertEqual(links.normalize("https://example.com/a。"), "https://example.com/a")

    def test_non_http_is_rejected(self):
        self.assertEqual(links.normalize("ftp://example.com"), "")
        self.assertEqual(links.normalize("javascript:alert(1)"), "")

    def test_same_link_from_two_people_dedupes(self):
        self.add("阿明", "看这个 https://example.com/a?utm_source=x", mins=10)
        self.add("小夏", "https://example.com/a?utm_source=y 我也看到了", mins=8)
        items = links.collect(self.store, now=self.now)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["count"], 2)
        self.assertEqual(sorted(items[0]["senders"]), ["小夏", "阿明"])

    def test_chat_scope(self):
        self.add("阿明", "https://example.com/a", chat="group:g1")
        self.add("老板", "https://example.com/b", chat="group:g2", name="另一个群")
        items = links.collect(self.store, chat_key="group:g2", now=self.now)
        self.assertEqual([item["url"] for item in items], ["https://example.com/b"])

    def test_plain_text_has_no_links(self):
        self.add("阿明", "今天没有链接")
        self.assertEqual(links.collect(self.store, now=self.now), [])


if __name__ == "__main__":
    unittest.main()

