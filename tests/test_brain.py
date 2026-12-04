"""本地第二大脑：中文检索、撤回归档、原图存取与越权防护。"""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import time
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import brain as brain_mod


def tiny_png():
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"\x00" + bytes([200, 40, 40]) * 8
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class TokenTests(unittest.TestCase):
    def test_chinese_is_split_into_bigrams(self):
        tokens = brain_mod.tokens_for("我要搬家")
        self.assertIn("搬家", tokens)
        self.assertIn("我要", tokens)

    def test_english_words_are_kept(self):
        self.assertIn("typeerror", brain_mod.tokens_for("TypeError at line 42"))

    def test_punctuation_and_emoji_do_not_break(self):
        tokens = brain_mod.tokens_for("好的！！😀")
        self.assertIn("好的", tokens)

    def test_recall_intent_only_matches_memory_questions(self):
        self.assertTrue(brain_mod.wants_archive("你还记得上次说的搬家吗"))
        self.assertTrue(brain_mod.wants_archive("翻一下聊天记录"))
        self.assertFalse(brain_mod.wants_archive("今天天气不错"))

    def test_loose_recall_triggers(self):
        self.assertTrue(brain_mod.wants_archive("那个合同定了吗"))
        self.assertTrue(brain_mod.wants_archive("昨天说的那个事儿怎么样了"))
        self.assertFalse(brain_mod.wants_archive("那个电影好看吗"))

    def test_synonym_expansion(self):
        tokens = brain_mod.expand_query("合同")
        self.assertIn("协议", tokens)
        self.assertIn("签约", tokens)

    def test_image_intent_requires_explicit_request(self):
        self.assertTrue(brain_mod.wants_image("把上次那张截图再发一下"))
        self.assertFalse(brain_mod.wants_image("这个图挺好看"))


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.brain = brain_mod.Brain(self.dir)

    def put(self, text, mid, **extra):
        record = {
            "role": "user",
            "sender": "阿明",
            "text": text,
            "ts": time.time() + int(extra.pop("offset", 0)),
            "message_id": mid,
            "chat_name": "测试群",
        }
        record.update(extra)
        return self.brain.index("group:1@chatroom", record)

    def test_exact_query_hits(self):
        self.put("下周三我搬去杭州，房子找好了", "m1")
        texts = [item["text"] for item in self.brain.search("搬去杭州")]
        self.assertEqual(texts, ["下周三我搬去杭州，房子找好了"])

    def test_loose_recall_falls_back_to_single_char(self):
        self.put("下周三我搬去杭州", "m1")
        self.assertTrue(self.brain.search("搬家"))

    def test_duplicate_message_id_is_updated_not_duplicated(self):
        self.put("旧内容", "m1")
        self.put("新内容", "m1")
        self.assertEqual(self.brain.stats()["total"], 1)
        self.assertEqual(self.brain.search("新内容")[0]["text"], "新内容")

    def test_empty_query_lists_recent(self):
        self.put("第一条", "m1", offset=0)
        self.put("第二条", "m2", offset=1)
        self.assertEqual(self.brain.search("")[0]["text"], "第二条")

    def test_chat_filter(self):
        self.put("群里的搬家计划", "m1")
        self.brain.index("user:wxid_a", {
            "role": "user", "sender": "阿明", "text": "私聊的搬家计划",
            "ts": time.time(), "message_id": "m2",
        })
        hits = self.brain.search("搬家", chat_key="user:wxid_a")
        self.assertEqual([h["text"] for h in hits], ["私聊的搬家计划"])

    def test_context_is_rendered_with_warning(self):
        self.put("下周三我搬去杭州", "m1")
        text = self.brain.context_for("还记得搬家吗")
        self.assertIn("本地聊天档案", text)
        self.assertIn("搬去杭州", text)


class RecallTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.brain = brain_mod.Brain(self.dir)

    def test_existing_message_is_marked_recalled(self):
        self.brain.index("user:wxid_a", {
            "role": "user", "text": "这句马上撤回", "ts": time.time(),
            "message_id": "m1", "sender": "阿明",
        })
        event_id = self.brain.mark_recalled(
            "user:wxid_a", "m1", by="阿明", text="这句马上撤回"
        )
        self.assertTrue(event_id)
        hits = self.brain.search("", kind="recalled")
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0]["recalled"])
        self.assertEqual(hits[0]["recall_by"], "阿明")

    def test_unknown_message_is_inserted_as_recalled(self):
        self.brain.mark_recalled("user:wxid_a", "m9", by="阿明", text="内存里已经没了")
        hits = self.brain.search("内存", kind="recalled")
        self.assertEqual(hits[0]["text"], "内存里已经没了")

    def test_recall_without_text_and_without_row_is_ignored(self):
        self.assertEqual(self.brain.mark_recalled("user:wxid_a", "m9"), 0)
        self.assertEqual(self.brain.stats()["total"], 0)


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.brain = brain_mod.Brain(self.dir)
        self.png = os.path.join(self.dir, "seed.png")
        with open(self.png, "wb") as handle:
            handle.write(tiny_png())

    def test_image_is_attached_and_returned(self):
        self.brain.index("group:1@chatroom", {
            "role": "user", "text": "报错截图 [图片]", "ts": time.time(),
            "message_id": "m1", "sender": "小李",
        })
        saved = self.brain.attach_to_message("group:1@chatroom", "m1", [self.png], kind="image")
        self.assertEqual(saved, 1)
        hit = self.brain.find_image("group:1@chatroom", "报错")
        self.assertTrue(hit)
        with open(hit["path"], "rb") as handle:
            self.assertTrue(handle.read().startswith(b"\x89PNG"))

    def test_attach_is_deduplicated_by_content(self):
        self.brain.index("group:1@chatroom", {
            "role": "user", "text": "同一张图", "ts": time.time(), "message_id": "m1",
        })
        self.brain.attach_to_message("group:1@chatroom", "m1", [self.png], kind="image")
        self.brain.attach_to_message("group:1@chatroom", "m1", [self.png], kind="image")
        self.assertEqual(self.brain.stats()["bytes"], os.path.getsize(self.png))

    def test_blob_path_rejects_unknown_event(self):
        self.assertEqual(self.brain.blob_path(999), "")

    def test_find_image_falls_back_to_latest_when_query_misses(self):
        """对方在明确索取一张图时，关键词没命中也要给最近一张，而不是沉默。"""
        self.brain.index("group:1@chatroom", {
            "role": "user", "text": "截图一 [图片]", "ts": time.time() - 60,
            "message_id": "m1",
        })
        self.brain.attach_to_message("group:1@chatroom", "m1", [self.png], kind="image")
        hit = self.brain.find_image("group:1@chatroom", "完全不相干的词")
        self.assertTrue(hit)
        self.assertTrue(hit["path"])

    def test_find_image_returns_none_without_any_archive(self):
        self.assertIsNone(self.brain.find_image("group:1@chatroom", "任意"))

    def test_missing_source_file_is_ignored(self):
        self.brain.index("group:1@chatroom", {
            "role": "user", "text": "没有图", "ts": time.time(), "message_id": "m1",
        })
        saved = self.brain.attach_to_message(
            "group:1@chatroom", "m1", ["/definitely/not/here.png"], kind="image"
        )
        self.assertEqual(saved, 0)


class ImportTests(unittest.TestCase):
    def test_imports_live_and_skips_synthetic(self):
        state = tempfile.mkdtemp()
        transcript_dir = os.path.join(state, "transcript")
        os.makedirs(transcript_dir)
        with open(os.path.join(transcript_dir, "user_wxid_a.jsonl"), "w", encoding="utf-8") as handle:
            for record in [
                {"role": "user", "key": "user:wxid_a", "text": "真实消息", "ts": time.time(), "source": "live"},
                {"role": "user", "key": "user:wxid_a", "text": "假消息", "ts": time.time(), "synthetic": True},
                {"role": "skip", "key": "user:wxid_a", "text": "跳过原因", "ts": time.time(), "source": "live"},
            ]:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        brain = brain_mod.Brain(state)
        self.assertEqual(brain.import_transcripts(state), 1)
        self.assertEqual(brain.stats()["total"], 1)
        self.assertEqual(brain.search("真实")[0]["text"], "真实消息")

    def test_prune_by_age(self):
        state = tempfile.mkdtemp()
        brain = brain_mod.Brain(state)
        brain.index("user:wxid_a", {
            "role": "user", "text": "很久以前", "ts": time.time() - 400 * 86400,
            "message_id": "old",
        })
        brain.index("user:wxid_a", {
            "role": "user", "text": "刚刚", "ts": time.time(), "message_id": "new",
        })
        self.assertEqual(brain.prune(ttl_days=180), 1)
        self.assertEqual(brain.stats()["total"], 1)
        self.assertEqual(brain.search("")[0]["text"], "刚刚")


if __name__ == "__main__":
    unittest.main()
