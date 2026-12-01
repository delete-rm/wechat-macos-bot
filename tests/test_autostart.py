"""开机自启：只测纯生成逻辑，不真的去动系统服务。"""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from botlib import autostart


class PlistTests(unittest.TestCase):
    def test_plist_is_valid_xml_and_has_required_keys(self):
        import plistlib

        data = plistlib.loads(autostart._plist().encode("utf-8"))
        self.assertEqual(data["Label"], autostart.LABEL)
        self.assertTrue(data["RunAtLoad"])
        self.assertTrue(data["KeepAlive"])
        self.assertTrue(data["WorkingDirectory"])
        joined = " ".join(data["ProgramArguments"])
        self.assertIn("gui", joined)
        self.assertIn("server.py", joined)

    def test_plist_escapes_xml_specials(self):
        import plistlib

        with mock.patch.object(autostart, "ROOT", "/tmp/a&b<c>"):
            text = autostart._plist()
        self.assertIn("&amp;", text)
        self.assertNotIn("/tmp/a&b<c>", text)
        data = plistlib.loads(text.encode("utf-8"))
        self.assertEqual(data["WorkingDirectory"], "/tmp/a&b<c>")

    def test_gui_command_points_at_existing_script(self):
        _python, script = autostart._gui_command()
        self.assertTrue(script.endswith(os.path.join("gui", "server.py")))
        self.assertTrue(os.path.exists(script))


class StatusTests(unittest.TestCase):
    def test_status_on_macos_reflects_plist_presence(self):
        if sys.platform != "darwin":
            self.skipTest("只在 macOS 上验证路径逻辑")
        import tempfile

        with tempfile.TemporaryDirectory() as home:
            with mock.patch.dict(os.environ, {"HOME": home}):
                self.assertFalse(autostart.status())
                path = autostart.plist_path()
                self.assertTrue(path.startswith(home))
                autostart.atomic_write(path, "<plist/>")
                self.assertTrue(autostart.status())


if __name__ == "__main__":
    unittest.main()
