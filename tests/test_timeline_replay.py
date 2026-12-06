"""会话时间轴：锚点、前后页、空会话、缩略图回退。"""

from __future__ import annotations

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

    raw = b"\x00" + bytes([40, 90, 180]) * 8
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class TimelineReplayTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.brain = brain_mod.Brain(self.dir)
        self.key = "group:1@chatroom"
        self.ids = []
        for index in range(30):
            event_id = self.brain.index(self.key, {
                "role": "user",
                "sender": "阿明",
                "text": "第 %d 条" % index,
                "ts": 1_800_000_000 + index,
                "message_id": "m%d" % index,
            })
            self.ids.append(event_id)

    def test_bounds(self):
        bounds = self.brain.replay_bounds(self.key)
        self.assertTrue(bounds["ok"])
        self.assertEqual(bounds["count"], 30)
        self.assertEqual(bounds["min"], min(self.ids))
        self.assertEqual(bounds["max"], max(self.ids))

    def test_window_centered_on_id(self):
        data = self.brain.replay(chat_key=self.key, center=self.ids[10], before=3, after=3)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["items"]), 7)
        self.assertEqual(data["anchor"], self.ids[10])
        self.assertEqual(sum(1 for row in data["items"] if row.get("target")), 1)
        self.assertTrue(data["has_before"])
        self.assertTrue(data["has_after"])

    def test_unknown_anchor_falls_back_to_latest(self):
        data = self.brain.replay(chat_key=self.key, center=999999, before=2, after=2)
        self.assertTrue(data["ok"])
        self.assertEqual(data["anchor"], self.ids[-1])
        self.assertEqual(len(data["items"]), 3)
        self.assertFalse(data["has_after"])

    def test_empty_chat(self):
        data = self.brain.replay(chat_key="user:nobody", center=0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["items"], [])
        self.assertEqual(data["anchor"], 0)

    def test_thumbnail_fallback_by_message_id(self):
        """主行没有 image_key 时，同 message_id 的带图行也要能找到缩略图。"""
        tmp = tempfile.mkdtemp()
        store = brain_mod.Brain(tmp)
        path = os.path.join(tmp, "thumb.jpg")
        with open(path, "wb") as handle:
            handle.write(tiny_png())
        first = store.index("user:wxid_x", {
            "role": "user", "sender": "阿明", "text": "[图片]",
            "ts": time.time(), "message_id": "same-id",
        })
        # 同一条消息先入档、再挂缩略图；也应能从主行取到。
        second = store.index("user:wxid_x", {
            "role": "user", "sender": "阿明", "text": "[图片，缩略图]",
            "ts": time.time() + 1, "message_id": "same-id",
        })
        self.assertTrue(first and second)
        self.assertTrue(store.attach(second, path, kind="thumb", log=None))
        self.assertTrue(os.path.isfile(store.blob_path(first)))

    def test_pruned_body_still_finds_thumb(self):
        """正文被清理、只剩同消息的缩略图时也不能显示空图。"""
        tmp = tempfile.mkdtemp()
        store = brain_mod.Brain(tmp)
        path = os.path.join(tmp, "thumb.png")
        with open(path, "wb") as handle:
            handle.write(tiny_png())
        body = store.index("user:wxid_y", {
            "role": "user", "sender": "阿明", "text": "原话",
            "ts": time.time(), "message_id": "pair",
        })
        thumb = store.index("user:wxid_y", {
            "role": "user", "sender": "阿明", "text": "[缩略图]",
            "ts": time.time() + 1, "message_id": "pair",
        })
        store.attach(thumb, path, kind="thumb", log=None)
        self.assertNotEqual(store.blob_path(body), "")


if __name__ == "__main__":
    unittest.main()
