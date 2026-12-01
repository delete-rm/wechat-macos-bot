"""对话台账：把每条进出消息追加到 JSONL。

为什么单独存一份，而不是让 GUI 去解析 bot.log：

1. bot.log 是给人看的自由文本，`[in] 昵称 @群 xxx: 内容` 里的昵称本身可能带
   冒号和 "@"，按分隔符切必然出错；
2. R3 发送不写微信本地库，微信客户端里看不到 bot 说的话——这份台账是**唯一**
   能证明"这轮到底说了什么"的地方；
3. 台账按会话分文件，GUI 可以直接读，不需要 bot 在线、也不吃 bot 的内存。

文件布局（state_dir 下）：
    transcript/index.json          会话清单（名字、最后一条时间、条数）
    transcript/<safe_key>.jsonl     每个会话一份，追加写

只做追加和尾部读取，所以 bot 常驻运行时读文件不会拿到半行。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

from .timeutil import to_seconds

MAX_LINES_PER_FILE = 4000
TAIL_BYTES = 256 * 1024
_LOCK = threading.Lock()
_SAFE = re.compile(r"[^A-Za-z0-9_.@-]+")

# 正式目录里出现过手工伪造的「老王/测试水群」对话，被人当成真实聊天记录，
# 排查了半天。现在只认带来源标记的记录：bot.py 走 live，测试脚本走 synthetic。
LIVE_SOURCE = "live"
TEST_SOURCE = "synthetic"


def source_of(record):
    """取记录的来源标记。

    旧记录没有 source 字段，按 live 兼容（读侧不能因此把历史对话全隐藏）。
    但写侧不接受"没标就默认 live"——那正是假数据混进正式目录的路径，见 append()。
    """
    raw = str(record.get("source") or "").strip().lower()
    if raw in (LIVE_SOURCE, TEST_SOURCE):
        return raw
    # 显式标了 synthetic=True 的也算测试数据（早期手写脚本留下的写法）。
    return TEST_SOURCE if record.get("synthetic") else ""


def _dir(state_dir):
    path = os.path.join(state_dir, "transcript")
    os.makedirs(path, exist_ok=True)
    return path


def _file_for(state_dir, chat_key):
    safe = _SAFE.sub("_", str(chat_key or "unknown"))[:80]
    return os.path.join(_dir(state_dir), safe + ".jsonl")


def safe_key(chat_key):
    return _SAFE.sub("_", str(chat_key or "unknown"))[:80]


def append(state_dir, chat_key, record, allow_test=False):
    """追加一条消息。失败不抛：台账坏了不能拖垮回复流程。

    测试数据必须显式 allow_test=True，否则直接丢弃。这条闸门是给"验界面"
    准备的：验渲染请用 WXBOT_STATE_DIR 指到临时目录，别写正式台账。
    """
    if not state_dir:
        return
    entry = dict(record)
    # 台账统一用秒：界面按秒渲染，混进毫秒会显示成 5 万年后的时间。
    entry["ts"] = to_seconds(entry.get("ts"))
    entry.setdefault("key", chat_key)
    if allow_test:
        # 声明了是测试写入，就强制打标，别指望调用方自己记得填 source。
        entry["source"] = TEST_SOURCE
    src = source_of(entry)
    if src == TEST_SOURCE:
        if not allow_test:
            return
        entry["source"] = TEST_SOURCE
        entry["synthetic"] = True
    elif src != LIVE_SOURCE:
        # 什么都没标 → 拒绝。宁可少一条记录，也不让来历不明的文字冒充聊天记录。
        return
    line = json.dumps(entry, ensure_ascii=False)
    try:
        with _LOCK:
            path = _file_for(state_dir, chat_key)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            _trim(path)
    except (OSError, TypeError, ValueError):
        pass


def _trim(path):
    """超过上限就保留后一半，避免长期运行把磁盘写满。"""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return
    lines = data.splitlines()
    if len(lines) <= MAX_LINES_PER_FILE:
        return
    keep = lines[-(MAX_LINES_PER_FILE // 2):]
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as handle:
            handle.write(b"\n".join(keep) + b"\n")
        os.replace(tmp, path)
    except OSError:
        pass


def read(state_dir, chat_key, limit=200):
    """读某个会话的尾部若干条。"""
    path = _file_for(state_dir, chat_key)
    rows = _tail_lines(path, limit)
    out = []
    for row in rows:
        try:
            out.append(json.loads(row))
        except ValueError:
            continue
    return out


def _tail_lines(path, limit):
    try:
        size = os.path.getsize(path)
    except OSError:
        return []
    start = max(0, size - TAIL_BYTES)
    try:
        with open(path, "rb") as handle:
            handle.seek(start)
            data = handle.read()
    except OSError:
        return []
    lines = data.splitlines()
    if start > 0 and lines:
        lines = lines[1:]  # 首行大概率被截断
    return [ln.decode("utf-8", "ignore") for ln in lines[-max(1, limit):]]


def index(state_dir):
    """扫描全部会话文件，给出会话清单。"""
    base = _dir(state_dir)
    items = []
    try:
        names = os.listdir(base)
    except OSError:
        return items
    for name in names:
        if not name.endswith(".jsonl"):
            continue
        path = os.path.join(base, name)
        rows = _tail_lines(path, 400)
        if not rows:
            continue
        first = last = None
        count = 0
        name_label = ""
        chat_type = "private"
        synthetic = 0
        for row in rows:
            try:
                rec = json.loads(row)
            except ValueError:
                continue
            count += 1
            if first is None:
                first = rec
            last = rec
            if rec.get("chat_name"):
                name_label = rec["chat_name"]
            if rec.get("chat_type"):
                chat_type = rec["chat_type"]
            if rec.get("synthetic"):
                synthetic += 1
        if last is None:
            continue
        items.append(
            {
                "key": last.get("key") or name[:-6],
                "name": name_label or (last.get("key") or name[:-6]),
                "chat_type": chat_type,
                "count": count,
                "last_ts": last.get("ts") or 0,
                "last_text": str(last.get("text") or "")[:80],
                "last_role": last.get("role") or "",
                # 测试/手写数据的占比，界面据此打「测试数据」标记。
                # 全部是手写 = 这个会话不是真实对话，别拿它当证据。
                "synthetic": synthetic,
            }
        )
    items.sort(key=lambda item: item.get("last_ts") or 0, reverse=True)
    return items
