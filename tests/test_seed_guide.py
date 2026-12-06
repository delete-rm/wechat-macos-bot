"""Windows seed 引导：不把「发一条消息」说成自动捕获，也不误导 macOS。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui import probe


class SeedGuideTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._old = probe.send_status
        probe.send_status = lambda root, limit=400: {
            "ready": False,
            "detail": "发送通道未就绪（缺 newsendmsg seed）",
            "hint": "[not-ready]",
        }

    def tearDown(self):
        probe.send_status = self._old

    def test_windows_does_not_claim_seed(self):
        data = probe.seed_guide(self.dir, "windows")
        self.assertFalse(data["needs_seed"])
        self.assertIn("不需要", data["note"])
        self.assertEqual(len(data["steps"]), 3)

    def test_macos_shows_manual_seed_steps(self):
        data = probe.seed_guide(self.dir, "macos")
        self.assertTrue(data["needs_seed"])
        self.assertIn("手动发一条", data["steps"][0]["text"])
        self.assertIn("重启", data["note"])

    def test_ready_has_no_seed_requirement(self):
        probe.send_status = lambda root, limit=400: {"ready": True, "detail": "ok"}
        data = probe.seed_guide(self.dir, "macos")
        self.assertFalse(data["needs_seed"])


if __name__ == "__main__":
    unittest.main()
