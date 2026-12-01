"""wcferry 桥的调度逻辑单测：用假的 Wcf，不连微信、不联网。

覆盖三件在 Windows 上真出过事故的事：

  1. 先发图后发文字时，bot 收到的是「字在前、图在后」——顺序必须按到达排。
  2. 图片下载慢（没缓存要轮询 20s+）时，后面的文字不能跟着等。
  3. 自己发的文本要有一条回声，bot 才能确认「确实发出去了」。
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wcferry_bridge as bridge_mod

# 1x1 透明 PNG：只要文件头能被 `_is_image_file` 认出来就够。
PNG_1PX = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00"
    b"\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeMsg:
    def __init__(self, kind=1, msg_id="1", content="hi", extra="", is_self=0,
                 roomid=""):
        self.type = kind
        self.id = msg_id
        self.ts = 1700000000
        self.xml = ""
        self.sender = "wxid_a"
        self.roomid = roomid
        self.content = content
        self.thumb = ""
        self.extra = extra
        self._is_self = is_self

    def from_self(self):
        return self._is_self == 1

    def from_group(self):
        return bool(self.roomid)


class FakeWcf:
    def __init__(self, delays=None):
        self.delays = delays or {}

    def download_image(self, msg_id, extra, directory, timeout=20):
        time.sleep(float(self.delays.get(str(msg_id), 0)))
        # 必须真的落一张图：桥现在按文件头校验，返回不存在的路径会被当成
        # 下载失败（真实 wcferry 里这也是"下载失败"的信号）。
        path = os.path.join(directory, "img-%s.jpg" % msg_id)
        try:
            os.makedirs(directory, exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(PNG_1PX)
        except OSError:
            return ""
        return path

    def get_audio_msg(self, msg_id, directory, timeout=10):
        return ""

    def download_video(self, msg_id, thumb, directory, timeout=30):
        return ""

    def is_login(self):
        return True

    def get_self_wxid(self):
        return "wxid_self"


def make_bridge(delays=None, media_wait=20.0):
    bridge = bridge_mod.WcfBridge(
        token="",
        bot_url="http://127.0.0.1:1",
        state_dir=tempfile.mkdtemp(prefix="wcferry-test-"),
    )
    bridge.wcf = FakeWcf(delays)
    bridge.self_wxid = "wxid_self"
    bridge.online = True
    bridge.media_wait = media_wait
    posts = []
    bridge._post_event = lambda event: posts.append(event) or True
    return bridge, posts


def start_workers(bridge):
    from concurrent.futures import ThreadPoolExecutor

    bridge._deliver_worker = threading.Thread(
        target=bridge._deliver_loop, daemon=True
    )
    bridge._deliver_worker.start()
    bridge._media_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="t")
    return bridge._media_pool


class OrderingTests(unittest.TestCase):
    def test_image_then_text_keeps_arrival_order(self):
        """先图后字：即使图下载要 0.3s，文字也不能抢到前面。"""
        bridge, posts = make_bridge(delays={"1": 0.3})
        start_workers(bridge)
        bridge.handle(FakeMsg(kind=3, msg_id="1", content="", extra="C:/tmp/a.dat"))
        bridge.handle(FakeMsg(kind=1, msg_id="2", content="看这个"))
        deadline = time.time() + 5
        while len(posts) < 2 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0]["message_id"], "1")
        self.assertEqual(posts[1]["message_id"], "2")
        self.assertEqual(posts[0]["message"][0]["type"], "image")
        self.assertEqual(posts[1]["message"][0]["data"]["text"], "看这个")

    def test_text_does_not_jump_before_slow_image(self):
        """图片卡 5 秒：后面的文字不能插队（插队会让模型读反语境）。"""
        bridge, posts = make_bridge(delays={"1": 5.0}, media_wait=10.0)
        pool = start_workers(bridge)
        bridge.handle(FakeMsg(kind=3, msg_id="1", content="", extra="C:/tmp/a.dat"))
        bridge.handle(FakeMsg(kind=1, msg_id="2", content="先说一句"))
        time.sleep(1.0)
        self.assertEqual(len(posts), 0)
        self.assertEqual(bridge._deliver.qsize(), 1)
        pool.shutdown(wait=False)

    def test_self_text_gets_echo_event(self):
        bridge, posts = make_bridge()
        start_workers(bridge)
        bridge.handle(FakeMsg(kind=1, msg_id="7", content="我发的", is_self=1))
        deadline = time.time() + 3
        while len(posts) < 2 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0]["user_id"], "wxid_a")
        self.assertEqual(posts[1]["user_id"], "wxid_self")
        self.assertTrue(posts[1]["message_id"].endswith("-echo"))


class MediaFailureTests(unittest.TestCase):
    def test_image_without_extra_still_reports_placeholder(self):
        bridge, posts = make_bridge()
        start_workers(bridge)
        bridge.handle(FakeMsg(kind=3, msg_id="9", content="", extra=""))
        deadline = time.time() + 3
        while not posts and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(posts[0]["message"][0]["data"]["text"], "[图片]")

    def test_download_timeout_falls_back_to_placeholder(self):
        """下载超时不能一直挂着：占位符先发，图片到了也不重发。"""
        bridge, posts = make_bridge(delays={"1": 3.0}, media_wait=0.3)
        start_workers(bridge)
        bridge.handle(FakeMsg(kind=3, msg_id="1", content="", extra="C:/tmp/a.dat"))
        deadline = time.time() + 5
        while not posts and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["message"][0]["data"]["text"], "[图片]")
        time.sleep(3.2)
        self.assertEqual(len(posts), 1)


class GracefulStopTests(unittest.TestCase):
    """GUI 停止时桥要能自己摘掉注入，而不是被 taskkill 打断。"""

    def test_close_detaches_wcf(self):
        bridge, _posts = make_bridge()
        calls = []

        class FakeCleanup(FakeWcf):
            def disable_recv_msg(self):
                calls.append("disable")

            def cleanup(self):
                calls.append("cleanup")

        bridge.wcf = FakeCleanup()
        bridge.online = True
        bridge.close()
        self.assertEqual(calls, ["disable", "cleanup"])
        self.assertIsNone(bridge.wcf)
        self.assertFalse(bridge.online)

    def test_close_survives_failing_cleanup(self):
        """cleanup 抛异常也要把状态置干净，否则界面一直显示「在线」。"""
        bridge, _posts = make_bridge()

        class BrokenCleanup(FakeWcf):
            def disable_recv_msg(self):
                raise RuntimeError("socket closed")

            def cleanup(self):
                raise RuntimeError("already gone")

        bridge.wcf = BrokenCleanup()
        bridge.online = True
        bridge.close()
        self.assertIsNone(bridge.wcf)
        self.assertFalse(bridge.online)

    def test_request_stop_releases_main_loop(self):
        """main 的等待循环用 _stop.wait()，request_stop 必须能唤醒它。"""
        bridge, _posts = make_bridge()
        bridge.request_stop()
        self.assertTrue(bridge._stop.wait(0.5))


class HandlerShutdownTests(unittest.TestCase):
    """`/shutdown` 要有鉴权，且未授权时不能停桥。"""

    def test_shutdown_requires_token(self):
        bridge, _posts = make_bridge()
        bridge.token = "secret"
        handler = object.__new__(bridge_mod.Handler)
        handler.bridge = bridge
        handler.headers = {}
        self.assertFalse(handler._authorized())
        handler.headers = {"Authorization": "Bearer secret"}
        self.assertTrue(handler._authorized())


if __name__ == "__main__":
    unittest.main()
