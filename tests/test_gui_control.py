"""GUI 控制端接口测试：提醒、媒体目录、写保护与令牌掩码。

只使用临时目录和进程内 HTTP 服务，不启动微信、不写正式 state_dir。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui import deploy, schema, server


class GuiControlTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = os.path.join(self._tmp.name, "state")
        self.media = os.path.join(self._tmp.name, "media")
        os.makedirs(self.state)
        os.makedirs(self.media)
        self._old_env = os.environ.get("WXBOT_STATE_DIR")
        self._old_config = server.CONFIG_PATH
        os.environ["WXBOT_STATE_DIR"] = self.state
        self.config_path = os.path.join(self._tmp.name, "bot_config.json")
        server.CONFIG_PATH = self.config_path
        token = "c" * 24
        with open(self.config_path, "w", encoding="utf-8") as handle:
            json.dump({
                "control_token": token,
                "control_media_dir": self.media,
                "state_dir": self.state,
            }, handle)
        self.addCleanup(self.restore)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def restore(self):
        server.CONFIG_PATH = self._old_config
        if self._old_env is None:
            os.environ.pop("WXBOT_STATE_DIR", None)
        else:
            os.environ["WXBOT_STATE_DIR"] = self._old_env

    def stop_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def request(self, path, payload=None, *, origin=None, host=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if origin is not None:
            headers["Origin"] = origin
        if host is not None:
            headers["Host"] = host
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def future(self):
        import time
        return time.strftime(
            "%Y-%m-%d %H:%M", time.localtime(time.time() + 3600)
        )

    def test_schema_has_control_fields_and_token_is_secret(self):
        keys = schema.keys()
        for key in (
            "control_token", "control_media_dir", "control_max_image_mb",
            "control_max_file_mb", "control_max_bubbles", "admin_target",
            "schedule_poll_seconds",
        ):
            self.assertIn(key, keys)
        self.assertIn("control_token", schema.SECRET_KEYS)
        fields = {field["key"]: field for field in schema.all_fields()}
        self.assertEqual(fields["control_token"]["type"], "password")
        self.assertIn("24", fields["control_token"]["help"])

    def test_state_masks_control_token(self):
        status, data = self.request("/api/state")
        self.assertEqual(status, 200)
        view = data["config"]["values"]
        self.assertNotIn("c" * 24, json.dumps(data, ensure_ascii=False))
        self.assertTrue(view["control_token__set"])
        self.assertIn("\u2026", view["control_token"])
        self.assertEqual(data["schedule"]["pending"], 0)
        # 更新检查必须只是「附带信息」：第一次读状态不能等网络，
        # 也不允许把检查结果写进任何状态文件。
        self.assertIn("updates", data)
        self.assertIn("update_available", data["updates"])
        self.assertEqual(os.path.realpath(data["media"]["dir"]), os.path.realpath(self.media))

    def test_masked_secret_is_not_written_back(self):
        status, data = self.request("/api/state")
        self.assertEqual(status, 200)
        masked = data["config"]["values"]["control_token"]
        self.assertEqual(masked, "cccc\u2026cccc")
        status, result = self.request(
            "/api/config", {"control_token": masked, "bot_name": "改名测试"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        with open(self.config_path, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["control_token"], "c" * 24)
        self.assertEqual(saved["bot_name"], "改名测试")

    def test_isolated_state_applies_to_every_runtime_file(self):
        """WXBOT_STATE_DIR 必须隔离记忆、表情、日志和启动输出。"""
        self.assertEqual(server.memory_path(), os.path.join(self.state, "MEMORY.md"))
        self.assertEqual(
            server.sticker_book_path(), os.path.join(self.state, "sticker_book.json")
        )
        log = server.read_log()
        self.assertEqual(log["path"], os.path.join(self.state, "bot.test.log"))
        self.assertEqual(
            server.stdout_path(), os.path.join(self.state, "bot.out")
        )

    def test_share_bundle_excludes_runtime_state_and_secrets(self):
        """分享包绝不能带上提醒、控制收件箱、环境变量或任务队列。"""
        for name in (
            "schedules.json", "control_inbox", "state", ".wechatbot-tasks",
            ".env", "codex-sessions",
        ):
            self.assertTrue(
                name in deploy.EXCLUDE_DIRS or name in deploy.EXCLUDE_FILES,
                name,
            )

    def test_gitignore_covers_generated_private_files(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, ".gitignore"), encoding="utf-8") as handle:
            text = handle.read().splitlines()
        for line in (
            "schedules.json", "control_inbox/", ".env", "state/",
            ".wechatbot-tasks/",
        ):
            self.assertIn(line, text)

    def test_schedule_add_list_and_cancel(self):
        payload = {
            "action": "add",
            "targets": ["wxid_alice"],
            "text": "喝水",
            "when": self.future(),
        }
        status, data = self.request("/api/schedule", payload)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        item = data["item"]
        self.assertEqual(item["targets"], ["wxid_alice"])
        self.assertEqual(item["source"], "gui")

        status, listed = self.request("/api/schedule")
        self.assertEqual(status, 200)
        self.assertEqual(listed["pending"], 1)
        self.assertEqual(listed["items"][0]["id"], item["id"])

        status, cancelled = self.request(
            "/api/schedule", {"action": "cancel", "id": item["id"]}
        )
        self.assertEqual(status, 200)
        self.assertTrue(cancelled["ok"])
        self.assertEqual(cancelled["pending"], 0)
        status, listed = self.request("/api/schedule")
        self.assertEqual(listed["items"][0]["status"], "cancelled")

    def test_schedule_rejects_bad_target_and_bad_time(self):
        for payload in (
            {"action": "add", "targets": ["alice"], "text": "x", "when": self.future()},
            {"action": "add", "targets": ["wxid_a"], "text": "x", "when": "tomorrow"},
        ):
            status, data = self.request("/api/schedule", payload)
            self.assertEqual(status, 400)
            self.assertFalse(data["ok"])

    def test_schedule_post_checks_host_and_origin(self):
        payload = {"action": "list"}
        status, _ = self.request("/api/schedule", payload, origin="http://evil.example")
        self.assertEqual(status, 403)
        status, _ = self.request(
            "/api/schedule", payload, host=f"evil.example:{self.port}"
        )
        self.assertEqual(status, 403)

    def test_all_get_apis_check_host_and_origin(self):
        for path in (
            "/api/state", "/api/chats", "/api/schedule", "/api/media",
            "/api/tasks", "/api/log", "/api/deploy",
        ):
            status, data = self.request(path, host=f"evil.example:{self.port}")
            self.assertEqual(status, 403, path)
            self.assertFalse(data["ok"], path)
        status, _ = self.request("/api/state", origin="http://evil.example")
        self.assertEqual(status, 403)

    def test_get_rejects_cross_site_fetch_metadata(self):
        url = f"http://127.0.0.1:{self.port}/api/state"
        request = urllib.request.Request(url, headers={"Sec-Fetch-Site": "cross-site"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 403)

    @unittest.skipIf(os.name == "nt", "POSIX mode bits are not enforced on Windows")
    def test_write_config_is_private_and_atomic(self):
        server.write_config({"state_dir": self.state, "bot_name": "安全测试"})
        self.assertEqual(os.stat(self.config_path).st_mode & 0o777, 0o600)
        leftovers = [
            name for name in os.listdir(os.path.dirname(self.config_path))
            if name.startswith(".bot_config.json.") and name.endswith(".tmp")
        ]
        self.assertEqual(leftovers, [])
        with open(self.config_path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["bot_name"], "安全测试")

    def test_schedule_get_is_limited(self):
        from botlib.schedule import ScheduleBook

        book = ScheduleBook(os.path.join(self.state, "schedules.json"))
        for index in range(server.MAX_SCHEDULE_ITEMS + 2):
            book.add(["wxid_a"], "提醒 %d" % index, self.future())
        data = server.read_schedule()
        self.assertEqual(len(data["items"]), server.MAX_SCHEDULE_ITEMS)
        self.assertTrue(data["limited"])
        self.assertEqual(data["total"], server.MAX_SCHEDULE_ITEMS + 2)
        self.assertLessEqual(data["pending"], server.MAX_SCHEDULE_ITEMS + 2)

    def test_notify_requires_admin_target(self):
        status, data = self.request(
            "/api/notify", {"text": "微信机器人管理员通知连通测试"}
        )
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        self.assertIn("admin_target", data["error"])

    def test_notify_rejects_multiline_and_oversized_text(self):
        with open(self.config_path, encoding="utf-8") as handle:
            raw = json.load(handle)
        raw["admin_target"] = "wxid_admin"
        with open(self.config_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        for text in ("第一行\n第二行", "x" * 501):
            status, data = self.request("/api/notify", {"text": text})
            self.assertEqual(status, 400)
            self.assertFalse(data["ok"])

    def test_notify_uses_configured_target_once(self):
        with open(self.config_path, encoding="utf-8") as handle:
            raw = json.load(handle)
        raw["admin_target"] = "user:wxid_admin"
        with open(self.config_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)

        calls = []

        class FakeOutcome:
            ok = True
            assumed = False

            @staticmethod
            def as_dict():
                return {"ok": True, "state": "ok", "detail": "", "assumed": False}

        class FakeTransport:
            def send(self, target, text, at_wxid="", at_list=None, confirm_seconds=0.0):
                calls.append((target, text, at_list or [], confirm_seconds))
                return FakeOutcome()

        original = server._admin_transport
        server._admin_transport = lambda: FakeTransport()
        try:
            status, data = self.request(
                "/api/notify", {"text": "微信机器人管理员通知连通测试"}
            )
        finally:
            server._admin_transport = original
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(calls[0][0], "wxid_admin")
        self.assertEqual(calls[0][1], "微信机器人管理员通知连通测试")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("control_token", json.dumps(data, ensure_ascii=False))

    def test_media_lists_only_direct_files_inside_root(self):
        with open(os.path.join(self.media, "photo.png"), "wb") as handle:
            handle.write(b"abc")
        nested = os.path.join(self.media, "nested")
        os.makedirs(nested)
        with open(os.path.join(nested, "secret.txt"), "w", encoding="utf-8") as handle:
            handle.write("secret")
        outside = os.path.join(self._tmp.name, "outside.txt")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("outside")
        os.symlink(outside, os.path.join(self.media, "escape.txt"))
        os.symlink(nested, os.path.join(self.media, "nested-link"))

        status, data = self.request("/api/media")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        names = [item["name"] for item in data["files"]]
        self.assertEqual(names, ["photo.png"])
        self.assertEqual(data["files"][0]["bytes"], 3)
        self.assertEqual(data["files"][0]["ext"], ".png")
        self.assertNotIn("secret.txt", names)
        self.assertNotIn("escape.txt", names)
        self.assertEqual(os.path.realpath(data["dir"]), os.path.realpath(self.media))

    def test_media_uses_state_dir_override_for_default_root(self):
        with open(self.config_path, encoding="utf-8") as handle:
            raw = json.load(handle)
        raw.pop("control_media_dir")
        with open(self.config_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        inbox = os.path.join(self.state, "control_inbox")
        os.makedirs(inbox)
        with open(os.path.join(inbox, "note.txt"), "w", encoding="utf-8") as handle:
            handle.write("hi")
        status, data = self.request("/api/media")
        self.assertEqual(status, 200)
        self.assertEqual(os.path.realpath(data["dir"]), os.path.realpath(inbox))
        self.assertEqual([item["name"] for item in data["files"]], ["note.txt"])

    def test_media_get_is_read_only_and_unknown_post_rejected(self):
        status, data = self.request("/api/media", {})
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])

    def test_index_contains_schedule_and_media_cards_with_draft_preservation(self):
        index = server.INDEX_PATH
        with open(index, encoding="utf-8") as handle:
            html = handle.read()
        for text in (
            'id="schedule"', 'id="media"', 'schedule-when', 'schedule-targets',
            'schedule-text', 'scheduleBuilt', '控制媒体',
            # 组合发送已经实现，文案改成"按两条气泡依次发出"。
            "按两条气泡依次发出",
            'key === "control_token"',
            'id="tasks"', "renderTaskRows", "syncTaskDraft", "loadTasks()",
            'id="test-kind"', 'id="voiceprints"', 'id="weekly"',
        ):
            self.assertIn(text, html)
        self.assertNotIn('type="file"', html)
        # 唯一允许的文件选择是音色克隆（本地处理，不经远端服务）。
        # 它在 JS 里用 el("input", { type: "file" }) 创建，所以这里检查这种写法。
        self.assertEqual(html.count('type: "file"'), 1)

    def test_tasks_get_has_ok_contract_for_frontend(self):
        status, data = self.request("/api/tasks")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["items"], [])
        self.assertEqual(data["active"], 0)
        self.assertEqual(data["total"], 0)


if __name__ == "__main__":
    unittest.main()


class LivePollRosterApiTests(unittest.TestCase):
    """投票/接龙的只读接口：没有数据时也要返回 ok，不能 500。"""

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
            json.dump({"control_token": "c" * 24, "state_dir": self.state}, handle)
        self.addCleanup(self._restore)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)

    def _restore(self):
        server.CONFIG_PATH = self._old_config
        if self._old_env is None:
            os.environ.pop("WXBOT_STATE_DIR", None)
        else:
            os.environ["WXBOT_STATE_DIR"] = self._old_env

    def _stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def get(self, path):
        url = f"http://127.0.0.1:{self.port}{path}"
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_live_poll_empty(self):
        status, data = self.get("/api/live-poll?key=group:none@chatroom")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIsNone(data["poll"])

    def test_usage_empty(self):
        status, data = self.get("/api/usage?days=14")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["today"]["calls"], 0)
        self.assertEqual(data["daily"], [])
        self.assertIsNone(data["remaining"])

    def test_live_roster_empty(self):
        status, data = self.get("/api/live-roster?key=group:none@chatroom")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIsNone(data["roster"])

    def test_live_poll_reads_state_dir(self):
        from botlib import pollbook

        book = pollbook.PollBook(os.path.join(self.state, "pollbook.json"))
        book.start("group:g@chatroom", "去哪", [
            {"label": "1", "text": "爬山"}, {"label": "2", "text": "唱歌"},
        ])
        status, data = self.get("/api/live-poll?key=group:g@chatroom")
        self.assertEqual(status, 200)
        self.assertEqual(data["poll"]["options"][1]["text"], "唱歌")

    def test_live_roster_reads_state_dir(self):
        from botlib import roster

        book = roster.RosterBook(os.path.join(self.state, "roster.json"))
        book.start("group:g@chatroom", "爬山")
        book.join("group:g@chatroom", "wxid_a", "小明 +1")
        status, data = self.get("/api/live-roster?key=group:g@chatroom")
        self.assertEqual(status, 200)
        self.assertEqual(data["roster"]["people"][0]["name"], "小明")

    def test_runtime_reports_build_identity(self):
        """桌面 App 靠这三项判断一个控制台进程是不是当前代码。

        少了 build 或 started_at，App 只能靠端口猜，就会连到改代码之前
        起的旧进程，界面表现成「版本 v—、页面像坏了一样」。
        """
        status, data = self.get("/api/state")
        self.assertEqual(status, 200)
        runtime = data["runtime"]
        self.assertEqual(runtime["root"], server.ROOT)
        self.assertEqual(runtime["build"], server.BUILD_FINGERPRINT)
        self.assertEqual(len(server.BUILD_FINGERPRINT), 16)
        int(server.BUILD_FINGERPRINT, 16)
        self.assertGreater(runtime["started_at"], 0)
        self.assertGreater(runtime["pid"], 0)

    def test_build_fingerprint_tracks_code_changes(self):
        """指纹必须跟着代码内容变；只改一个字节也要变。"""
        expected = server.build_fingerprint()
        self.assertEqual(expected, server.BUILD_FINGERPRINT)
        original = server.ROOT
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.makedirs(os.path.join(tmp, "gui"))
                for relative in ("gui/server.py", "gui/app.css", "gui/shell.js", "gui/index.html"):
                    with open(os.path.join(tmp, relative), "w", encoding="utf-8") as handle:
                        handle.write("x")
                server.ROOT = tmp
                baseline = server.build_fingerprint()
                self.assertEqual(len(baseline), 16)
                with open(os.path.join(tmp, "gui/app.css"), "a", encoding="utf-8") as handle:
                    handle.write("y")
                self.assertNotEqual(server.build_fingerprint(), baseline)
        finally:
            server.ROOT = original


if __name__ == "__main__":
    unittest.main()


class BulletinApiTests(unittest.TestCase):
    def test_bulletin_requires_chat(self):
        data = server.read_bulletin("")
        self.assertFalse(data["ok"])
