"""跨平台时间戳与媒体校验的回归测试。

这三处都是"不报错但算错"的坑，只在真机对话里才看得出来：

  1. OneBot 事件给毫秒，内部按秒存 → 撤回窗口从 120 秒缩成 120 毫秒。
  2. 台账把毫秒写进去，界面再乘 1000 → 时间显示成 5 万年后。
  3. wcferry 的 extra 是加密 .dat，按"文件存在"就当图 → 模型收到二进制。
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wcferry_bridge as bridge_mod
from botlib import messages, recent, recall, transcript
from botlib.timeutil import to_seconds


class TimeStampTests(unittest.TestCase):
    def test_seconds_and_milliseconds_normalize_to_seconds(self):
        now = time.time()
        self.assertAlmostEqual(to_seconds(now), now, places=3)
        self.assertAlmostEqual(to_seconds(int(now * 1000)), now, places=2)

    def test_missing_timestamp_falls_back(self):
        self.assertEqual(to_seconds(None, default=0.0), 0.0)
        self.assertEqual(to_seconds("garbage", default=0.0), 0.0)
        self.assertEqual(to_seconds(0, default=7.0), 7.0)

    def test_recent_log_accepts_millisecond_timestamps(self):
        """撤回回查表必须按秒算 TTL，毫秒进来不能永不过期。"""
        clock = [1_700_000_000.0]
        log = recent.RecentLog(limit=10, ttl_seconds=60, clock=lambda: clock[0])
        log.record(
            chat_key="group:g",
            sender="Neo",
            text="说错话了",
            message_id="1",
            ts=1_700_000_000_000,
        )
        self.assertEqual(len(log.for_chat("group:g")), 1)
        clock[0] = 1_700_000_000.0 + 61
        self.assertEqual(log.for_chat("group:g"), [])

    def test_recall_window_uses_seconds_on_both_sides(self):
        """锚点是秒、历史是毫秒时，120 秒窗口不能被算成 0.12 秒。"""
        now = time.time()
        history = [
            {"sender": "Neo", "text": "撤回我", "ts": now * 1000, "answered": False}
        ]
        hit = recall.find_target(
            {"revoker": "Neo", "ts": now, "newmsgid": ""}, history
        )
        self.assertIsNotNone(hit)
        self.assertEqual(hit["entry"]["text"], "撤回我")

    def test_transcript_stores_seconds(self):
        state = tempfile.mkdtemp(prefix="wxbot-tlog-")
        stamp = time.time()
        transcript.append(
            state,
            "user:wxid_a",
            {
                "role": "user",
                "text": "hi",
                "ts": int(stamp * 1000),
                "source": transcript.LIVE_SOURCE,
            },
        )
        path = transcript._file_for(state, "user:wxid_a")
        with open(path, encoding="utf-8") as handle:
            line = handle.readline().strip()
        import json

        entry = json.loads(line)
        self.assertAlmostEqual(entry["ts"], stamp, places=2)
        os.unlink(path)

    def test_event_time_becomes_seconds(self):
        event = {
            "post_type": "message",
            "message_type": "private",
            "user_id": "wxid_a",
            "sender": {"user_id": "wxid_a"},
            "message": [{"type": "text", "data": {"text": "hi"}}],
            "time": 1700000000 * 1000,
        }
        message = messages.event_to_message(event)
        self.assertEqual(message["time"], 1700000000)


class MediaFileTests(unittest.TestCase):
    def test_encrypted_dat_is_not_treated_as_image(self):
        directory = tempfile.mkdtemp(prefix="wcferry-dat-")
        path = os.path.join(directory, "a.dat")
        with open(path, "wb") as handle:
            handle.write(b"\x00\x01\x02encrypted-wechat-image" * 4)
        self.assertFalse(bridge_mod._is_image_file(path))

    def test_png_magic_is_recognized_without_extension(self):
        directory = tempfile.mkdtemp(prefix="wcferry-png-")
        path = os.path.join(directory, "noext")
        with open(path, "wb") as handle:
            handle.write(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
                b"\x00\x00\x00\x01\x08\x06\x00\x00\x00"
            )
        self.assertTrue(bridge_mod._is_image_file(path))

    def test_missing_file_is_not_an_image(self):
        self.assertFalse(bridge_mod._is_image_file("/nope/definitely-missing.jpg"))
        self.assertFalse(bridge_mod._is_image_file(""))


if __name__ == "__main__":
    unittest.main()
