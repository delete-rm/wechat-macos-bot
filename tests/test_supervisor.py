"""守护进程的决策逻辑：什么时候重启、什么时候停手。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import supervisor


class FakeChild:
    def __init__(self, code):
        self.pid = 1234
        self._code = code
        self._done = False

    def wait(self):
        return self._code

    def poll(self):
        return self._code if self._done else None

    def terminate(self):
        self._done = True


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.logs = []

    def make(self, codes):
        queue = list(codes)
        sup = supervisor.Supervisor([], self._tmp.name, log=self.logs.append)
        sup.backoff_scale = 0.0

        def spawn():
            sup._child = FakeChild(queue.pop(0))
            sup._write_status({"state": "running"})
            return sup._child

        sup._spawn = spawn
        return sup, queue

    def test_normal_exit_does_not_restart(self):
        sup, queue = self.make([0])
        self.assertEqual(sup.run(), 0)
        self.assertEqual(queue, [])
        self.assertEqual(sup.crashes, [])

    def test_crash_is_restarted(self):
        sup, queue = self.make([3, 0])
        self.assertEqual(sup.run(), 0)
        self.assertEqual(queue, [])
        self.assertEqual(len(sup.crashes), 1)

    def test_circuit_opens_after_limit(self):
        sup, _queue = self.make([1] * supervisor.MAX_CRASHES)
        code = sup.run()
        self.assertEqual(code, 1)
        self.assertEqual(len(sup.crashes), supervisor.MAX_CRASHES)
        self.assertTrue(any("熔断" in row for row in self.logs))

    def test_backoff_grows_and_caps(self):
        self.assertEqual(supervisor.backoff_for(1), 1)
        self.assertEqual(supervisor.backoff_for(2), 2)
        # 超出表长后保持最后一档，不会无限增长
        self.assertEqual(
            supervisor.backoff_for(99), supervisor.BACKOFF[-1]
        )
        self.assertEqual(supervisor.BACKOFF, tuple(sorted(supervisor.BACKOFF)))
        self.assertLessEqual(supervisor.BACKOFF[-1], 300)

    def test_status_none_without_file(self):
        self.assertIsNone(supervisor.status(self._tmp.name))

    def test_status_ignores_dead_pid(self):
        path = os.path.join(self._tmp.name, "supervisor.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"pid": 999999, "state": "running"}, handle)
        self.assertIsNone(supervisor.status(self._tmp.name))


if __name__ == "__main__":
    unittest.main()
