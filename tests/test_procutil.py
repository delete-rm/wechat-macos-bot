"""跨平台进程探活。

重点回归：Windows 上的 `os.kill(pid, 0)` 会真的杀进程。任何「探活」
都不许直接调它，必须走 `procutil.pid_alive`。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from botlib import procutil


class PidAliveTests(unittest.TestCase):
    def test_current_process_is_alive(self):
        self.assertTrue(procutil.pid_alive(os.getpid()))

    def test_invalid_pid_is_not_alive(self):
        for value in (None, "", "abc", 0, -1, -999):
            with self.subTest(value=value):
                self.assertFalse(procutil.pid_alive(value))

    def test_reaped_child_is_not_alive(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        self.assertFalse(procutil.pid_alive(child.pid))


class NoBareProbeTests(unittest.TestCase):
    """静态检查：业务代码里不许出现 os.kill(pid, 0) 这种探活写法。"""

    def test_no_os_kill_zero_probe(self):
        pattern = re.compile(r"os\.kill\([^)]*,\s*0\s*\)")
        offenders = []
        for base, _dirs, names in os.walk(ROOT):
            if any(part in base for part in (".git", ".venv", "node_modules", "tests")):
                continue
            for name in names:
                # procutil 是唯一允许直接调 os.kill 的地方。
                if not name.endswith(".py") or name == "procutil.py":
                    continue
                path = os.path.join(base, name)
                try:
                    with open(path, encoding="utf-8") as handle:
                        text = handle.read()
                except OSError:
                    continue
                for number, row in enumerate(text.splitlines(), 1):
                    code = row.split("#", 1)[0]
                    if pattern.search(code):
                        offenders.append("%s:%d %s" % (path, number, code.strip()))
        self.assertEqual(
            offenders,
            [],
            "Windows 上 os.kill(pid, 0) 会终止进程，请改用 procutil.pid_alive：\n"
            + "\n".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
