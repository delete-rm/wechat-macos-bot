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

# 运行时状态不只写在 bot.py：botlib/、gui/、wcferry_bridge.py 都会往
# state_dir 落文件。只扫 bot.py 会漏掉 backups/、journal/、care.json 这类，
# 2026-12 就因此把整份含 api_key 的配置副本留成了「可提交」状态。
# 这里扫全仓 Python，凡是 join(state_dir, "...") 都算运行数据。
_STATE_JOIN = re.compile(
    r'os\.path\.join\(\s*(?:str\()?'
    r'(?:state_dir|STATE_DIR|self\.state|self\.state_dir)'
    r'\b[^,)]*(?:\))?\s*,\s*(?:"([^"/]+)"|([A-Za-z_][A-Za-z0-9_]*))'
)

# 有的模块把目录名抽成常量（backup.DIR_NAME、journal.DIR_NAME），
# 这样 .gitignore 和测试能引用同一处。这里把同文件里的纯字符串常量解出来。
_CONST = re.compile(r'^([A-Z_][A-Z0-9_]*)\s*=\s*"([^"/]+)"\s*$', re.M)

# 不是运行数据的目录：逆向工程素材、第三方源码、测试夹具、二进制产物。
_SKIP_DIRS = {
    ".git", "vendor", "wechat_chatter", "tests", "node_modules",
    "onebot_release", "version_bin", "staging",
}


def _source_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            if name.endswith(".py"):
                yield os.path.join(dirpath, name)


def state_paths():
    names = set()
    for path in _source_files():
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            continue
        consts = dict(_CONST.findall(text))
        for literal, identifier in _STATE_JOIN.findall(text):
            if literal:
                names.add(literal)
            elif identifier in consts:
                names.add(consts[identifier])
    # 文档字符串/占位符会混进来，它们不是真实文件名。
    return sorted(name for name in names if "..." not in name and name.strip())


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
    def test_state_files_are_ignored(self):
        names = state_paths()
        self.assertTrue(names, "没从源码里解析出任何 state_dir 路径")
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
        for expected in ("usage.db", "facts.json", "kb.json", "trace.jsonl",
                         "backups", "journal", "care.json", "supervisor.json",
                         "contacts_export.json"):
            self.assertIn(expected, names)
        result = git_ignored(sorted(names))
        for expected in ("usage.db", "facts.json", "kb.json", "trace.jsonl",
                         "backups", "journal", "care.json", "supervisor.json",
                         "contacts_export.json"):
            self.assertTrue(result[expected], expected + " 没有被忽略")


class ShareBundleTests(unittest.TestCase):
    def test_share_bundle_excludes_runtime_files(self):
        """分享包是发给别人的，运行数据一个都不能带。"""
        with open(DEPLOY, encoding="utf-8") as handle:
            text = handle.read()
        for expected in ("usage.db", "facts.json", "kb.json", "trace.jsonl",
                         "voiceprints.json", "voice_profiles.json",
                         "care.json", "supervisor.json",
                         "contacts_export.json"):
            self.assertIn(
                '"%s"' % expected,
                text,
                "gui/deploy.py 的分享包没有排除 %s" % expected,
            )
        for expected in ("backups", "journal", "wcferry_media"):
            self.assertIn(
                '"%s"' % expected,
                text,
                "gui/deploy.py 的分享包没有排除 %s/ 目录" % expected,
            )


if __name__ == "__main__":
    unittest.main()
