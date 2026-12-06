"""每日归档：把当天的摘要单独存一份 Markdown，方便日后回看和导出。

和 digest 的区别：

  digest   当天 22:30 生成一条消息发出去，不落盘。
  journal  每天把摘要写成 <state_dir>/journal/2026-12-04.md，
           可以跨天翻看、可以被编辑器搜索，也不会因为微信清理而丢。

只保留最近 N 天（默认 365），旧的自动删除。
"""

from __future__ import annotations

import os
import re
import time

MAX_DAYS = 365
NAME = re.compile(r"^\d{4}-\d{2}-\d{2}\.md$")
# 目录名单独抽出来，tests/test_private_ignores.py 靠它确认 .gitignore 没漏。
DIR_NAME = "journal"


def _dir(state_dir):
    path = os.path.join(str(state_dir or "."), DIR_NAME)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def write(state_dir, day, text):
    """写当天归档。失败返回空串，不影响主流程。"""
    body = str(text or "").strip()
    if not body:
        return ""
    directory = _dir(state_dir)
    target = os.path.join(directory, f"{day}.md")
    header = f"# {day}\n\n"
    try:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(header + body + "\n")
    except OSError:
        return ""
    return target


def list_days(state_dir, limit=60):
    directory = _dir(state_dir)
    try:
        names = [name for name in os.listdir(directory) if NAME.match(name)]
    except OSError:
        return []
    names.sort(reverse=True)
    rows = []
    for name in names[: max(1, int(limit or 60))]:
        path = os.path.join(directory, name)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        rows.append({
            "day": name[:-3],
            "size": stat.st_size,
            "mtime": stat.st_mtime,
        })
    return rows


def read(state_dir, day, limit_chars=20000):
    if not NAME.match(f"{day}.md"):
        return ""
    path = os.path.join(_dir(state_dir), f"{day}.md")
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(limit_chars)
    except OSError:
        return ""


def prune(state_dir, keep_days=MAX_DAYS):
    directory = _dir(state_dir)
    cutoff = time.time() - max(1, int(keep_days or MAX_DAYS)) * 86400
    removed = 0
    try:
        names = os.listdir(directory)
    except OSError:
        return 0
    for name in names:
        if not NAME.match(name):
            continue
        path = os.path.join(directory, name)
        try:
            if os.path.getmtime(path) < cutoff:
                os.unlink(path)
                removed += 1
        except OSError:
            continue
    return removed

