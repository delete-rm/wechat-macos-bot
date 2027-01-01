"""出站语音单测：TTS 后端选择、时长计算、VoiceStudio 协议、失败降级。

用本地 mock HTTP 服务模拟 VoiceStudio，不需要真的安装它，也不联网。
"""

from __future__ import annotations

import base64
import json
import os
import struct
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import voiceout
from botlib import control as control_mod
from botlib.transport import SendOutcome


def pcm_tone(seconds, rate=16000, freq=220):
    """生成一段正弦波 PCM16 单声道，用来代替 TTS 输出。"""
    import math

    total = int(rate * seconds)
    out = bytearray()
    for i in range(total):
        value = int(12000 * math.sin(2 * math.pi * freq * i / rate))
        out += struct.pack("<h", value)
    return bytes(out)


class _FakeVoiceStudio(BaseHTTPRequestHandler):
    pcm = b""
    calls = []

    def do_GET(self):
        if self.path.startswith("/elevenlabs/v1/voices"):
            body = json.dumps({
                "voices": [
                    {"voice_id": "default", "name": "默认"},
                    {"voice_id": "clone_x", "name": "我的克隆", "category": "cloned"},
                ]
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls.append({
            "path": self.path,
            "payload": payload,
            "headers": {k.lower(): v for k, v in dict(self.headers).items()},
        })
        body = type(self).pcm
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class VoiceStudioTests(unittest.TestCase):
    def setUp(self):
        _FakeVoiceStudio.pcm = pcm_tone(1.5)
        _FakeVoiceStudio.calls = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeVoiceStudio)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.base = "http://127.0.0.1:%d/elevenlabs" % self.port
        self.cfg = {
            "tts_backend": "voicestudio",
            "tts_voicestudio_base": self.base,
            "tts_voice": "clone_x",
        }

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_lists_voices(self):
        voices = voiceout.list_voices(self.cfg)
        self.assertEqual([v["id"] for v in voices], ["default", "clone_x"])
        self.assertEqual(voices[1]["name"], "我的克隆")

    def test_synthesize_uses_pcm_16000_and_voice_path(self):
        audio = voiceout.synthesize("你好呀", self.cfg)
        self.assertEqual(audio["backend"], "voicestudio")
        self.assertAlmostEqual(audio["seconds"], 1.5, places=2)
        call = _FakeVoiceStudio.calls[-1]
        self.assertIn("/v1/text-to-speech/clone_x", call["path"])
        self.assertIn("output_format=pcm_16000", call["path"])
        self.assertEqual(call["payload"]["text"], "你好呀")
        self.assertEqual(call["payload"]["model_id"], "eleven_multilingual_v2")

    def test_default_voice_when_unset(self):
        cfg = dict(self.cfg, tts_voice="")
        voiceout.synthesize("测试", cfg)
        self.assertIn("/v1/text-to-speech/default", _FakeVoiceStudio.calls[-1]["path"])

    def test_pcm_roundtrip_is_playable_wav(self):
        audio = voiceout.synthesize("听得到吗", self.cfg)
        pcm = base64.b64decode(audio["base64"])
        wav = voiceout.wav_header(pcm)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertEqual(wav[8:12], b"WAVE")
        self.assertEqual(struct.unpack("<I", wav[24:28])[0], 16000)
        self.assertEqual(struct.unpack("<H", wav[22:24])[0], 1)
        self.assertEqual(wav[44:], pcm)

    def test_api_key_is_sent_when_configured(self):
        cfg = dict(self.cfg, tts_api_key="secret123")
        voiceout.synthesize("测试", cfg)
        headers = _FakeVoiceStudio.calls[-1]["headers"]
        self.assertEqual(headers.get("xi-api-key"), "secret123")

    def test_speed_only_sent_in_supported_range(self):
        voiceout.synthesize("测试", dict(self.cfg, tts_speed=1.1))
        self.assertEqual(_FakeVoiceStudio.calls[-1]["payload"]["voice_settings"]["speed"], 1.1)
        voiceout.synthesize("测试", dict(self.cfg, tts_speed=2.5))
        self.assertNotIn("voice_settings", _FakeVoiceStudio.calls[-1]["payload"])

    def test_truncates_over_60_seconds(self):
        _FakeVoiceStudio.pcm = pcm_tone(75)
        audio = voiceout.synthesize("很长的一段话", self.cfg)
        self.assertTrue(audio["truncated"])
        self.assertAlmostEqual(audio["seconds"], voiceout.MAX_SECONDS, places=1)

    def test_cut_lands_on_pause_instead_of_mid_syllable(self):
        # 60s 有声 + 1.5s 停顿：切点应落在停顿里，且不能丢掉真正的语音。
        tone = pcm_tone(60)
        silence = b"\x00\x00" * int(voiceout.SAMPLE_RATE * 1.5)
        cut, truncated = voiceout._cut_at_pause(tone + silence, voiceout.MAX_SECONDS)
        self.assertTrue(truncated)
        self.assertAlmostEqual(
            voiceout.duration_of(cut), voiceout.MAX_SECONDS, delta=0.5
        )
        self.assertGreaterEqual(voiceout.duration_of(cut), 59.9)

    def test_trim_silence_drops_trailing_padding(self):
        tone = pcm_tone(2.0)
        padded = b"\x00\x00" * int(voiceout.SAMPLE_RATE * 1.2) + tone
        padded += b"\x00\x00" * int(voiceout.SAMPLE_RATE * 0.8)
        out = voiceout._trim_silence(padded)
        self.assertAlmostEqual(voiceout.duration_of(out), 2.0, delta=0.2)

    def test_trim_silence_rejects_all_silence(self):
        with self.assertRaises(voiceout.VoiceError):
            voiceout._trim_silence(b"\x00\x00" * voiceout.SAMPLE_RATE)

    def test_rejects_too_short_audio(self):
        _FakeVoiceStudio.pcm = pcm_tone(0.2)
        with self.assertRaises(voiceout.VoiceError):
            voiceout.synthesize("喂", self.cfg)

    def test_json_error_body_is_not_treated_as_pcm(self):
        original = _FakeVoiceStudio.pcm

        class JsonServer(_FakeVoiceStudio):
            def do_POST(self):
                body = json.dumps({"detail": {"status": "error"}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        _FakeVoiceStudio.pcm = original
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), JsonServer)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            cfg = dict(self.cfg, tts_voicestudio_base="http://127.0.0.1:%d/elevenlabs"
                       % httpd.server_address[1])
            with self.assertRaises(voiceout.VoiceError):
                voiceout.synthesize("测试", cfg)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_unreachable_backend_reports_clearly(self):
        cfg = dict(self.cfg, tts_voicestudio_base="http://127.0.0.1:1/elevenlabs")
        with self.assertRaises(voiceout.VoiceError) as ctx:
            voiceout.synthesize("测试", cfg)
        self.assertIn("VoiceStudio", str(ctx.exception))


class BackendChoiceTests(unittest.TestCase):
    def test_voicestudio_wins_in_auto_when_configured(self):
        cfg = {"tts_backend": "auto", "tts_voicestudio_base": "http://127.0.0.1:3900/elevenlabs"}
        ok, detail = voiceout.tts_available(cfg)
        self.assertTrue(ok)
        self.assertIn("VoiceStudio", detail)

    def test_voicestudio_auto_detects_default_port(self):
        cfg = {"tts_backend": "auto", "tts_voicestudio_auto": True}
        ok, detail = voiceout.tts_available(cfg)
        self.assertTrue(ok)
        self.assertIn("VoiceStudio", detail)
        self.assertIn(voiceout.VOICESTUDIO_DEFAULT_BASE, detail)

    def test_backend_chain_orders_voicestudio_first(self):
        cfg = {"tts_backend": "auto", "tts_voicestudio_auto": True}
        chain = voiceout.backend_chain(cfg)
        self.assertEqual(chain[0], "voicestudio")
        if voiceout.shutil.which("say"):
            self.assertIn("say", chain)

    def test_explicit_backend_only_uses_that_backend(self):
        chain = voiceout.backend_chain({"tts_backend": "say"})
        self.assertEqual(chain, ["say"] if voiceout.shutil.which("say") else [])

    def test_auto_falls_back_when_voicestudio_is_down(self):
        """配了 VoiceStudio 但服务没起时，必须能落到 say，而不是直接失败。

        这是最容易踩的坑：用户填了地址、以为配好了，实际一个字都发不出去。
        """
        if not voiceout.shutil.which("say"):
            self.skipTest("这台机器没有 say")
        cfg = {
            "tts_backend": "auto",
            "tts_voicestudio_base": "http://127.0.0.1:1/elevenlabs",
        }
        voiceout._PROBE.update({"at": 0.0, "ok": False, "base": ""})
        audio = voiceout.synthesize("降级测试", cfg)
        self.assertEqual(audio["backend"], "say")
        self.assertGreater(audio["seconds"], 0.5)

    def test_all_backends_failing_reports_every_reason(self):
        cfg = {
            "tts_backend": "voicestudio",
            "tts_voicestudio_base": "http://127.0.0.1:1/elevenlabs",
        }
        voiceout._PROBE.update({"at": 0.0, "ok": False, "base": ""})
        with self.assertRaises(voiceout.VoiceError) as ctx:
            voiceout.synthesize("测试", cfg)
        self.assertIn("VoiceStudio", str(ctx.exception))

    def test_say_backend_requires_say(self):
        ok, detail = voiceout.tts_available({"tts_backend": "say"})
        self.assertEqual(ok, bool(voiceout.shutil.which("say")))

    def test_no_backend_reports_actionable_hint(self):
        cfg = {"tts_backend": "api", "tts_api_base": ""}
        ok, detail = voiceout.tts_available(cfg)
        self.assertFalse(ok)
        self.assertIn("tts_api_base", detail)

    def test_clean_text_removes_markdown_and_links(self):
        cleaned = voiceout._clean_text("**重点** 看 https://example.com/a [图片] `code`")
        self.assertNotIn("**", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertNotIn("[图片]", cleaned)


class _FakeTransport:
    def __init__(self, outcome=None):
        self.sent = []
        self.outcome = outcome or SendOutcome(True, "ok")

    def send_voice(self, target, wav_bytes, seconds, confirm_seconds=0.0):
        self.sent.append({
            "target": target,
            "bytes": len(wav_bytes),
            "head": wav_bytes[:12],
            "seconds": seconds,
        })
        return self.outcome


class ControlVoiceSendTests(unittest.TestCase):
    def setUp(self):
        self._orig = voiceout.synthesize
        voiceout.synthesize = lambda text, cfg, voice="", workdir=None: {
            "base64": base64.b64encode(b"\x00\x00" * 1600).decode(),
            "seconds": 2.0,
            "samples": 1600,
            "cache_key": "k",
            "backend": "voicestudio",
            "truncated": False,
            "spoken": text,
        }
        self.addCleanup(self._restore)
        self.cfg = {"control_token": "t" * 24, "echo_confirm_seconds": 0}
        self.headers = {"Authorization": "Bearer " + self.cfg["control_token"]}

    def _restore(self):
        voiceout.synthesize = self._orig

    def test_voice_send_success(self):
        transport = _FakeTransport()
        raw = json.dumps({"target": "wxid_a", "voice": "你好"}).encode()
        result = control_mod.send(self.cfg, self.headers, raw, transport)
        self.assertTrue(result["ok"])
        self.assertEqual(result["kind"], "voice")
        self.assertEqual(result["seconds"], 2.0)
        self.assertEqual(transport.sent[0]["seconds"], 2.0)
        # 必须带合法 RIFF/WAVE 头，不能把裸 PCM 直接喂给 onebot 的 ffmpeg
        self.assertTrue(transport.sent[0]["head"].startswith(b"RIFF"))
        self.assertEqual(transport.sent[0]["head"][8:12], b"WAVE")
        self.assertEqual(transport.sent[0]["bytes"], 44 + 3200)

    def test_voice_rejects_at(self):
        transport = _FakeTransport()
        raw = json.dumps({
            "target": "1@chatroom", "voice": "你好", "at": ["wxid_x"],
        }).encode()
        with self.assertRaises(control_mod.ControlError):
            control_mod.send(self.cfg, self.headers, raw, transport)
        self.assertEqual(transport.sent, [])

    def test_voice_cannot_mix_with_text(self):
        transport = _FakeTransport()
        raw = json.dumps({"target": "wxid_a", "voice": "你好", "text": "嗨"}).encode()
        with self.assertRaises(control_mod.ControlError):
            control_mod.send(self.cfg, self.headers, raw, transport)

    def test_tts_failure_becomes_409_not_silent_success(self):
        def boom(text, cfg, voice="", workdir=None):
            raise voiceout.VoiceError("后端没开")

        voiceout.synthesize = boom
        transport = _FakeTransport()
        raw = json.dumps({"target": "wxid_a", "voice": "你好"}).encode()
        with self.assertRaises(control_mod.ControlError) as ctx:
            control_mod.send(self.cfg, self.headers, raw, transport)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(transport.sent, [])

    def test_empty_voice_text_rejected(self):
        transport = _FakeTransport()
        raw = json.dumps({"target": "wxid_a", "voice": "   "}).encode()
        with self.assertRaises(control_mod.ControlError):
            control_mod.send(self.cfg, self.headers, raw, transport)


if __name__ == "__main__":
    unittest.main()
