"""一键升级：只允许干净工作区 + fast-forward，失败不毁本地。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui import updates


def git(root, *args):
    subprocess.run(
        ["git", *args], cwd=root, check=True,
        capture_output=True, text=True,
    )


class UpgradeSafetyTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "test@example.invalid")
        git(self.root, "config", "user.name", "test")
        with open(os.path.join(self.root, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("one\n")
        git(self.root, "add", "a.txt")
        git(self.root, "commit", "-q", "-m", "one")

    def test_clean_repo_plan(self):
        plan = updates.upgrade_plan(self.root)
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["branch"], "main")
        self.assertEqual(plan["remote"], "")

    def test_dirty_repo_is_refused(self):
        with open(os.path.join(self.root, "a.txt"), "a", encoding="utf-8") as handle:
            handle.write("local change\n")
        plan = updates.upgrade_plan(self.root)
        self.assertFalse(plan["ok"])
        self.assertIn("未提交", plan["error"])
        self.assertIn("a.txt", plan["dirty"])

    def test_diverged_branch_is_refused(self):
        """本地有独有提交时不能自动升级，否则等于丢掉自己的改动。"""
        with open(os.path.join(self.root, "b.txt"), "w", encoding="utf-8") as handle:
            handle.write("local\n")
        git(self.root, "add", "b.txt")
        git(self.root, "commit", "-q", "-m", "local")
        result = updates.upgrade(self.root, target="main", fetch=False)
        # 没有 origin 时应该直接报错，且不修改 HEAD。
        self.assertFalse(result["ok"])
        self.assertTrue(os.path.isfile(os.path.join(self.root, "b.txt")))

    def test_non_git_directory_is_refused(self):
        plain = tempfile.mkdtemp()
        plan = updates.upgrade_plan(plain)
        self.assertFalse(plan["ok"])
        self.assertIn("git", plan["error"])


if __name__ == "__main__":
    unittest.main()
