"""botctl 的命令面：每条子命令都必须能解析并跑起来。

参数遗漏曾导致 `restart` 直接 AttributeError —— 这类错单测最容易抓。
这里直接用 `botctl.build_parser()`，不再在测试里复刻一份命令表。
"""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import botctl


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = botctl.build_parser()

    def test_every_command_parses(self):
        for argv in (
            ["doctor"], ["start"], ["stop"], ["restart"], ["status"],
            ["logs"], ["gui"], ["version"], ["version", "--json"],
            ["install"], ["autostart"], ["autostart", "on"],
        ):
            with self.subTest(argv=argv):
                args = self.parser.parse_args(argv)
                self.assertTrue(callable(args.func), argv)

    def test_stop_namespace_lacks_start_flags(self):
        """stop 不该有 start 的开关——调用方必须用 getattr 兜底。"""
        args = self.parser.parse_args(["stop"])
        self.assertFalse(hasattr(args, "skip_doctor"))
        self.assertFalse(hasattr(args, "with_wechat"))

    def test_restart_accepts_with_wechat(self):
        args = self.parser.parse_args(["restart", "--with-wechat"])
        self.assertTrue(args.with_wechat)

    def test_start_flags_default_off(self):
        args = self.parser.parse_args(["start"])
        self.assertFalse(args.skip_doctor)
        self.assertFalse(args.with_wechat)
        self.assertFalse(args.no_supervise)
        self.assertFalse(args.yes)

    def test_autostart_defaults_to_status(self):
        args = self.parser.parse_args(["autostart"])
        self.assertEqual(args.action, "status")


class OwnershipTests(unittest.TestCase):
    """端口能通 ≠ 是本目录的实例。

    升级时旧副本常还在跑，之前 doctor 会把它当成本目录已经装好。
    """

    def test_same_root_for_own_payload(self):
        payload = {"ok": True, "root": botctl.ROOT}
        self.assertTrue(botctl._same_root(payload))

    def test_other_root_is_rejected(self):
        payload = {"ok": True, "root": "/somewhere/else/wxbot"}
        self.assertFalse(botctl._same_root(payload))

    def test_missing_root_stays_compatible(self):
        # 老版本 /health 没有 root 字段，不能因此误判成"别人的"。
        self.assertTrue(botctl._same_root({"ok": True}))

    def test_gui_root_shape(self):
        self.assertTrue(botctl._same_gui_root({"runtime": {"root": botctl.ROOT}}))
        self.assertTrue(botctl._same_gui_root(
            {"runtime": {"instance": {"root": botctl.ROOT}}}))
        self.assertFalse(botctl._same_gui_root(
            {"runtime": {"root": "/elsewhere"}}))


class GuiUrlTests(unittest.TestCase):
    def test_gui_command_checks_well_formed_state_url(self):
        """曾经的 bug：url.replace('/', '') 把 http:// 也削掉了。"""
        seen = []

        def fake_http(url, timeout=2.0):
            seen.append(url)
            return {"ok": True}

        with mock.patch.object(botctl, "http_json", fake_http), \
                mock.patch.object(botctl.subprocess, "run"), \
                mock.patch.object(botctl, "good"):
            code = botctl.cmd_gui(None)
        self.assertEqual(code, 0)
        self.assertEqual(seen, ["http://127.0.0.1:%d/api/state" % botctl.instance.gui_port()])


class VersionTests(unittest.TestCase):
    def test_version_reads_file(self):
        from botlib import version

        self.assertRegex(version.read(), r"^\d+\.\d+\.\d+$")

    def test_version_missing_file_is_safe(self):
        from botlib import version

        with mock.patch.object(version, "VERSION_FILE", "/nonexistent/VERSION"):
            self.assertEqual(version.read(), "0.0.0")


if __name__ == "__main__":
    unittest.main()
