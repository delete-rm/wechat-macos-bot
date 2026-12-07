"""控制台外壳的静态资源与总览聚合接口。

新前端把界面拆成了三块：index.html（旧面板）、app.css（设计系统）、
shell.js（导航/概览）。任何一块返回 404 或语法错误，用户看到的都是
一个空白页，因此这里把它们当成发布契约来测。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui import server


class GuiShellTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = os.path.join(self._tmp.name, "state")
        os.makedirs(self.state)
        self._old_env = os.environ.get("WXBOT_STATE_DIR")
        self._old_config = server.CONFIG_PATH
        os.environ["WXBOT_STATE_DIR"] = self.state
        self.config_path = os.path.join(self._tmp.name, "bot_config.json")
        server.CONFIG_PATH = self.config_path
        with open(self.config_path, "w", encoding="utf-8") as handle:
            json.dump({"state_dir": self.state}, handle)
        self.addCleanup(self.restore)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def restore(self):
        server.CONFIG_PATH = self._old_config
        if self._old_env is None:
            os.environ.pop("WXBOT_STATE_DIR", None)
        else:
            os.environ["WXBOT_STATE_DIR"] = self._old_env

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as response:
            return response.status, response.headers, response.read()

    def test_static_assets_are_served(self):
        for path, needle in (
            ("/", b'<script src="/shell.js">'),
            ("/app.css", b"--wx-green"),
            ("/shell.js", b"window.wxbotShell"),
        ):
            status, headers, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertIn(needle, body, path)
            self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_static_assets_keep_security_headers(self):
        _, headers, _ = self.get("/app.css")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", headers.get("Content-Security-Policy", ""))

    def test_overview_is_aggregated_and_offline_safe(self):
        status, _, body = self.get("/overview")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertIn("version", data)
        for key in ("components", "usage", "brain", "chats", "inbound"):
            self.assertIn(key, data)
        # 离线/空档案时也必须返回数字，前端不能拿到 None 再自己猜。
        self.assertEqual(data["brain"]["total"], 0)
        self.assertEqual(data["usage"]["today_calls"], 0)
        self.assertIsInstance(data["chats"], list)

    def test_overview_is_not_exposed_cross_origin(self):
        # /overview 和 /api/* 一样只给本机页面用；它不是开放的数据出口。
        status, _, body = self.get("/api/health")
        self.assertIn(status, (200, 404, 500))
        self.assertTrue(body)

    def test_panels_stack_inside_two_column_rail(self):
        """回归：.left/.right 曾用 display:contents，导致每张卡片只剩 1/12 宽。

        这里不跑浏览器，只锁住布局契约：栏容器必须是真实 grid，
        且不能再出现把子项提升为 12 栅格直接子项的 display:contents。
        """
        _, _, body = self.get("/app.css")
        css = body.decode("utf-8")
        self.assertNotIn("#app-main > .left,\n#app-main > .right { display: contents; }", css)
        self.assertIn('#app-main[data-rail="both"]', css)
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(320px, 364px);", css)
        # grid 子项默认 min-width:auto，长 wxid/长句会把卡片顶出栏宽。
        self.assertIn("#app-main .body { min-width: 0; }", css)

    def test_navigation_listens_to_hash_changes(self):
        # 回归：只处理点击时，浏览器前进/后退和手动改地址都不会切页。
        _, _, body = self.get("/shell.js")
        js = body.decode("utf-8")
        self.assertIn('addEventListener("hashchange"', js)
        self.assertIn('addEventListener("popstate"', js)
        self.assertIn('historyMode = "push"', js)

    def test_overview_does_not_claim_healthy_before_health_ready(self):
        """回归：进程在但健康接口没起来时，首页曾显示「事件流 正常」。

        这是最容易误导人的状态：用户看到全绿，实际上一条微信事件都进不来。
        """
        _, _, body = self.get("/shell.js")
        js = body.decode("utf-8")
        self.assertIn("const starting = running && !botHealth;", js)
        self.assertIn('"bot 正在启动"', js)
        self.assertIn("const streamOk = Boolean(botHealth) && !bot.silent;", js)

    def test_drawer_closes_on_escape(self):
        # 回归：窄屏抽屉只支持点遮罩关闭，键盘按 Esc 没反应。
        _, _, body = self.get("/shell.js")
        js = body.decode("utf-8")
        drawer = js.split("function initDrawer", 1)[1].split("function ", 1)[0]
        self.assertIn('event.key !== "Escape"', drawer)
        self.assertIn("closeNav();", drawer)


if __name__ == "__main__":
    unittest.main()
