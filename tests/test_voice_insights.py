"""语音洞察单测：情绪标签解析、应答、关怀判定、周报、多模态发送组合。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import care, speech, voiceout, weekly
from botlib import control as control_mod
from botlib.transport import SendOutcome


class SpeechTagTests(unittest.TestCase):
    def test_clean_raw_tag(self):
        self.assertEqual(speech._clean_tag("<|HAPPY|>"), "HAPPY")
        self.assertEqual(speech._clean_tag("SAD"), "SAD")
        self.assertEqual(speech._clean_tag(""), "")

    def test_emotion_label_map_covers_model_values(self):
        for value in ("HAPPY", "SAD", "ANGRY", "NEUTRAL", "FEARFUL", "SURPRISED"):
            self.assertIn(value, speech.EMOTION_LABELS)

    def test_event_label_map(self):
        self.assertEqual(speech.EVENT_LABELS["BGM"], "背景音乐")
        self.assertEqual(speech.EVENT_LABELS["Speech"], "人声")


class EmotionSpeedTests(unittest.TestCase):
    def test_happy_is_faster_and_sad_is_slower(self):
        self.assertGreater(voiceout.emotion_speed("HAPPY", 1.0), 1.0)
        self.assertLess(voiceout.emotion_speed("SAD", 1.0), 1.0)
        self.assertEqual(voiceout.emotion_speed("NEUTRAL", 1.0), 1.0)

    def test_unknown_emotion_keeps_base(self):
        self.assertEqual(voiceout.emotion_speed("WHATEVER", 1.05), 1.05)
        self.assertEqual(voiceout.emotion_speed("", 0.9), 0.9)

    def test_speed_is_clamped(self):
        self.assertLessEqual(voiceout.emotion_speed("ANGRY", 1.2), 1.2)
        self.assertGreaterEqual(voiceout.emotion_speed("SAD", 0.7), 0.7)


class CareRuleTests(unittest.TestCase):
    def cfg(self, **values):
        base = {
            "care_mode": True,
            "care_min_hits": 2,
            "care_window_minutes": 30,
        }
        base.update(values)
        return base

    def noon(self):
        return time.mktime((2026, 12, 3, 14, 0, 0, 0, 0, -1))

    def test_needs_consecutive_hits(self):
        now = self.noon()
        hit, count = care.should_care(self.cfg(), [(now - 60, "SAD")], now)
        self.assertFalse(hit)
        self.assertEqual(count, 1)

    def test_two_hits_trigger(self):
        now = self.noon()
        history = [(now - 120, "SAD"), (now - 60, "ANGRY")]
        hit, count = care.should_care(self.cfg(), history, now)
        self.assertTrue(hit)
        self.assertEqual(count, 2)

    def test_old_hits_expire(self):
        now = self.noon()
        history = [(now - 3600, "SAD"), (now - 3000, "SAD")]
        hit, _ = care.should_care(self.cfg(), history, now)
        self.assertFalse(hit)

    def test_quiet_hours_block(self):
        night = time.mktime((2026, 12, 4, 3, 0, 0, 0, 0, -1))
        history = [(night - 60, "SAD"), (night - 30, "SAD")]
        hit, _ = care.should_care(self.cfg(), history, night)
        self.assertFalse(hit)

    def test_disabled_mode(self):
        now = self.noon()
        history = [(now - 60, "SAD"), (now - 30, "SAD")]
        hit, _ = care.should_care(self.cfg(care_mode=False), history, now)
        self.assertFalse(hit)

    def test_carebook_once_per_day(self):
        directory = tempfile.mkdtemp()
        book = care.CareBook(directory)
        when = self.noon()
        self.assertFalse(book.done_today("group:1@chatroom", when))
        book.mark("group:1@chatroom", "还好吗", when)
        self.assertTrue(book.done_today("group:1@chatroom", when))
        # 换个会话互不影响。
        self.assertFalse(book.done_today("user:wxid_x", when))


class WeeklyTests(unittest.TestCase):
    def test_collects_voice_rows(self):
        state = tempfile.mkdtemp()
        directory = os.path.join(state, "transcript")
        os.makedirs(directory)
        now = time.time()
        rows = [
            {"ts": now - 100, "role": "bot", "text": "早", "voice": {"seconds": 3.0, "backend": "say", "voice_id": "a"}},
            {"ts": now - 50, "role": "bot", "text": "晚", "voice": {"seconds": 4.5, "backend": "voicestudio", "voice_id": "a"}},
            {"ts": now - 10, "role": "bot", "text": "纯文字"},
        ]
        with open(os.path.join(directory, "group_1@chatroom.jsonl"), "w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        report = weekly.collect(state, now=now, days=7)
        self.assertEqual(report["totals"]["count"], 2)
        self.assertAlmostEqual(report["totals"]["seconds"], 7.5, places=1)
        text = weekly.render_text(report)
        self.assertIn("2 条语音", text)

    def test_empty_state(self):
        report = weekly.collect(tempfile.mkdtemp(), days=7)
        self.assertEqual(report["totals"]["count"], 0)
        self.assertIn("还没有语音", weekly.render_text(report))


class _FakeTransport:
    def __init__(self):
        self.calls = []

    def send(self, target, text, at_list=None, confirm_seconds=0.0):
        self.calls.append(("text", text))
        return SendOutcome(True, "ok")

    def send_media(self, target, **kwargs):
        kind = "image" if kwargs.get("image_base64") else (
            "video" if kwargs.get("video_base64") else "file"
        )
        self.calls.append((kind, kwargs.get("file_name") or ""))
        return SendOutcome(True, "ok")

    def send_voice(self, target, data, seconds, confirm_seconds=0.0):
        self.calls.append(("voice", seconds))
        return SendOutcome(True, "ok")


class MultiModalSendTests(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.media = os.path.join(self.state, "control_inbox")
        os.makedirs(self.media)
        self.cfg = {
            "state_dir": self.state,
            "control_token": "t" * 32,
            "control_media_dir": self.media,
            "control_max_image_mb": 10,
            "control_max_file_mb": 25,
            "control_max_bubbles": 5,
            "control_max_parts": 6,
            "echo_confirm_seconds": 0,
        }
        self.headers = {"Authorization": "Bearer " + self.cfg["control_token"]}

    def write(self, name, data=b"x" * 64):
        path = os.path.join(self.media, name)
        with open(path, "wb") as handle:
            handle.write(data)
        return name

    def test_combo_text_then_image(self):
        self.write("a.jpg")
        transport = _FakeTransport()
        body = json.dumps({
            "target": "wxid_a",
            "parts": [{"text": "看这个"}, {"image": "a.jpg"}],
        }).encode()
        result = control_mod.send(self.cfg, self.headers, body, transport)
        self.assertTrue(result["ok"])
        self.assertEqual(result["sent"], 2)
        self.assertEqual(transport.calls[0], ("text", "看这个"))
        self.assertEqual(transport.calls[1][0], "image")

    def test_combo_stops_on_bad_part(self):
        transport = _FakeTransport()
        body = json.dumps({
            "target": "wxid_a",
            "parts": [{"text": "先发这句"}, {"image": "missing.jpg"}],
        }).encode()
        result = control_mod.send(self.cfg, self.headers, body, transport)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "partial")
        self.assertEqual(result["sent"], 1)

    def test_video_is_sent_as_video(self):
        self.write("clip.mp4")
        transport = _FakeTransport()
        body = json.dumps({"target": "wxid_a", "video": "clip.mp4"}).encode()
        result = control_mod.send(self.cfg, self.headers, body, transport)
        self.assertTrue(result["ok"])
        self.assertEqual(result["kind"], "video")
        self.assertEqual(transport.calls[0][0], "video")

    def test_video_rejects_bad_extension(self):
        self.write("clip.exe")
        transport = _FakeTransport()
        body = json.dumps({"target": "wxid_a", "video": "clip.exe"}).encode()
        with self.assertRaises(control_mod.ControlError):
            control_mod.send(self.cfg, self.headers, body, transport)


if __name__ == "__main__":
    unittest.main()
