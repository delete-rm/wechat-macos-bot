"""默认 state_dir 就是仓库根目录，所以每个运行文件都必须被忽略。

为什么要有这条测试：`instance.state_dir()` 在没配 state_dir 时返回 ROOT，
bot.py 里所有 `os.path.join(STATE_DIR, "...")` 就会直接落在仓库根目录。
只要新增一个状态文件却忘了写进 .gitignore，`git add -A` 就会把会话 key、
花费、真人原话、声纹一起提交——这类事故只看代码是看不出来的。

这里不维护第二份名单：直接从 bot.py 抽出真实路径，再问 git 有没有忽略。
新增状态文件时测试会自动覆盖到，不需要同步修改。
"""

import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOT = os.path.join(ROOT, "bot.py")
DEPLOY = os.path.join(ROOT, "gui", "deploy.py")

# 只抓「STATE_DIR 拼接」这一种写法：它们是运行时状态，不是源码。
_STATE_JOIN = re.compile(
    r'os\.path\.join\(\s*STATE_DIR\s*,\s*"([^"]+)"\s*\)'
)


def state_paths():
    with open(BOT, encoding="utf-8") as handle:
        text = handle.read()
    return sorted(set(_STATE_JOIN.findall(text)))


def git_ignored(names):
    """批量问 git：这些名字（即使文件还不存在）会不会被忽略。

    `.gitignore` 里的 `doc_cache/` 只匹配目录，而 check-ignore 对不存在的
    路径无从判断类型，所以目录名要再带一次斜杠问。两种写法任一命中即算
    被忽略——这不是放宽规则，而是让目录规则也能被正确验证。
    """
    if not names:
        return {}
    candidates = []
    for name in names:
        candidates.append(name)
        candidates.append(name.rstrip("/") + "/")
    proc = subprocess.run(
        ["git", "check-ignore", "--no-index", "--stdin"],
        cwd=ROOT,
        input="\n".join(candidates) + "\n",
        capture_output=True,
        text=True,
    )
    # 0 = 至少一条被忽略；1 = 一条都没有。两者都不是错误。
    if proc.returncode not in (0, 1):
        raise AssertionError("git check-ignore 失败：%s" % proc.stderr)
    ignored = {
        line.strip().rstrip("/")
        for line in proc.stdout.splitlines()
        if line.strip()
    }
    return {name: name.rstrip("/") in ignored for name in names}


class StateIgnoreTests(unittest.TestCase):
    def test_bot_state_files_are_ignored(self):
        names = state_paths()
        self.assertTrue(names, "没从 bot.py 里解析出任何 STATE_DIR 路径")
        result = git_ignored(names)
        missing = sorted(name for name, ok in result.items() if not ok)
        self.assertEqual(
            missing,
            [],
            "这些运行文件会落在仓库根目录却没被 .gitignore 忽略："
            + ", ".join(missing),
        )

    def test_usage_and_brain_files_covered(self):
        """抽查最容易泄露的几项，防止正则在重构后被悄悄改坏。"""
        names = set(state_paths())
        for expected in ("usage.db", "facts.json", "kb.json", "trace.jsonl"):
            self.assertIn(expected, names)
        result = git_ignored(sorted(names))
        for expected in ("usage.db", "facts.json", "kb.json", "trace.jsonl"):
            self.assertTrue(result[expected], expected + " 没有被忽略")


class ShareBundleTests(unittest.TestCase):
    def test_share_bundle_excludes_runtime_files(self):
        """分享包是发给别人的，运行数据一个都不能带。"""
        with open(DEPLOY, encoding="utf-8") as handle:
            text = handle.read()
        for expected in ("usage.db", "facts.json", "kb.json", "trace.jsonl",
                         "voiceprints.json", "voice_profiles.json"):
            self.assertIn(
                '"%s"' % expected,
                text,
                "gui/deploy.py 的分享包没有排除 %s" % expected,
            )


if __name__ == "__main__":
    unittest.main()
