"""音色克隆单测：体检、规范化、VoiceStudio 上传协议、坏音色处理、会话绑定。

不联网、不依赖真的 VoiceStudio：HTTP 全部用本地 mock。
"""

from __future__ import annotations

import io
import json
import os
import struct
import sys
import tempfile
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import voiceclone, voiceprofiles


def write_wav(path, seconds, freq=220, silent=False, peak=9000):
    """写一段 16k 单声道 WAV。silent=True 时全是 0，用来测静音拒绝。"""
    import math

    rate = 16000
    frames = bytearray()
    for i in range(int(rate * seconds)):
        value = 0 if silent else int(peak * math.sin(2 * math.pi * freq * i / rate))
        frames += struct.pack("<h", value)
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(frames))


class _FakeVoiceStudio(BaseHTTPRequestHandler):
    uploads = []
    fail_upload = False

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        if self.path.endswith("/v1/voices/add"):
            if type(self).fail_upload:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b'{"detail":"bad reference"}')
                return
            type(self).uploads.append({
                "path": self.path,
                "content_type": self.headers.get("Content-Type"),
                "body": body,
            })
            payload = json.dumps({"voice_id": "clone_new"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        # TTS：返回 1.5s 正弦 PCM，给 clone_voice 的"试一句"用。
        import math

        pcm = bytearray()
        for i in range(int(16000 * 1.5)):
            pcm += struct.pack("<h", int(10000 * math.sin(2 * math.pi * 200 * i / 16000)))
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.send_header("Content-Length", str(len(pcm)))
        self.end_headers()
        self.wfile.write(bytes(pcm))

    def do_GET(self):
        body = json.dumps({"voices": [{"voice_id": "default", "name": "Default"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class CloneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeVoiceStudio)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        _FakeVoiceStudio.uploads = []
        _FakeVoiceStudio.fail_upload = False
        self.dir = tempfile.mkdtemp(prefix="wxbot-clone-test-")
        self.cfg = {
            "tts_backend": "voicestudio",
            "tts_voicestudio_base": "http://127.0.0.1:%d/elevenlabs" % self.port,
            "tts_voicestudio_auto": True,
            "tts_voice": "",
        }
        self.sample = os.path.join(self.dir, "sample.wav")
        write_wav(self.sample, 8.0)

    def test_inspect_reports_duration_and_voiced_ratio(self):
        info = voiceclone.inspect_audio(self.sample)
        self.assertAlmostEqual(info["seconds"], 8.0, delta=0.2)
        self.assertGreater(info["voiced_ratio"], 0.9)
        self.assertGreater(info["peak"], 1000)

    def test_rejects_short_recording(self):
        short = os.path.join(self.dir, "short.wav")
        write_wav(short, 2.0)
        with self.assertRaises(voiceclone.CloneError) as ctx:
            voiceclone.clone_voice(self.cfg, short, "太短")
        self.assertIn("太短", str(ctx.exception))

    def test_rejects_silent_recording(self):
        silent = os.path.join(self.dir, "silent.wav")
        write_wav(silent, 10.0, silent=True)
        with self.assertRaises(voiceclone.CloneError) as ctx:
            voiceclone.clone_voice(self.cfg, silent, "静音")
        self.assertIn("静音", str(ctx.exception))

    def test_upload_uses_multipart_and_returns_voice_id(self):
        result = voiceclone.clone_voice(self.cfg, self.sample, "我的声音")
        self.assertEqual(result["voice_id"], "clone_new")
        self.assertEqual(result["name"], "我的声音")
        self.assertGreater(result["probe_seconds"], 0.5)
        upload = _FakeVoiceStudio.uploads[-1]
        self.assertEqual(upload["path"], "/elevenlabs/v1/voices/add")
        self.assertIn("multipart/form-data", upload["content_type"])
        self.assertIn(b'name="name"', upload["body"])
        self.assertIn(b"reference.wav", upload["body"])

    def test_upload_failure_is_reported(self):
        _FakeVoiceStudio.fail_upload = True
        with self.assertRaises(voiceclone.CloneError) as ctx:
            voiceclone.clone_voice(self.cfg, self.sample, "坏样本")
        self.assertIn("400", str(ctx.exception))

    def test_delete_refuses_default(self):
        with self.assertRaises(voiceclone.CloneError):
            voiceclone.delete_voice(self.cfg, "default")

    def test_wechat_samples_are_listed_newest_first(self):
        root = self.dir
        audio = os.path.join(root, "onebot_release", "onebot", "audio")
        os.makedirs(audio)
        for index, name in enumerate(["1_100.mp3", "2_300.mp3", "3_200.mp3"]):
            path = os.path.join(audio, name)
            with open(path, "wb") as handle:
                handle.write(b"x" * (10 + index))
            # 真实环境里 mtime 和文件名里的秒级时间戳一致，这里也保持一致。
            stamp = 1700000000 + int(name.split("_")[1].split(".")[0])
            os.utime(path, (stamp, stamp))
        items = voiceclone.wechat_voice_samples(root=root)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["name"], "2_300.mp3")

    def test_preview_wav_is_playable_header(self):
        data = voiceclone.preview_wav(self.sample)
        self.assertTrue(data.startswith(b"RIFF"))
        self.assertIn(b"WAVE", data[:16])
        self.assertGreater(len(data), 1000)

    def test_speaking_rate_requires_transcript(self):
        info = {"seconds": 10.0, "voiced_ratio": 1.0}
        self.assertIsNone(voiceclone.speaking_rate(info, ""))
        self.assertIsNone(voiceclone.speaking_rate(info, "喂"))
        rate = voiceclone.speaking_rate(info, "今天天气不错我们出去走走吧")
        self.assertGreater(rate, 1.0)
        self.assertLess(rate, 6.0)

    def test_speaking_rate_uses_voiced_time(self):
        # 同样 20 个字，有声占比低意味着实际说话时间短 → 语速更快。
        text = "今天天气不错我们出去走走吧顺便买点东西回来"
        fast = voiceclone.speaking_rate({"seconds": 10, "voiced_ratio": 0.3}, text)
        slow = voiceclone.speaking_rate({"seconds": 10, "voiced_ratio": 0.9}, text)
        self.assertGreater(fast, slow)


class VoiceBindTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot-voicebind-")
        self.book = voiceprofiles.VoiceBook(os.path.join(self.dir, "voice_profiles.json"))

    def test_bind_and_lookup(self):
        self.book.save("123@chatroom", "clone_a", "男声")
        self.assertEqual(self.book.voice_for("123@chatroom"), "clone_a")
        self.assertEqual(self.book.voice_for("group:123@chatroom"), "clone_a")

    def test_unbound_falls_back_to_default(self):
        self.assertEqual(self.book.voice_for("user:wxid_x", "global"), "global")

    def test_remove(self):
        self.book.save("user:wxid_x", "clone_a")
        self.assertTrue(self.book.remove("wxid_x"))
        self.assertIsNone(self.book.get("user:wxid_x"))

    def test_persists_across_instances(self):
        self.book.save("group:1@chatroom", "clone_a", "备注")
        other = voiceprofiles.VoiceBook(self.book.path)
        self.assertEqual(other.get("1@chatroom")["name"], "备注")

    def test_empty_voice_rejected(self):
        with self.assertRaises(ValueError):
            self.book.save("user:wxid_x", "")


if __name__ == "__main__":
    unittest.main()
