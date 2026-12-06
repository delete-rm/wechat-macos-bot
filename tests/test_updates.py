"""更新检查的纯逻辑：版本比较、缓存 TTL、失败静默。

不联网：把 _fetch 换成桩，确认界面轮询永远不会因为 GitHub 不可达而变慢。
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui import updates


class VersionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(updates.parse_version("v0.8.2"), (0, 8, 2))
        self.assertEqual(updates.parse_version("0.10.0"), (0, 10, 0))
        self.assertEqual(updates.parse_version(""), ())
        self.assertEqual(updates.parse_version("latest"), ())

    def test_numeric_not_string_order(self):
        self.assertTrue(updates.is_newer("v0.8.10", "0.8.9"))
        self.assertFalse(updates.is_newer("v0.8.9", "0.8.10"))

    def test_equal_is_not_newer(self):
        self.assertFalse(updates.is_newer("v0.8.2", "0.8.2"))
        self.assertFalse(updates.is_newer("v0.8", "0.8.0"))

    def test_unparseable_never_alerts(self):
        self.assertFalse(updates.is_newer("nightly", "0.8.2"))
        self.assertFalse(updates.is_newer("v0.9.0", ""))


class StatusTests(unittest.TestCase):
    def setUp(self):
        updates.reset()
        self.addCleanup(updates.reset)
        self._old_fetch = updates._fetch
        self.addCleanup(setattr, updates, "_fetch", self._old_fetch)

    def _wait(self, timeout=2.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with updates._lock:
                if not updates._inflight:
                    return
            time.sleep(0.01)
        self.fail("后台检查没有结束")

    def test_first_call_is_non_blocking(self):
        updates._fetch = lambda: {
            "remote_version": "0.9.0",
            "url": "https://example.invalid/r",
            "name": "v0.9.0",
            "published_at": "",
        }
        first = updates.status(local="0.8.2")
        self.assertTrue(first["pending"])
        self.assertFalse(first["update_available"])
        self._wait()
        second = updates.status(local="0.8.2", now=time.time() + 1)
        self.assertTrue(second["checked"])
        self.assertTrue(second["update_available"])
        self.assertEqual(second["remote_version"], "0.9.0")

    def test_failure_is_silent_and_cached(self):
        def boom():
            raise OSError("no network")

        updates._fetch = boom
        updates.status(local="0.8.2")
        self._wait()
        result = updates.status(local="0.8.2", now=time.time() + 1)
        self.assertFalse(result["checked"])
        self.assertFalse(result["update_available"])
        self.assertNotIn("pending", result)

    def test_recheck_after_local_upgrade(self):
        """本地升到远端版本后，缓存不能继续提示更新。"""
        updates._fetch = lambda: {
            "remote_version": "0.9.0",
            "url": "",
            "name": "",
            "published_at": "",
        }
        updates.status(local="0.8.2")
        self._wait()
        later = updates.status(local="0.9.0", now=time.time() + 1)
        self.assertFalse(later["update_available"])

    def test_success_ttl_expires(self):
        updates._fetch = lambda: {
            "remote_version": "0.9.0",
            "url": "",
            "name": "",
            "published_at": "",
        }
        updates.status(local="0.8.2")
        self._wait()
        stale = time.time() + updates.TTL_SECONDS + 5
        result = updates.status(local="0.8.2", now=stale)
        self.assertTrue(result["pending"])


if __name__ == "__main__":
    unittest.main()
