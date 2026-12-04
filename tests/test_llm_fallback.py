"""备用模型降级：网关失败时换模型、成功即停、全失败报错、关闭后不降级。"""

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import config, llm


class _Gateway(BaseHTTPRequestHandler):
    calls = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        model = body.get("model")
        type(self).calls.append(model)
        if str(model).startswith("bad"):
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b'{"error":"upstream down"}')
            return
        if model == "empty":
            payload = {
                "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
        else:
            payload = {
                "choices": [{"message": {"content": f"来自 {model}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Gateway)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Gateway.calls = []
        llm._BREAKER.clear()
        self.base = f"http://127.0.0.1:{self.port}/v1"

    def cfg(self, model="bad", **extra):
        data = {
            "model": model,
            "api_base": self.base,
            "api_key": "k",
            "max_tokens": 100,
        }
        data.update(extra)
        return data

    def test_fallback_used_on_gateway_error(self):
        text = llm.complete(
            cfg=self.cfg(llm_fallbacks=["good"]),
            messages=[{"role": "user", "content": "hi"}],
        )
        self.assertEqual(text, "来自 good")
        self.assertEqual(_Gateway.calls, ["bad", "good"])

    def test_stops_after_first_success(self):
        llm.complete(
            cfg=self.cfg(model="good", llm_fallbacks=["good2", "good3"]),
            messages=[{"role": "user", "content": "hi"}],
        )
        self.assertEqual(_Gateway.calls, ["good"])

    def test_all_failed_raises(self):
        with self.assertRaises(llm.ModelUnavailable):
            llm.complete(
                cfg=self.cfg(llm_fallbacks=["bad2", "bad"]),
                messages=[{"role": "user", "content": "hi"}],
            )

    def test_disabled_does_not_fallback(self):
        with self.assertRaises(RuntimeError):
            llm.complete(
                cfg=self.cfg(llm_fallbacks=["good"], llm_fallback_enabled=False),
                messages=[{"role": "user", "content": "hi"}],
            )
        self.assertEqual(_Gateway.calls, ["bad"])

    def test_empty_reply_is_not_fallback(self):
        with self.assertRaises(llm.EmptyReply):
            llm.complete(
                cfg=self.cfg(model="empty", llm_fallbacks=["good"]),
                messages=[{"role": "user", "content": "hi"}],
            )
        self.assertEqual(_Gateway.calls, ["empty"])

    def test_custom_base_in_fallback(self):
        text = llm.complete(
            cfg=self.cfg(llm_fallbacks=[f"good|{self.base}|other-key"]),
            messages=[{"role": "user", "content": "hi"}],
        )
        self.assertEqual(text, "来自 good")

    def test_config_normalizes_fallbacks(self):
        cfg = config.normalize({
            "llm_fallbacks": ["a", "a", "", {"model": "b"}, 3],
        })
        self.assertEqual(cfg["llm_fallbacks"], ["a", "b", "3"])
        self.assertTrue(cfg["llm_fallback_enabled"])
        capped = config.normalize({"llm_fallbacks": [f"m{i}" for i in range(9)]})
        self.assertEqual(len(capped["llm_fallbacks"]), 5)

    def test_chain_skips_primary(self):
        chain = llm._fallback_chain(self.cfg(model="same", llm_fallbacks=["same", "other"]))
        self.assertEqual([item["model"] for item in chain], ["other"])

    def test_background_cfg_switches_model(self):
        cfg = self.cfg(
            model="chat",
            llm_fallbacks=["chat-fb"],
            background_model="cheap",
            background_api_base="http://other/v1",
            background_api_key="bg",
            background_fallbacks=["cheap-fb"],
        )
        bg = llm.background_cfg(cfg, max_tokens=300)
        self.assertEqual(bg["model"], "cheap")
        self.assertEqual(bg["api_base"], "http://other/v1")
        self.assertEqual(bg["api_key"], "bg")
        self.assertEqual(bg["llm_fallbacks"], ["cheap-fb"])
        self.assertEqual(bg["max_tokens"], 300)
        # 原配置不该被改动
        self.assertEqual(cfg["model"], "chat")

    def test_background_cfg_empty_keeps_primary(self):
        cfg = self.cfg(model="chat")
        bg = llm.background_cfg(cfg)
        self.assertEqual(bg["model"], "chat")
        self.assertEqual(bg["api_base"], self.base)

    def test_local_cfg(self):
        cfg = self.cfg(model="chat", local_model="qwen2.5:7b")
        local = llm.local_cfg(cfg)
        self.assertEqual(local["model"], "qwen2.5:7b")
        self.assertEqual(local["api_base"], "http://127.0.0.1:11434/v1")
        self.assertEqual(local["llm_fallbacks"], [])
        self.assertIsNone(llm.local_cfg(self.cfg(model="chat")))

    def test_falls_back_to_local_model(self):
        # 主模型和备用都指向坏网关，本机模型指向同一台 mock（good）。
        cfg = self.cfg(
            llm_fallbacks=["bad2"],
            local_model="good",
            local_api_base=self.base,
        )
        text = llm.complete(cfg=cfg, messages=[{"role": "user", "content": "hi"}])
        self.assertEqual(text, "来自 good")
        self.assertEqual(_Gateway.calls, ["bad", "bad2", "good"])

    def test_local_disabled(self):
        cfg = self.cfg(
            local_model="good",
            local_api_base=self.base,
            local_fallback_enabled=False,
        )
        with self.assertRaises(RuntimeError):
            llm.complete(cfg=cfg, messages=[{"role": "user", "content": "hi"}])
        self.assertEqual(_Gateway.calls, ["bad"])

    def test_breaker_skips_dead_primary(self):
        cfg = self.cfg(llm_fallbacks=["good"])
        for _ in range(llm._BREAKER_THRESHOLD):
            llm.complete(cfg=cfg, messages=[{"role": "user", "content": "hi"}])
        tries_before = len(_Gateway.calls)
        text = llm.complete(cfg=cfg, messages=[{"role": "user", "content": "hi"}])
        self.assertEqual(text, "来自 good")
        # 熔断后不应再拿坏模型试一次
        self.assertEqual(_Gateway.calls[tries_before:], ["good"])

    def test_breaker_recovers_after_success(self):
        cfg = self.cfg(model="good")
        llm._BREAKER.clear()
        llm._breaker_fail(cfg, RuntimeError("boom"))
        llm.complete(cfg=cfg, messages=[{"role": "user", "content": "hi"}])
        self.assertFalse(any(row["model"] == "good" for row in llm.breaker_status()))

    def test_breaker_status_shape(self):
        cfg = self.cfg(model="bad")
        llm._breaker_fail(cfg, RuntimeError("boom"))
        rows = llm.breaker_status()
        self.assertTrue(rows)
        row = rows[0]
        for key in ("api_base", "model", "fails", "open", "retry_in", "last"):
            self.assertIn(key, row)

    def test_breaker_state_is_persisted(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "llm_breaker.json")
            llm.set_breaker_path(path)
            try:
                cfg = self.cfg(model="bad")
                for _ in range(llm._BREAKER_THRESHOLD):
                    llm._breaker_fail(cfg, RuntimeError("boom"))
                with open(path, encoding="utf-8") as handle:
                    saved = json.load(handle)
                self.assertEqual(saved["items"][0]["model"], "bad")
                self.assertTrue(saved["items"][0]["open"])
            finally:
                llm.set_breaker_path("")


class LocalReplyTests(unittest.TestCase):
    def setUp(self):
        from botlib import localreply

        self.mod = localreply
        self.mod.LAST.clear()

    def test_greeting_and_thanks(self):
        self.assertEqual(self.mod.reply("在吗", key="g"), self.mod.GREETING)
        self.assertEqual(self.mod.reply("谢谢", key="g"), self.mod.THANKS)

    def test_only_once_per_gap(self):
        self.assertEqual(self.mod.reply("在吗", key="g"), self.mod.GREETING)
        self.assertEqual(self.mod.reply("在吗", key="g"), "")
        self.assertTrue(self.mod.reply("在吗", key="g", now=10**12))

    def test_question_gets_honest_answer(self):
        text = self.mod.reply("这个怎么弄？", key="g")
        self.assertEqual(text, self.mod.UNKNOWN)

    def test_statement_is_silent(self):
        self.assertEqual(self.mod.reply("今天天气不错", key="g"), "")
        self.assertEqual(self.mod.reply("", key="g"), "")


if __name__ == "__main__":
    unittest.main()


class BrokenJsonTests(unittest.TestCase):
    """网关 200 但返回 HTML / 空体时必须降级，而不是抛到调用方。"""

    def setUp(self):
        llm._BREAKER.clear()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _HtmlGateway)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_html_200_falls_back(self):
        base = "http://127.0.0.1:%d/v1" % self.port
        text = llm.complete(
            cfg={
                "model": "html",
                "api_base": base,
                "api_key": "k",
                "max_tokens": 50,
                "llm_fallbacks": ["good"],
            },
            messages=[{"role": "user", "content": "hi"}],
        )
        self.assertTrue(text)


class _HtmlGateway(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if body.get("model") == "html":
            data = b"<html><body>gateway error</body></html>"
            self.send_response(200)
        else:
            data = json.dumps({
                "choices": [{"message": {"content": "好"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }).encode()
            self.send_response(200)
        self.send_header("Content-Type", "text/html" if body.get("model") == "html"
                         else "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class PrivacyMaskTests(unittest.TestCase):
    """发往模型的文本要脱敏，回复里的占位符要能还原。"""

    def setUp(self):
        from botlib import privacy

        self.mod = privacy

    def test_phone_email_id_masked(self):
        text, mapping = self.mod.mask(
            "手机 13812345678，邮箱 a@b.com，身份证 110105199003071234"
        )
        self.assertNotIn("13812345678", text)
        self.assertNotIn("a@b.com", text)
        self.assertNotIn("110105199003071234", text)
        self.assertEqual(len(mapping), 3)

    def test_restore_roundtrip(self):
        raw = "电话 13900001111"
        masked, mapping = self.mod.mask(raw)
        self.assertEqual(self.mod.restore(masked, mapping), raw)

    def test_order_number_not_masked(self):
        text, mapping = self.mod.mask("订单号 1234567890123456 今天到")
        self.assertIn("1234567890123456", text)
        self.assertEqual(mapping, {})

    def test_complete_private_sends_masked(self):
        seen = {}

        def fake_post(cfg, messages, timeout):
            seen["messages"] = messages
            return (
                {"usage": {"prompt_tokens": 1, "completion_tokens": 1}},
                {"message": {"content": "收到，号码【手机1】"}},
                "收到，号码【手机1】",
            )

        original = llm._post
        llm._post = fake_post
        try:
            text = llm.complete_private(
                cfg={"model": "m", "api_base": "http://x", "privacy_mask": True},
                messages=[{"role": "user", "content": "我号码 13812345678"}],
            )
        finally:
            llm._post = original
        self.assertNotIn("13812345678", seen["messages"][0]["content"])
        self.assertIn("13812345678", text)

    def test_complete_private_can_be_disabled(self):
        seen = {}

        def fake_post(cfg, messages, timeout):
            seen["messages"] = messages
            return ({}, {"message": {"content": "ok"}}, "ok")

        original = llm._post
        llm._post = fake_post
        try:
            llm.complete_private(
                cfg={"model": "m", "api_base": "http://x", "privacy_mask": False},
                messages=[{"role": "user", "content": "我号码 13812345678"}],
            )
        finally:
            llm._post = original
        self.assertIn("13812345678", seen["messages"][0]["content"])


class OutGuardTests(unittest.TestCase):
    """出站质检：不能让模型把设定或占位符发到群里。"""

    def setUp(self):
        from botlib import outguard

        self.mod = outguard

    def test_system_prompt_echo_dropped(self):
        for text in ("根据我的设定，我是一个群聊助手", "作为一个AI助手，我不能……"):
            clean, dropped, _ = self.mod.check(text)
            self.assertTrue(dropped, text)
            self.assertEqual(clean, "")

    def test_normal_reply_passes(self):
        clean, dropped, _ = self.mod.check("明天下午三点开会")
        self.assertFalse(dropped)
        self.assertEqual(clean, "明天下午三点开会")

    def test_placeholder_removed(self):
        clean, dropped, _ = self.mod.check("号码是【手机1】")
        self.assertFalse(dropped)
        self.assertNotIn("【手机1】", clean)

    def test_special_tokens_stripped(self):
        clean, dropped, _ = self.mod.check("<|im_start|>在的<|im_end|>")
        self.assertFalse(dropped)
        self.assertEqual(clean, "在的")

    def test_only_marker_dropped(self):
        clean, dropped, _ = self.mod.check("[SKIP]")
        self.assertTrue(dropped)
        self.assertEqual(clean, "")
