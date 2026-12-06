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


class DefaultStateDirTests(unittest.TestCase):
    """默认目录必须集中在 state/，并能在升级时把旧数据搬进来。"""

    def test_default_is_state_dir(self):
        with _Env(WXBOT_STATE_DIR=None, WXBOT_PROFILE_NAME=None):
            path = instance.state_dir({})
            self.assertEqual(path, instance.default_state_dir())
            self.assertTrue(path.endswith(os.sep + "state"))
            self.assertTrue(os.path.isdir(path))

    def test_explicit_relative_state_dir_still_wins(self):
        with _Env(WXBOT_STATE_DIR=None, WXBOT_PROFILE_NAME=None):
            path = instance.state_dir({"state_dir": "mydata"})
            self.assertTrue(path.endswith("mydata"))
            self.assertFalse(path.endswith(os.sep + "state"))

    def test_migrate_moves_legacy_and_keeps_newer(self):
        import shutil

        target = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, target, True)
        fake_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, fake_root, True)
        old_root = instance.ROOT
        instance.ROOT = fake_root
        try:
            with open(os.path.join(fake_root, "facts.json"), "w", encoding="utf-8") as handle:
                handle.write('{"legacy": true}')
            os.makedirs(os.path.join(fake_root, "brain"))
            with open(os.path.join(fake_root, "brain", "brain.db"), "w", encoding="utf-8") as handle:
                handle.write("x")
            # 目标已有同名文件：不能被覆盖，也不能被删。
            with open(os.path.join(target, "facts.json"), "w", encoding="utf-8") as handle:
                handle.write('{"fresh": true}')
            moved = instance.migrate_legacy(target)
            self.assertGreaterEqual(moved, 1)
            with open(os.path.join(target, "facts.json"), encoding="utf-8") as handle:
                self.assertIn("fresh", handle.read())
            self.assertTrue(os.path.isfile(os.path.join(target, "brain", "brain.db")))
            # 第二次调用有标记，不再扫描。
            self.assertEqual(instance.migrate_legacy(target), 0)
        finally:
            instance.ROOT = old_root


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
