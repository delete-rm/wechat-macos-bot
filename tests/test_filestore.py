"""本地状态文件：原子写、权限、损坏文件回退。"""

import json
import os
import stat
import tempfile
import unittest

from botlib import filestore


class FileStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_and_read_json(self):
        path = os.path.join(self.dir, "a.json")
        self.assertTrue(filestore.write_json(path, {"k": "值"}))
        self.assertEqual(filestore.read_json(path), {"k": "值"})

    def test_permission_is_private(self):
        path = os.path.join(self.dir, "a.json")
        filestore.write_json(path, {"k": 1})
        mode = stat.S_IMODE(os.stat(path).st_mode)
        self.assertEqual(mode & 0o066, 0)

    def test_no_leftover_temp(self):
        path = os.path.join(self.dir, "a.json")
        filestore.write_json(path, {"k": 1})
        leftovers = [n for n in os.listdir(self.dir) if n.startswith(".tmp-")]
        self.assertEqual(leftovers, [])

    def test_overwrite_keeps_old_on_bad_data(self):
        path = os.path.join(self.dir, "a.json")
        filestore.write_json(path, {"k": "old"})
        self.assertFalse(filestore.write_json(path, {"x": object()}))
        self.assertEqual(filestore.read_json(path), {"k": "old"})

    def test_read_missing_returns_default(self):
        self.assertEqual(
            filestore.read_json(os.path.join(self.dir, "none.json"), {"d": 1}),
            {"d": 1},
        )

    def test_read_broken_returns_default(self):
        path = os.path.join(self.dir, "bad.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{坏")
        self.assertIsNone(filestore.read_json(path))

    def test_insecure_detects_group_readable(self):
        path = os.path.join(self.dir, "a.json")
        filestore.write_json(path, {"k": 1})
        os.chmod(path, 0o644)
        self.assertTrue(filestore.insecure(path))

    def test_private_file_is_not_insecure(self):
        path = os.path.join(self.dir, "a.json")
        filestore.write_json(path, {"k": 1})
        self.assertFalse(filestore.insecure(path))

    def test_write_text(self):
        path = os.path.join(self.dir, "a.txt")
        self.assertTrue(filestore.write_text(path, "你好"))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "你好")


if __name__ == "__main__":
    unittest.main()
