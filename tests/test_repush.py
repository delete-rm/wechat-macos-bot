import os
import tempfile
import time
import unittest

from botlib import repush


class TargetTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(
            repush.targets("a@chatroom, group:b@chatroom，c@chatroom"),
            ["group:a@chatroom", "group:b@chatroom", "group:c@chatroom"],
        )

    def test_ignore_private(self):
        self.assertEqual(repush.targets("wxid_x, a@chatroom"), ["group:a@chatroom"])

    def test_empty(self):
        self.assertEqual(repush.targets(""), [])


class DueTests(unittest.TestCase):
    def test_on_time(self):
        ts = time.mktime((2026, 12, 4, 10, 1, 0, 0, 0, -1))
        self.assertTrue(repush.due_now(ts, "10:00", 180))

    def test_too_late(self):
        ts = time.mktime((2026, 12, 4, 14, 0, 0, 0, 0, -1))
        self.assertFalse(repush.due_now(ts, "10:00", 60))

    def test_bad_time_falls_back(self):
        ts = time.mktime((2026, 12, 4, 10, 1, 0, 0, 0, -1))
        self.assertTrue(repush.due_now(ts, "xx", 180))


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "r.json")
        self.state = repush.RepushState(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_due_then_mark(self):
        now = time.time()
        self.assertTrue(self.state.due("group:a@chatroom", days=7, now=now))
        self.state.mark("group:a@chatroom", now)
        self.assertFalse(self.state.due("group:a@chatroom", days=7, now=now + 86400))
        self.assertTrue(self.state.due("group:a@chatroom", days=7, now=now + 8 * 86400))

    def test_per_chat(self):
        now = time.time()
        self.state.mark("group:a@chatroom", now)
        self.assertTrue(self.state.due("group:b@chatroom", days=7, now=now))

    def test_persist(self):
        self.state.mark("group:a@chatroom", 1000)
        again = repush.RepushState(self.path)
        self.assertEqual(again.last("group:a@chatroom"), 1000)


if __name__ == "__main__":
    unittest.main()
