"""解释器选择：装了 .venv 就不能再退回系统 python3。

真 bug：install.sh 把依赖装进 .venv，启动脚本却用系统 python3，
用户装完一启动就缺 PIL。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from botlib import pythonenv


class InterpreterTests(unittest.TestCase):
    def test_missing_venv_falls_back_to_current(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(pythonenv.venv_python(root), "")
            self.assertEqual(pythonenv.interpreter(root), sys.executable)
            self.assertFalse(pythonenv.using_venv(root))

    def test_existing_venv_wins(self):
        with tempfile.TemporaryDirectory() as root:
            if sys.platform.startswith("win"):
                target = os.path.join(root, ".venv", "Scripts", "python.exe")
            else:
                target = os.path.join(root, ".venv", "bin", "python")
            os.makedirs(os.path.dirname(target))
            open(target, "w").close()
            self.assertEqual(pythonenv.venv_python(root), target)
            self.assertEqual(pythonenv.interpreter(root), target)

    def test_using_venv_detects_same_file(self):
        with tempfile.TemporaryDirectory() as root:
            target = pythonenv.venv_python(root) or os.path.join(
                root, ".venv", "bin", "python"
            )
            os.makedirs(os.path.dirname(target), exist_ok=True)
            open(target, "w").close()
            with mock.patch.object(pythonenv.sys, "executable", target):
                self.assertTrue(pythonenv.using_venv(root))
            with mock.patch.object(pythonenv.sys, "executable", "/usr/bin/python3"):
                self.assertFalse(pythonenv.using_venv(root))


class DoctorInterpreterTests(unittest.TestCase):
    def test_doctor_flags_system_python_when_venv_exists(self):
        import botctl

        with mock.patch.object(botctl.pythonenv, "venv_python", return_value="/x/.venv/bin/python"), \
                mock.patch.object(botctl.pythonenv, "using_venv", return_value=False):
            ok, detail = botctl._check_python()
        self.assertFalse(ok)
        self.assertIn(".venv", detail)

    def test_doctor_accepts_running_inside_venv(self):
        import botctl

        with mock.patch.object(botctl.pythonenv, "venv_python", return_value="/x/.venv/bin/python"), \
                mock.patch.object(botctl.pythonenv, "using_venv", return_value=True):
            ok, detail = botctl._check_python()
        self.assertTrue(ok)
        self.assertIn(".venv", detail)


if __name__ == "__main__":
    unittest.main()
