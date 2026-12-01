"""启动脚本的一致性检查。

这些脚本不能在 macOS 上真跑（尤其 .bat），但它们最容易犯同一类错误：
装了 .venv 却还用系统 python。这里做静态断言，防止改代码时又退回去。
"""

import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


class LauncherScriptTests(unittest.TestCase):
    def test_posix_launchers_prefer_venv(self):
        for name in ("wxbot.sh", "wxbot-gui.sh"):
            with self.subTest(name=name):
                text = read(name)
                self.assertIn(".venv/bin/python", text)

    def test_windows_launchers_prefer_venv(self):
        for name in ("wxbot-gui.bat",):
            with self.subTest(name=name):
                text = read(name)
                self.assertIn(r".venv\Scripts\python.exe", text)

    def test_windows_gui_stop_has_port_fallback(self):
        text = read("wxbot-gui.bat")
        self.assertIn("Get-NetTCPConnection", text)

    def test_posix_gui_supports_restart(self):
        """用户很自然会敲 restart；不支持时报错信息还说不清。"""
        text = read("wxbot-gui.sh")
        self.assertIn("restart)", text)

    def test_posix_gui_stop_scopes_to_own_root(self):
        """按 pgrep 全杀会误伤同机另一份副本的界面。"""
        text = read("wxbot-gui.sh")
        self.assertIn("gui/server.py", text)
        self.assertIn('"$ROOT"', text)

    def test_posix_gui_pidfile_is_per_checkout(self):
        """只按端口命名 pidfile 时，两份副本会互相 kill。"""
        text = read("wxbot-gui.sh")
        self.assertIn("ROOT_HASH", text)
        self.assertNotIn('PIDFILE="/tmp/wxbot-gui-${PORT}.pid"', text)

    def test_installers_use_requirements_file(self):
        for name in ("install.sh", "install.bat"):
            with self.subTest(name=name):
                self.assertIn("requirements.txt", read(name))

    def test_frida_is_darwin_only(self):
        """Windows 用 wcferry，不该被 frida 的安装失败卡住。"""
        text = read("requirements.txt")
        line = [l for l in text.splitlines() if l.startswith("frida")]
        self.assertTrue(line, "requirements.txt 里应有 frida")
        self.assertIn('sys_platform == "darwin"', line[0])

    def test_no_hardcoded_secret_in_launchers(self):
        for name in ("install.sh", "install.bat", "wxbot.sh", "wxbot-gui.sh", "wxbot-gui.bat"):
            with self.subTest(name=name):
                text = read(name)
                self.assertNotIn("sk-", text)


if __name__ == "__main__":
    unittest.main()
