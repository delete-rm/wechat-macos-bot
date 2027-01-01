"""Windows 端导入隔离：不能在 import 阶段碰到 POSIX-only 模块。

真机 wcferry 只在 Windows 上能跑，但绝大多数“双端崩”的问题其实是
模块顶层 import 了 fcntl/termios/pwd 之类的东西。这里把 POSIX-only
模块全部屏蔽，再按 win32 平台逐个导入，能在 mac 上提前发现这类回归。
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MODULES = [
    "botctl",
    "botlib.agent_tools",
    "botlib.cardrender",
    "botlib.console_io",
    "botlib.forward",
    "botlib.instance",
    "botlib.logpath",
    "botlib.netutil",
    "botlib.procutil",
    "botlib.semantic",
    "botlib.social",
    "botlib.supervisor",
    "botlib.timeutil",
    "botlib.uri",
    "botlib.urlread",
    "botlib.version",
    "botlib.wcferry_protocol",
    "gui.deploy",
    "gui.probe",
    "gui.server",
    "wcferry_bridge",
]

# 子进程里执行：屏蔽 POSIX-only 模块后按 win32 导入。
_PROBE = textwrap.dedent(
    """
    import importlib, shutil, subprocess, sys

    BLOCKED = {"fcntl", "pwd", "grp", "resource", "termios", "tty", "pty"}
    for _mod in BLOCKED:
        sys.modules.pop(_mod, None)

    class _Blocker:
        def find_spec(self, fullname, path, target=None):
            if fullname.split(".")[0] in BLOCKED:
                raise ModuleNotFoundError("blocked on posix: " + fullname)
            return None

        def find_module(self, name, path=None):
            if name.split(".")[0] in BLOCKED:
                return self
            return None

        def load_module(self, name):
            raise ImportError("blocked on posix: " + name)

    sys.meta_path.insert(0, _Blocker())
    sys.platform = "win32"

    # 自检：拦截器必须真的能挡住 POSIX 模块，否则下面的“全部导入成功”
    # 就是假通过。
    try:
        importlib.import_module("fcntl")
    except ImportError:
        pass
    else:
        print("blocker self-check failed: fcntl still importable")
        sys.exit(2)

    failed = []
    for name in MODULES:
        try:
            importlib.import_module(name)
        except Exception as error:
            failed.append("%s: %s: %s" % (name, type(error).__name__, error))

    if failed:
        print("\\n".join(failed))
        sys.exit(1)
    """
)


class WindowsImportTests(unittest.TestCase):
    def test_all_entry_modules_import_without_posix(self):
        script = "MODULES = %r\n%s" % (MODULES, _PROBE)
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(
            result.returncode,
            0,
            "Windows 导入失败（顶层用了 POSIX-only 模块？）：\n" + result.stdout + result.stderr,
        )

    def test_core_modules_are_importable_here(self):
        # 反过来也验一遍：本机正常环境下这些模块本身是可导入的。
        for name in MODULES:
            with self.subTest(module=name):
                self.assertIsNotNone(importlib.import_module(name))


if __name__ == "__main__":
    unittest.main()
