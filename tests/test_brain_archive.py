"""入站媒体归档：不触发回复的图片也必须进档案。

群里绝大多数图片都不会 @ bot，如果只在「决定回复」之后才归档，
「找上周那张截图」就永远缺料。这里直接验后台归档这条路。
"""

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

    raw = b"\x00" + bytes([30, 90, 200]) * 8
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class ArchiveWithoutReplyTests(unittest.TestCase):
    def setUp(self):
        import bot

        self.bot = bot
        self.state = tempfile.mkdtemp()
        self.store = brain_mod.Brain(self.state)
        self._saved_brain = bot.BRAIN
        self._saved_cfg = dict(bot.CFG)
        bot.BRAIN = self.store
        bot.CFG["brain_enabled"] = True
        bot.CFG["brain_archive_media"] = True

        self.png = os.path.join(self.state, "shot.png")
        with open(self.png, "wb") as handle:
            handle.write(tiny_png())

    def tearDown(self):
        self.bot.BRAIN = self._saved_brain
        self.bot.CFG.clear()
        self.bot.CFG.update(self._saved_cfg)

    def wait_for(self, predicate, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def message(self, **extra):
        base = {
            "chat_type": "group",
            "group_id": "123@chatroom",
            "user_id": "wxid_a",
            "sender_name": "小李",
            "text": "[图片]",
            "message_id": "m-1",
            "time": time.time(),
        }
        base.update(extra)
        return base

    def test_group_image_is_archived(self):
        key = "group:123@chatroom"
        self.store.index(key, {
            "role": "user", "sender": "小李", "text": "[图片]",
            "ts": time.time(), "message_id": "m-1", "chat_name": "项目群",
        })
        self.bot._archive_media_async(
            key, self.message(images=[self.png], text="[图片] 这是报错截图")
        )
        self.assertTrue(
            self.wait_for(lambda: self.store.search("", kind="image")),
            "没有 @ bot 的群图片没有进档案",
        )
        hit = self.store.search("", kind="image")[0]
        self.assertTrue(hit["has_image"])
        self.assertTrue(os.path.isfile(self.store.blob_path(hit["id"])))

    def test_plain_text_is_not_archived_as_media(self):
        key = "group:123@chatroom"
        self.store.index(key, {
            "role": "user", "sender": "小李", "text": "纯文字",
            "ts": time.time(), "message_id": "m-2",
        })
        self.bot._archive_media_async(key, self.message(message_id="m-2", text="纯文字"))
        time.sleep(0.2)
        self.assertEqual(self.store.stats()["images"], 0)


if __name__ == "__main__":
    unittest.main()


class ImageTextArchiveTests(unittest.TestCase):
    """图里的文字要能被搜到：OCR 结果追加进档案，不覆盖原消息。"""

    def setUp(self):
        import bot

        self.bot = bot
        self.state = tempfile.mkdtemp()
        self.store = brain_mod.Brain(self.state)
        self._saved_brain = bot.BRAIN
        self._saved_cfg = dict(bot.CFG)
        self._saved_vision = bot.VISION
        bot.BRAIN = self.store
        bot.CFG["image_ocr_archive"] = True
        bot.CFG["image_ocr_archive_chars"] = 200

    def tearDown(self):
        self.bot.BRAIN = self._saved_brain
        self.bot.VISION = self._saved_vision
        self.bot.CFG.clear()
        self.bot.CFG.update(self._saved_cfg)

    def test_ocr_text_is_appended(self):
        key = "group:123@chatroom"
        self.store.index(key, {
            "role": "user", "sender": "小李", "text": "[图片] 看这个",
            "ts": time.time(), "message_id": "m-9",
        })

        class FakeVision:
            def ocr_text(self, path, min_confidence=0.3):
                return "验证码 8842\n订单号 A-19", None

        self.bot.VISION = FakeVision()
        self.bot._archive_image_text(key, "m-9", "/tmp/x.png")
        hits = self.store.search("验证码")
        self.assertTrue(hits, "OCR 文字没有进档案")
        self.assertIn("看这个", hits[0]["text"])
        self.assertIn("8842", hits[0]["text"])

    def test_empty_ocr_keeps_message_untouched(self):
        key = "group:123@chatroom"
        self.store.index(key, {
            "role": "user", "sender": "小李", "text": "原话",
            "ts": time.time(), "message_id": "m-10",
        })

        class BlankVision:
            def ocr_text(self, path, min_confidence=0.3):
                return "", None

        self.bot.VISION = BlankVision()
        self.bot._archive_image_text(key, "m-10", "/tmp/x.png")
        hits = self.store.search("原话")
        self.assertEqual(hits[0]["text"], "原话")
