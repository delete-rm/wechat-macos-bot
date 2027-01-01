#!/usr/bin/env python3
"""发布前自检：链接、大件、隐私、许可证。

用法：
    python3 tools/check_release.py          # 只做离线检查
    python3 tools/check_release.py --online # 同时检查 README 里的链接

这个脚本只读仓库，不修改文件。CI 会跑同一套离线检查，避免 README 再次
写错仓库名、漏掉许可证，或把本机运行数据带进公开仓库。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(ROOT, "README.md")
NOTICE = os.path.join(ROOT, "NOTICE")
INSERT_DYLIB_LICENSE = os.path.join(ROOT, "vendor", "insert_dylib", "LICENSE")

# GitHub 单文件硬限制是 100MB；这里用 50MB 留余量，也避免 clone 太大。
MAX_TRACKED_BYTES = 50 * 1024 * 1024

SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_-]{20,}"), "OpenAI 风格密钥"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "GitHub token"),
    (re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"), "私钥"),
]

# wxid 的真实形态是 wxid_ + 较长随机串；测试里的 wxid_abc、wxid_friend、
# wxid_prefix_is_still_stripped 都是有意义的占位符，不能一律报错。
# 真实 wxid 的形态是 wxid_ + 14 位小写字母数字。测试/文档示例统一用
# 带下划线的 wxid_sample 形式，因此不会被这条规则命中。
REAL_WXID = re.compile(r"wxid_[a-z0-9]{14}(?![a-z0-9])")

REQUIRED_LINKS = {
    "https://github.com/delete-rm/wechat-macos-bot",
    "https://github.com/yincongcyincong/wechat_chatter",
    "https://github.com/tyilo/insert_dylib",
    "https://frida.re",
}

REQUIRED_POLICY_FILES = ("PRIVACY.md", "SECURITY.md", "CONTRIBUTING.md")

PRIVATE_IGNORES = (
    "bot_config.json",
    "schedules.json",
    "schedules.json.lock",
    "schedules.json.*.tmp",
    "control_inbox/",
    ".env",
    "state/",
    ".wechatbot-tasks/",
    "backups/",
    "journal/",
    "wcferry_media/",
)

# 默认 state_dir 就是仓库根目录，这些文件会和源码并列。它们含会话 key、花费、
# 真人原话或声纹信息，一旦随 `git add -A` 提交就是隐私事故。
RUNTIME_DATA_FILES = (
    "usage.db",
    "usage.db-shm",
    "usage.db-wal",
    "budget_alerts.json",
    "facts.json",
    "kb.json",
    "notices.json",
    "followups.json",
    "handoff.json",
    "pollbook.json",
    "roster.json",
    "quiz.json",
    "slang.json",
    "watches.json",
    "mute.json",
    "repush.json",
    "digest_state.json",
    "weekly_push.json",
    "journal_state.json",
    "morning_state.json",
    "radar_state.json",
    "faq_state.json",
    "llm_breaker.json",
    "trace.jsonl",
    "voice_profiles.json",
    "voiceprints.json",
    "sticker_book.json",
    "group_prompts.json",
    "care.json",
    "supervisor.json",
    "contacts_export.json",
    "kb_guide.json",
    "kb_glance.json",
    "kb_bulletin.json",
    "notice.json",
    "copilot_drafts.json",
    "remote_approvals.json",
    "quick_replies.json",
)

MARKET_INDEX_URL = (
    "https://raw.githubusercontent.com/delete-rm/wechat-macos-bot/"
    "refs/heads/main/dsh-onebot-control/market/index.json"
)


def tracked_files():
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    )
    for name in result.stdout.split(b"\0"):
        if name:
            yield name.decode("utf-8", "replace")


def fail(message):
    print("  ✗ " + message)
    return 1


def ok(message):
    print("  ✓ " + message)
    return 0


def check_sizes():
    print("[大件]")
    bad = 0
    for rel in tracked_files():
        path = os.path.join(ROOT, rel)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if size > MAX_TRACKED_BYTES:
            bad += fail("%s 有 %.1fMB，超过 50MB" % (rel, size / 1048576))
    return bad or ok("没有超过 50MB 的已跟踪文件")


def check_privacy():
    print("[隐私]")
    bad = 0
    files = set(tracked_files())
    # 只查 .gitignore 写没写还不够：规则可能写错位置，或者文件在规则生效前
    # 就已经被提交。这里直接看真实被跟踪的路径，命中就拦住。
    runtime_dirs = {
        "backups", "journal", "wcferry_media", "transcript", "brain",
        "image_store", "cdn_dump", "control_inbox", "img_tmp", "state",
        "doc_cache", "ocr_cache", "sticker_cache", ".wechatbot-tasks",
        "codex-sessions", "staging",
    }
    runtime_files = set(RUNTIME_DATA_FILES) | set(PRIVATE_IGNORES)
    for rel in files:
        parts = rel.split("/")
        if len(parts) > 1 and parts[0] in runtime_dirs:
            bad += fail("运行目录里的文件被跟踪了：%s" % rel)
        elif rel in runtime_files or os.path.basename(rel) in runtime_files:
            bad += fail("运行数据文件被跟踪了：%s" % rel)
    for rel in files:
        if rel in ("LICENSE", "wechat_chatter/LICENSE") or rel.startswith(
            "vendor/insert_dylib/"
        ):
            continue
        path = os.path.join(ROOT, rel)
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        for pattern, label in SECRET_PATTERNS:
            if pattern.search(text):
                bad += fail("%s 里疑似有%s" % (rel, label))
        for wxid in REAL_WXID.findall(text):
            bad += fail("%s 里疑似真实 wxid：%s" % (rel, wxid))
    if "bot_config.json" in files:
        bad += fail("bot_config.json 被跟踪了（含 API Key / wxid）")
    return bad or ok("没有发现密钥、真实 wxid 或 bot_config.json")


def check_license():
    print("[许可证]")
    bad = 0
    for path, label in (
        (os.path.join(ROOT, "LICENSE"), "GPL-3.0 主许可证"),
        (INSERT_DYLIB_LICENSE, "insert_dylib MIT 许可证"),
        (os.path.join(ROOT, "wechat_chatter", "LICENSE"), "上游 GPL-3.0 许可证"),
    ):
        if not os.path.isfile(path):
            bad += fail("缺少%s：%s" % (label, os.path.relpath(path, ROOT)))
    if not os.path.isfile(NOTICE):
        bad += fail("缺少 NOTICE")
    plugin_package = os.path.join(ROOT, "dsh-onebot-control", "package.json")
    try:
        with open(plugin_package, encoding="utf-8") as handle:
            license_id = json.load(handle).get("license")
        if license_id != "GPL-3.0":
            bad += fail("dsh-onebot-control 许可证必须是 GPL-3.0，当前为 %s" % license_id)
    except (OSError, ValueError):
        bad += fail("读不到 dsh-onebot-control/package.json 的 license")
    return bad or ok("主许可证、子包许可证、上游许可证与 NOTICE 齐全")


def check_policies():
    print("[发布策略]")
    bad = 0
    for name in REQUIRED_POLICY_FILES:
        if not os.path.isfile(os.path.join(ROOT, name)):
            bad += fail("缺少 %s" % name)
    try:
        with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as handle:
            ignores = set(handle.read().splitlines())
    except OSError:
        return fail("读不到 .gitignore")
    for pattern in PRIVATE_IGNORES:
        if pattern not in ignores:
            bad += fail(".gitignore 缺少运行数据规则：%s" % pattern)
    for pattern in RUNTIME_DATA_FILES:
        if pattern not in ignores:
            bad += fail(".gitignore 缺少运行数据规则：%s" % pattern)
    return bad or ok("隐私/安全文档与运行数据忽略规则齐全")


def check_readme():
    print("[README]")
    bad = 0
    try:
        with open(README, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return fail("读不到 README.md")
    for link in sorted(REQUIRED_LINKS):
        if link not in text:
            bad += fail("README 缺少链接：%s" % link)
    for stale in ("<this-repo>", "229MB", "weixin-macos", "resign_bot"):
        if stale in text:
            bad += fail("README 仍有过期内容：%s" % stale)
    for heading in ("## 快速开始", "## 前置条件", "## 常见问题", "## 许可证"):
        if heading not in text:
            bad += fail("README 缺少章节：%s" % heading)
    return bad or ok("README 链接与章节检查通过")


def check_docs():
    """文档里的旧脚本名、旧链接，搜到就说明有地方没更新完。"""
    print("[文档一致性]")
    bad = 0
    for rel in ("README.md", "docs/engineering-notes.md", "NOTICE", "bot_config.example.json"):
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        if "resign_bot.sh" in text:
            bad += fail("%s 仍引用已废弃的 resign_bot.sh" % rel)
        if "weixin-macos" in text:
            bad += fail("%s 仍引用错误的 weixin-macos 仓库名" % rel)
    return bad or ok("文档中的脚本名与上游链接一致")


def check_market_index_url():
    """市场地址必须绕过 raw 的 ``main`` 缓存。

    GitHub 的 ``/main/`` raw 路径在部分区域会继续回旧文件；同一个索引用
    ``/refs/heads/main/`` 就能读到当前分支。这里把两种 README 都检查一遍，
    避免新用户照着文档装到旧版插件。
    """
    print("[DSH 市场索引]")
    bad = 0
    for rel in ("README.md", "dsh-onebot-control/README.md"):
        path = os.path.join(ROOT, rel)
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            bad += fail("读不到 %s" % rel)
            continue
        if MARKET_INDEX_URL not in text:
            bad += fail("%s 缺少稳定的市场索引地址" % rel)
        stale = (
            "raw.githubusercontent.com/delete-rm/wechat-macos-bot/"
            "main/dsh-onebot-control/market/index.json"
        )
        if stale in text:
            bad += fail("%s 仍使用会命中旧缓存的 /main/ 索引" % rel)
    return bad or ok("市场索引地址使用 refs/heads/main")


def online_check():
    print("[链接]")
    bad = 0
    for link in sorted(REQUIRED_LINKS):
        request = urllib.request.Request(
            link, method="HEAD", headers={"User-Agent": "wxbot-release-check"}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                if response.status >= 400:
                    bad += fail("%s 返回 %s" % (link, response.status))
                else:
                    print("  ✓ %s" % link)
        except (urllib.error.URLError, OSError) as error:
            bad += fail("%s 无法访问：%s" % (link, error))
    return bad


def main():
    failures = 0
    failures += check_sizes()
    failures += check_privacy()
    failures += check_license()
    failures += check_policies()
    failures += check_readme()
    failures += check_docs()
    failures += check_market_index_url()
    if "--online" in sys.argv[1:]:
        failures += online_check()
    print()
    if failures:
        print("发布前检查未通过：%d 项" % failures)
        return 1
    print("发布前检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
