"""实例隔离：端口推导、状态目录、单实例锁。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import instance


class _Env:
    """临时改环境变量，退出时精确还原。"""

    def __init__(self, **values):
        self.values = values
        self.saved = {}

    def __enter__(self):
        for key, value in self.values.items():
            self.saved[key] = os.environ.get(key)
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        return self

    def __exit__(self, *_exc):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class PortTests(unittest.TestCase):
    def test_default_ports(self):
        with _Env(WXBOT_PORT=None, WXBOT_PROFILE_NAME=None,
                  WXBOT_ONEBOT_PORT=None, WXBOT_GUI_PORT=None):
            self.assertEqual(instance.bot_port(), 36060)
            self.assertEqual(instance.gui_port(), 36061)

    def test_explicit_env_wins(self):
        with _Env(WXBOT_PORT="40000", WXBOT_GUI_PORT="40001"):
            self.assertEqual(instance.bot_port(), 40000)
            self.assertEqual(instance.gui_port(), 40001)

    def test_profile_shifts_all_three(self):
        with _Env(WXBOT_PORT=None, WXBOT_GUI_PORT=None,
                  WXBOT_ONEBOT_PORT=None, WXBOT_PROFILE_NAME="second"):
            bot = instance.bot_port()
            gui = instance.gui_port()
            onebot = instance.onebot_port({})
            self.assertTrue(all(1 <= p <= 65535 for p in (bot, gui, onebot)))
            self.assertEqual(len({bot, gui, onebot}), 3)
            self.assertNotEqual(bot, 36060)

    def test_profile_is_stable(self):
        with _Env(WXBOT_PROFILE_NAME="alpha"):
            first = (instance.bot_port(), instance.gui_port())
        with _Env(WXBOT_PROFILE_NAME="alpha"):
            second = (instance.bot_port(), instance.gui_port())
        self.assertEqual(first, second)

    def test_bad_port_falls_back(self):
        with _Env(WXBOT_PORT="not-a-port", WXBOT_PROFILE_NAME=None):
            self.assertEqual(instance.bot_port(), 36060)

    def test_onebot_reads_config_for_default_profile(self):
        with _Env(WXBOT_PROFILE_NAME=None):
            self.assertEqual(
                instance.onebot_port({"onebot": "http://127.0.0.1:59000"}), 59000
            )


class StateDirTests(unittest.TestCase):
    def test_override_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            with _Env(WXBOT_STATE_DIR=tmp, WXBOT_PROFILE_NAME="ignored"):
                self.assertEqual(instance.state_dir({}), os.path.abspath(tmp))

    def test_profile_gets_own_dir(self):
        with _Env(WXBOT_STATE_DIR=None, WXBOT_PROFILE_NAME="second"):
            path = instance.state_dir({})
            self.assertIn(os.path.join("state", "second"), path)
            self.assertTrue(os.path.isdir(path))

    def test_describe_flags_port_conflict(self):
        with _Env(WXBOT_PROFILE_NAME="second"):
            info = instance.describe({"onebot": "http://127.0.0.1:58080"})
            self.assertTrue(info["conflict"])
            self.assertIn(str(info["onebot_port"]), info["conflict"])


class LockTests(unittest.TestCase):
    def test_second_lock_is_busy(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = instance.InstanceLock(tmp)
            self.assertTrue(first.acquire())
            try:
                with self.assertRaises(instance.InstanceBusy):
                    instance.InstanceLock(tmp).acquire()
            finally:
                first.release()

    def test_release_allows_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = instance.InstanceLock(tmp)
            first.acquire()
            first.release()
            second = instance.InstanceLock(tmp)
            self.assertTrue(second.acquire())
            second.release()

    def test_holder_records_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = instance.InstanceLock(tmp)
            lock.acquire()
            try:
                self.assertEqual(lock.holder(), str(os.getpid()))
            finally:
                lock.release()


if __name__ == "__main__":
    unittest.main()
