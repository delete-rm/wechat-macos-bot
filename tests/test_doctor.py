"""配置体检与备份回滚。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import backup, doctor


class DoctorTests(unittest.TestCase):
    def test_empty_wxid_is_error(self):
        result = doctor.check({"bot_wxid": "", "model": "m", "api_base": "http://x/v1"})
        keys = {item["key"] for item in result["items"] if item["level"] == "error"}
        self.assertIn("bot_wxid", keys)

    def test_bad_time_is_error(self):
        result = doctor.check({
            "bot_wxid": "wxid_a", "model": "m", "api_base": "http://x/v1",
            "morning_time": "25:00",
        })
        self.assertTrue(any(item["key"] == "morning_time" for item in result["items"]))

    def test_group_as_private_target_warns(self):
        result = doctor.check({
            "bot_wxid": "wxid_a", "model": "m", "api_base": "http://x/v1",
            "watch_target": "123@chatroom",
        })
        levels = {item["key"]: item["level"] for item in result["items"]}
        self.assertEqual(levels.get("watch_target"), "warn")

    def test_budget_without_price_is_error(self):
        result = doctor.check({
            "bot_wxid": "wxid_a", "model": "m", "api_base": "http://x/v1",
            "usage_daily_budget": 5,
        })
        keys = {(item["key"], item["level"]) for item in result["items"]}
        self.assertIn(("usage_input_price", "error"), keys)

    def test_price_without_budget_warns(self):
        result = doctor.check({
            "bot_wxid": "wxid_a", "model": "m", "api_base": "http://x/v1",
            "usage_input_price": 1, "usage_output_price": 2,
        })
        keys = {(item["key"], item["level"]) for item in result["items"]}
        self.assertIn(("usage_daily_budget", "warn"), keys)

    def test_morning_without_target_is_error(self):
        result = doctor.check({
            "bot_wxid": "wxid_a", "model": "m", "api_base": "http://x/v1",
            "morning_enabled": True, "morning_targets": "", "admin_target": "",
        })
        keys = {item["key"] for item in result["items"] if item["level"] == "error"}
        self.assertIn("morning_targets", keys)

    def test_healthy_config_scores_high(self):
        result = doctor.check({
            "bot_wxid": "wxid_a", "model": "m", "api_base": "http://x/v1",
            "admin_target": "wxid_me",
        })
        self.assertGreaterEqual(result["score"], 90)

    def test_inverted_morning_window_warns(self):
        result = doctor.check({
            "bot_wxid": "wxid_a", "model": "m", "api_base": "http://x/v1",
            "morning_enabled": True, "morning_start_hour": 7,
            "morning_time": "08:00", "morning_targets": "wxid_me",
        })
        keys = {item["key"] for item in result["items"]}
        self.assertIn("morning_start_hour", keys)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.config = os.path.join(self.root, "bot_config.json")
        self.state = os.path.join(self.root, "state")

    def write(self, data):
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def test_snapshot_keeps_old_content(self):
        self.write({"a": 1})
        path = backup.snapshot(self.config, self.state, reason="save")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"a": 1})

    def test_missing_config_is_noop(self):
        self.assertEqual(backup.snapshot(self.config, self.state), "")

    def test_list_and_restore(self):
        self.write({"a": 1})
        path = backup.snapshot(self.config, self.state, reason="save")
        name = os.path.basename(path)
        self.write({"a": 2})
        items = backup.list_backups(self.state)
        self.assertEqual(items[0]["name"], name)
        ok, _detail = backup.restore(self.config, self.state, name)
        self.assertTrue(ok)
        with open(self.config, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"a": 1})

    def test_restore_rejects_traversal(self):
        ok, _detail = backup.restore(self.config, self.state, "../x.json")
        self.assertFalse(ok)

    def test_restore_rejects_broken_json(self):
        directory = os.path.join(self.state, "backups")
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, "config-bad.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        ok, detail = backup.restore(self.config, self.state, "config-bad.json")
        self.assertFalse(ok)
        self.assertIn("损坏", detail)

    def test_restore_keeps_current_before_overwrite(self):
        self.write({"a": 1})
        path = backup.snapshot(self.config, self.state, reason="save")
        self.write({"a": 2})
        backup.restore(self.config, self.state, os.path.basename(path))
        names = [row["name"] for row in backup.list_backups(self.state)]
        self.assertTrue(any("before-restore" in name for name in names))


class StateDirTests(unittest.TestCase):
    def test_private_dir_is_clean(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            os.chmod(tmp.name, 0o700)
            self.assertEqual(doctor.check_state_dir(tmp.name), [])
        finally:
            tmp.cleanup()

    def test_group_readable_dir_warns(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            os.chmod(tmp.name, 0o755)
            issues = doctor.check_state_dir(tmp.name)
            self.assertEqual(len(issues), 1)
            self.assertIn("chmod 700", issues[0]["fix"])
        finally:
            tmp.cleanup()

    def test_missing_dir_is_ignored(self):
        self.assertEqual(doctor.check_state_dir("/nonexistent/wxbot"), [])


if __name__ == "__main__":
    unittest.main()

