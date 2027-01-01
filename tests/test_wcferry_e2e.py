"""端到端回归：假 wcferry → 真桥 → 真 bot，验证整条 Windows 链路。

单测只覆盖桥的调度逻辑，但真出事故的地方在「桥和 bot 接缝」：

  1. 桥发出去的事件签名对不对，bot 愿不愿意收；
  2. 图片先到、文字后到时，bot 拼出来的 prompt 里有没有图、有没有 OCR；
  3. bot 的回复能不能经 `/send_private_msg` 落回 wcferry。

这里用假的 Wcf 喂消息，桥仍然走真实的 HTTP + HMAC 签名，bot 也是真的
`bot.Handler`，只有 `llm.complete` 被替换成桩。不连微信、不联网、不写正式目录。
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wcferry_bridge as bridge_mod

# 1x1 透明 PNG：够 vision.prepare 认出格式并内联。
PNG_1PX = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00"
    b"\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class E2EMsg:
    def __init__(self, kind=1, msg_id="1", content="", extra="", thumb="",
                 sender="wxid_a", roomid="", xml="", is_self=0):
        self.type = kind
        self.id = msg_id
        self.ts = int(time.time())
        self.xml = xml
        self.sender = sender
        self.roomid = roomid
        self.content = content
        self.thumb = thumb
        self.extra = extra
        self._is_self = is_self

    def from_self(self):
        return self._is_self == 1

    def from_group(self):
        return bool(self.roomid)


class E2EWcf:
    """假 wcferry：下载返回真图，OCR 返回固定文字，发送只记账。"""

    def __init__(self, image_path):
        self.image_path = image_path
        self.sent = []
        self.ocr_calls = []

    def is_login(self):
        return True

    def get_self_wxid(self):
        return "wxid_self"

    def is_receiving_msg(self):
        return True

    def enable_receiving_msg(self):
        return True

    def get_msg(self, block=True):
        time.sleep(0.03)
        raise type("Empty", (Exception,), {})()

    def get_ocr_result(self, extra, timeout=2):
        self.ocr_calls.append(extra)
        return "这是一张报错截图 ERROR 42"

    def download_image(self, msg_id, extra, directory, timeout=20):
        return self.image_path

    def get_audio_msg(self, msg_id, directory, timeout=10):
        return ""

    def download_video(self, msg_id, thumb, directory, timeout=30):
        return ""

    def send_text(self, msg, receiver, aters=""):
        self.sent.append(("text", msg, receiver, aters))
        return 0

    def send_image(self, path, receiver):
        self.sent.append(("image", path, receiver, ""))
        return 0

    def send_file(self, path, receiver):
        self.sent.append(("file", path, receiver, ""))
        return 0

    def send_emotion(self, path, receiver):
        self.sent.append(("emoji", path, receiver, ""))
        return 0

    def disable_recv_msg(self):
        return 0

    def cleanup(self):
        return None


class BridgeToBotTests(unittest.TestCase):
    """一条图片 + 一句文字，必须走完整条链路。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="wxbot-e2e-")
        state = cls.tmp.name
        cls.state = state
        media_dir = os.path.join(state, "media")
        os.makedirs(media_dir, exist_ok=True)
        cls.image_path = os.path.join(media_dir, "shot.png")
        with open(cls.image_path, "wb") as handle:
            handle.write(PNG_1PX)

        cls.config_path = os.path.join(state, "bot_config.json")
        with open(cls.config_path, "w", encoding="utf-8") as handle:
            json.dump({
                "bot_wxid": "",
                "bot_name": "小号",
                "model": "stub",
                "token": "E2EToken",
                "event_token": "",
                "state_dir": state,
                "api_base": "http://127.0.0.1:1/v1",
                "api_key": "",
                "reply_private": True,
                "web_search": False,
                "image_ocr": True,
                "image_understanding": True,
                "sticker_understanding": False,
                "sticker_learn": False,
                "voice_understanding": False,
                "video_understanding": False,
                "file_understanding": False,
                "profile_learning": False,
                "coalesce_seconds": 0.05,
                "echo_confirm_seconds": 0.0,
            }, handle)

        cls._old_env = {
            key: os.environ.get(key)
            for key in ("WXBOT_CONFIG", "WXBOT_STATE_DIR", "WXBOT_LOG", "WXBOT_PORT")
        }
        os.environ["WXBOT_CONFIG"] = cls.config_path
        os.environ["WXBOT_STATE_DIR"] = state
        os.environ["WXBOT_LOG"] = os.path.join(state, "bot.test.log")

        import bot as botmod

        cls.bot = botmod
        cls.prompts = []
        # llm/vision 是全局模块：不还原的话，后面跑的用例会拿到桩函数。
        cls._saved = (botmod.llm.complete, botmod.vision_mod.ocr_text)

        def fake_complete(*, cfg, messages, timeout=120):
            cls.prompts.append(messages)
            return "收到，图里是 ERROR 42"

        botmod.llm.complete = fake_complete
        # macOS 的 Vision OCR 会现编译 swift 小工具（最慢 180s），单测里直接跳过。
        # 图片文字改由桥的 `wcferry_ocr` 字段提供，正好验证 Windows 那条路。
        botmod.vision_mod.ocr_text = lambda path, min_confidence=0.3: ("", None)

        cls.bot_port = _free_port()
        cfg = botmod.CFG
        cfg["onebot"] = "http://127.0.0.1:%d" % _free_port()
        cfg["token"] = "E2EToken"
        cfg["event_token"] = "E2EToken"
        botmod.TRANSPORT.base_url = cfg["onebot"]
        botmod.TRANSPORT.token = "E2EToken"
        cfg["coalesce_seconds"] = 0.05
        cfg["web_search"] = False
        cfg["profile_learning"] = False

        cls.bot_server = ThreadingHTTPServer(("127.0.0.1", cls.bot_port), botmod.Handler)
        cls.bot_server.daemon_threads = True
        threading.Thread(target=cls.bot_server.serve_forever, daemon=True).start()

        cls.bridge = bridge_mod.WcfBridge(
            token="E2EToken",
            bot_url="http://127.0.0.1:%d" % cls.bot_port,
            state_dir=state,
            ocr=True,
        )
        cls.bridge.wcf = E2EWcf(cls.image_path)
        cls.bridge.online = True
        cls.bridge.self_wxid = "wxid_self"
        cls.bridge.media_wait = 5.0
        cls.bridge.start_receiving()

        cls.bridge_port = _free_port()
        handler = type("E2EHandler", (bridge_mod.Handler,), {"bridge": cls.bridge})
        cls.bridge_server = ThreadingHTTPServer(("127.0.0.1", cls.bridge_port), handler)
        cls.bridge_server.daemon_threads = True
        threading.Thread(target=cls.bridge_server.serve_forever, daemon=True).start()

        # bot 的发送目标要指向桥，而不是上面那个占位端口。
        cls.bridge_url = "http://127.0.0.1:%d" % cls.bridge_port
        botmod.CFG["onebot"] = cls.bridge_url
        botmod.TRANSPORT.base_url = cls.bridge_url

    @classmethod
    def tearDownClass(cls):
        try:
            cls.bridge_server.shutdown()
            cls.bot_server.shutdown()
        finally:
            cls.bridge.close()
            cls.bot.llm.complete, cls.bot.vision_mod.ocr_text = cls._saved
            cls.tmp.cleanup()
            for key, value in cls._old_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_image_then_text_reaches_model_and_reply_returns(self):
        bridge = self.bridge
        before_speech = self.bot.LAST_SPEECH_AT
        # 1) 先发图（extra 指向真图，模拟已落盘）
        bridge.handle(E2EMsg(kind=3, msg_id="101", extra=self.image_path))
        # 2) 紧跟一句文字：桥必须保持到达顺序
        bridge.handle(E2EMsg(kind=1, msg_id="102", content="wxid_a:\n这是什么"))

        deadline = time.time() + 15.0
        while time.time() < deadline and not self.prompts:
            time.sleep(0.05)

        self.assertTrue(self.prompts, "bot 没有调用模型，链路中断")
        self.assertTrue(bridge.wcf.ocr_calls, "OCR 应在下载前被调用")

        messages = self.prompts[-1]
        final = messages[-1]["content"]
        self.assertIsInstance(final, list, "带图的一轮必须是多模态数组")
        kinds = [part.get("type") for part in final if isinstance(part, dict)]
        self.assertIn("image_url", kinds, "图片没有被送进 prompt")
        text = " ".join(
            str(part.get("text") or "")
            for part in final
            if isinstance(part, dict) and part.get("type") == "text"
        )
        self.assertIn("ERROR 42", text, "桥的 OCR 文字没有注入 prompt")
        self.assertIn("这是什么", text, "文字消息没有和图片同一轮到达")

        deadline = time.time() + 10.0
        while time.time() < deadline and not bridge.wcf.sent:
            time.sleep(0.05)
        self.assertTrue(bridge.wcf.sent, "bot 的回复没有回到 wcferry")
        kind, body, receiver, _aters = bridge.wcf.sent[-1]
        self.assertEqual(kind, "text")
        self.assertEqual(receiver, "wxid_a")
        self.assertIn("收到", body)
        # 等发送线程跑完收尾（更新 LAST_SPEECH_AT），避免后一条用例刚清零就被覆盖
        settle = time.time() + 3.0
        while time.time() < settle and self.bot.LAST_SPEECH_AT <= before_speech:
            time.sleep(0.02)

    def test_unsigned_event_is_rejected(self):
        """桥的签名一旦算错，bot 必须 401，而不是静默收下。"""
        raw = json.dumps({"post_type": "message"}).encode("utf-8")
        request = urllib.request.Request(
            "http://127.0.0.1:%d/" % self.bot_port,
            raw,
            {"Content-Type": "application/json", "X-Signature": "sha1=deadbeef"},
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 401)

    def test_media_failure_still_text_reply(self):
        """媒体解析炸了，不能把整条回复带走。

        线上出现过 `'NoneType' object is not subscriptable`：图片解密路径抛异常，
        结果连一句纯文字的回复都没了。这里把 collect_images 换成必炸的桩，
        断言 bot 仍然调用模型并发出回复。

        限流是进程级全局状态：同一个类里前面的用例会消耗每分钟额度、
        留下冷却时间，跑全量时这里就会被 allow_speak 拦掉，看起来像
        「媒体失败后没回复」。所以先把限流状态清空，只验媒体降级这一条。
        """
        saved = self.bot.collect_images
        saved_cfg = {
            key: self.bot.CFG.get(key)
            for key in ("cooldown_seconds", "group_cooldown_seconds",
                        "max_replies_per_minute")
        }
        self.bot.collect_images = lambda messages: (_ for _ in ()).throw(
            TypeError("'NoneType' object is not subscriptable")
        )
        try:
            self.bot.LAST_REPLY.clear()
            self.bot.GLOBAL_SENDS.clear()
            self.bot.CFG["cooldown_seconds"] = 0
            self.bot.CFG["group_cooldown_seconds"] = 0
            self.bot.CFG["max_replies_per_minute"] = 0
            before = len(self.prompts)
            self.bridge.wcf.sent.clear()
            # 上一条用例刚发过言，全局「2 秒内不抢话」会把它压掉；
            # 这里验的是媒体失败，不是限流，所以把时间戳挪到很久以前。
            self.bot.LAST_SPEECH_AT = 0.0
            # 换个发送者：同一人会撞上私聊冷却（3s），那不是本用例要验的东西。
            self.bridge.handle(E2EMsg(
                kind=1, msg_id="301", content="wxid_mediafail:\n在吗",
                sender="wxid_mediafail",
            ))
            deadline = time.time() + 10.0
            while time.time() < deadline and len(self.prompts) <= before:
                time.sleep(0.05)
            self.assertGreater(len(self.prompts), before, "媒体失败后模型没被调用")
            while time.time() < deadline + 5 and not self.bridge.wcf.sent:
                time.sleep(0.05)
            self.assertTrue(self.bridge.wcf.sent, "媒体失败后回复没有发出去")
        finally:
            self.bot.collect_images = saved
            self.bot.CFG.update(saved_cfg)

    def test_recall_removes_pending_message(self):
        """Windows 的撤回是 type=10000 的 sysmsg，必须转成 raw_message 才能解析。"""
        bridge = self.bridge
        saved = self.bot.CFG["coalesce_seconds"]
        self.bot.CFG["coalesce_seconds"] = 1.5
        try:
            before = len(self.prompts)
            bridge.handle(E2EMsg(
                kind=1, msg_id="201", content="wxid_a:\n这句马上撤回", sender="wxid_a",
            ))
            deadline = time.time() + 5
            # RECENT 是模块级单例，上一条用例可能已经留下同会话的记录，
            # 所以等「这一条」出现，而不是等列表非空。
            while time.time() < deadline and not any(
                item.get("message_id") == "201"
                for item in self.bot.RECENT.for_chat("user:wxid_a")
            ):
                time.sleep(0.02)
            xml = (
                '<sysmsg type="revokemsg"><revokemsg>'
                "<session>wxid_a</session><newmsgid>201</newmsgid>"
                '<replacemsg><![CDATA["阿明" 撤回了一条消息]]></replacemsg>'
                "</revokemsg></sysmsg>"
            )
            bridge.handle(E2EMsg(kind=10000, msg_id="202", xml=xml, sender="wxid_a"))
            time.sleep(2.0)
            # 撤回之后不应再为这句话生成回复。
            self.assertEqual(len(self.prompts), before)
            self.assertGreaterEqual(self.bot.RECALL_STATS["seen"], 1)
            self.assertGreaterEqual(self.bot.RECALL_STATS["matched"], 1)
        finally:
            self.bot.CFG["coalesce_seconds"] = saved


if __name__ == "__main__":
    unittest.main()
