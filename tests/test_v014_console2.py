"""v0.14.0 Console 2.0 后端能力测试：
- 首屏 5 步实时新手教程状态与 4 套场景预设清单（GET /api/lifeos）
- 一键应用 4 套场景预设（apply_preset）
- 全局静音切换（toggle_mute）
- 可视化表情包纠错馆原地修改并锁定（POST /api/stickers action=correct）
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from gui import server as gui_server


class TestV014Console2APIs(unittest.TestCase):
    def test_read_lifeos_includes_tutorial_presets_and_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                data = gui_server.read_lifeos()
                self.assertTrue(data["ok"])
                tut = data.get("tutorial") or {}
                self.assertEqual(tut.get("total"), 5)
                self.assertEqual(len(tut.get("steps") or []), 5)
                step_ids = [s["id"] for s in tut["steps"]]
                self.assertEqual(step_ids, ["model", "patch", "services", "seed", "mode"])

                presets = data.get("presets") or []
                self.assertEqual(len(presets), 4)
                self.assertEqual([p["id"] for p in presets], ["quiet", "lifeos", "group", "fortress"])

                self.assertIn("components", data)
                self.assertIn("muted", data)
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env

    def test_apply_preset_and_toggle_mute(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                applied = {}

                def _fake_apply(patch):
                    applied.update(patch)
                    return dict(patch)

                with mock.patch.object(gui_server, "apply_config", side_effect=_fake_apply):
                    for pid in ("quiet", "lifeos", "group", "fortress"):
                        applied.clear()
                        res = gui_server.lifeos_action({"action": "apply_preset", "preset": pid})
                        self.assertTrue(res["ok"])
                        self.assertEqual(res["preset"], pid)
                        self.assertTrue(len(applied) >= 5)

                    bad = gui_server.lifeos_action({"action": "apply_preset", "preset": "unknown"})
                    self.assertFalse(bad["ok"])

                m1 = gui_server.lifeos_action({"action": "toggle_mute", "seconds": 1800})
                self.assertTrue(m1["ok"])
                self.assertTrue(m1["muted"])
                self.assertGreater(m1["remain"], 0)

                m2 = gui_server.lifeos_action({"action": "toggle_mute"})
                self.assertTrue(m2["ok"])
                self.assertFalse(m2["muted"])
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env

    def test_correct_sticker_locks_verified_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                out = gui_server.correct_sticker(
                    {"key": "cat_paint_01", "description": "白色小猫叼着画笔涂鸦"}
                )
                self.assertTrue(out["ok"])
                self.assertEqual(out["count"], 1)
                entry = out["entries"][0]
                self.assertEqual(entry["key"], "cat_paint_01")
                self.assertTrue(entry["verified"])
                self.assertIn("画笔", entry["description"])

                with self.assertRaises(ValueError):
                    gui_server.correct_sticker({"key": "", "description": ""})
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env


if __name__ == "__main__":
    unittest.main()
