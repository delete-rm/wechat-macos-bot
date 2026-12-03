"""记忆健康度：空档案、超量、超大附件、跨度过长的判定。"""

import os
import tempfile
import unittest

from botlib import health


NOW = 1_800_000_000


class FakeStore:
    def __init__(self, stats):
        self._stats = {"ok": True, **stats}

    def stats(self):
        return dict(self._stats)


class HealthTests(unittest.TestCase):
    def test_empty_archive_is_clean_with_info(self):
        result = health.check(FakeStore({"total": 0}), now=NOW)
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["items"][0]["level"], "info")

    def test_too_many_events_warns(self):
        result = health.check(FakeStore({"total": 300_000}), now=NOW)
        self.assertTrue(any("条数偏多" in item["title"] for item in result["items"]))
        self.assertLess(result["score"], 100)

    def test_old_archive_warns(self):
        result = health.check(
            FakeStore({"total": 100, "from": NOW - 400 * 86400}), now=NOW
        )
        self.assertTrue(any("跨度" in item["title"] for item in result["items"]))

    def test_large_media_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            blobs = os.path.join(tmp, "brain", "blobs")
            os.makedirs(blobs)
            path = os.path.join(blobs, "a.bin")
            with open(path, "wb") as handle:
                handle.truncate(600 * 1024 * 1024)
            result = health.check(
                FakeStore({"total": 10}), state_dir=tmp, now=NOW
            )
        self.assertTrue(any("占用偏大" in item["title"] for item in result["items"]))

    def test_healthy_archive_says_no_action(self):
        result = health.check(
            FakeStore({"total": 100, "from": NOW - 10 * 86400}), now=NOW
        )
        self.assertIn("不用处理", result["advice"])


if __name__ == "__main__":
    unittest.main()
