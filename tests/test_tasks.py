"""Shared DSH task queue tests.

The GUI only writes ``queued`` rows. These tests verify the cross-process JSON
format, artifact limits and the HTTP routes without starting DSH or WeChat.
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

from botlib import tasks
from gui import server


class TaskBookTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = os.path.join(self._tmp.name, "state")
        os.makedirs(self.state)

    def test_dispatch_writes_queued_row_for_gui(self):
        row = tasks.dispatch(self.state, "整理周报", "把本周提交整理成摘要")
        self.assertEqual(len(row["id"]), 8)
        self.assertEqual(row["state"], "queued")
        self.assertEqual(row["ownerKind"], "gui")
        stored = tasks.list_tasks(self.state, include_all=True)
        self.assertEqual(stored[0]["id"], row["id"])
        with open(os.path.join(tasks.task_root(self.state), "tasks.json"), encoding="utf-8") as handle:
            raw = json.load(handle)
        self.assertEqual(raw["version"], 1)
        self.assertEqual(raw["items"][0]["owner"], {"kind": "gui", "sessionId": "gui"})

    @unittest.skipIf(os.name == "nt", "POSIX mode bits are not enforced on Windows")
    def test_queue_file_is_private(self):
        tasks.dispatch(self.state, "私密任务", "只在本机保存")
        root = tasks.task_root(self.state)
        self.assertEqual(os.stat(os.path.join(root, "tasks.json")).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(root).st_mode & 0o777, 0o700)

    def test_dispatch_rejects_other_owner_and_invalid_fields(self):
        with self.assertRaises(tasks.TaskError):
            tasks.dispatch(self.state, "x", "y", owner_kind="dsh", owner_session="s")
        for title, body in (("", "x"), ("x" * 81, "x"), ("x", "y" * 24001)):
            with self.assertRaises(tasks.TaskError):
                tasks.dispatch(self.state, title, body)
        with self.assertRaises(tasks.TaskError):
            tasks.dispatch(self.state, "bad\nline", "body")

    def test_detail_and_cancel(self):
        row = tasks.dispatch(self.state, "取消我", "body")
        detail = tasks.detail(self.state, row["id"])
        self.assertEqual(detail["instructions"], "body")
        cancelled = tasks.cancel(self.state, row["id"])
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertTrue(cancelled["cancelRequested"])
        with self.assertRaises(tasks.TaskError):
            tasks.cancel(self.state, row["id"])

    def test_summary_counts_beyond_list_limit(self):
        root = tasks.task_root(self.state)
        os.makedirs(root)
        rows = []
        for index in range(tasks.MAX_LIST + 5):
            rows.append({
                "id": f"{index:08x}",
                "title": f"task {index}",
                "state": "queued",
                "owner": {"kind": "gui", "sessionId": "gui"},
                "createdAt": index,
            })
        with open(os.path.join(root, "tasks.json"), "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "items": rows}, handle)
        summary = tasks.summary(self.state)
        self.assertEqual(summary["total"], tasks.MAX_LIST + 5)
        self.assertEqual(summary["active"], tasks.MAX_LIST + 5)
        self.assertEqual(len(summary["items"]), tasks.MAX_LIST)

    def test_artifacts_are_plain_files_only(self):
        row = tasks.dispatch(self.state, "产物", "body")
        root = tasks.task_root(self.state)
        folder = os.path.join(root, "artifacts", row["id"])
        os.makedirs(folder)
        with open(os.path.join(folder, "note.txt"), "w", encoding="utf-8") as handle:
            handle.write("hello")
        outside = os.path.join(self._tmp.name, "outside.txt")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("secret")
        os.symlink(outside, os.path.join(folder, "escape.txt"))
        os.symlink(self._tmp.name, os.path.join(folder, "escape-dir"))
        os.makedirs(os.path.join(folder, "nested"))
        with open(os.path.join(folder, "nested", "inside.md"), "w", encoding="utf-8") as handle:
            handle.write("inside")
        detail = tasks.detail(self.state, row["id"])
        self.assertEqual(
            sorted(item["name"] for item in detail["artifacts"]),
            ["nested/inside.md", "note.txt"],
        )

    def test_detail_does_not_write_artifacts_back(self):
        row = tasks.dispatch(self.state, "只读详情", "body")
        root = tasks.task_root(self.state)
        folder = os.path.join(root, "artifacts", row["id"])
        os.makedirs(folder)
        with open(os.path.join(folder, "new.txt"), "w", encoding="utf-8") as handle:
            handle.write("new")
        queue_path = os.path.join(root, "tasks.json")
        before = os.stat(queue_path)
        with open(queue_path, encoding="utf-8") as handle:
            before_body = json.load(handle)
        detail = tasks.detail(self.state, row["id"])
        after = os.stat(queue_path)
        with open(queue_path, encoding="utf-8") as handle:
            after_body = json.load(handle)
        self.assertEqual([item["name"] for item in detail["artifacts"]], ["new.txt"])
        self.assertEqual(before.st_mtime_ns, after.st_mtime_ns)
        self.assertEqual(before_body, after_body)

    def test_corrupt_queue_reports_error(self):
        root = tasks.task_root(self.state)
        os.makedirs(root)
        with open(os.path.join(root, "tasks.json"), "w", encoding="utf-8") as handle:
            handle.write("{broken")
        with self.assertRaises(tasks.TaskError):
            tasks.list_tasks(self.state)


class TaskApiTests(unittest.TestCase):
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

    def request(self, path, payload=None, *, origin=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if origin is not None:
            headers["Origin"] = origin
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_dispatch_list_detail_cancel(self):
        status, data = self.request(
            "/api/tasks",
            {"action": "dispatch", "title": "界面任务", "instructions": "生成摘要"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        task = data["task"]
        self.assertEqual(task["state"], "queued")

        status, data = self.request("/api/tasks")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["id"], task["id"])

        status, data = self.request(f"/api/tasks?id={task['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(data["task"]["instructions"], "生成摘要")

        status, data = self.request("/api/tasks", {"action": "cancel", "id": task["id"]})
        self.assertEqual(status, 200)
        self.assertEqual(data["task"]["state"], "cancelled")

    def test_rejects_bad_payload_and_cross_origin(self):
        status, data = self.request(
            "/api/tasks",
            {"action": "dispatch", "title": "", "instructions": "x"},
        )
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        status, _ = self.request(
            "/api/tasks",
            {"action": "dispatch", "title": "x", "instructions": "y"},
            origin="http://evil.example",
        )
        self.assertEqual(status, 403)

    def test_missing_task_is_404(self):
        status, data = self.request("/api/tasks?id=ffffffff")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        status, data = self.request("/api/tasks?id=not-an-id")
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])


if __name__ == "__main__":
    unittest.main()
