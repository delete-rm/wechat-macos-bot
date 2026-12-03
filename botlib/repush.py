"""定时重发群规：隔几天自动把最新公告或新人指南再发一遍。

群越大，越常出现「公告置顶了但没人看」。手动每周重发一次又容易忘。
这里按群记日期，到点才发，发过当天不会重复；内容只取本地已有的
最新公告或新人指南，不调模型、不联网。

默认关闭。只有显式配置了群才工作，绝不群发到所有会话。
"""

from __future__ import annotations

import json
import os
import threading
import time

DEFAULT_DAYS = 7
KEEP_DAYS = 180


class RepushState:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("chats"), dict):
                return data
        except (OSError, ValueError):
            pass
        return {"chats": {}}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _prune(self):
        cutoff = time.time() - KEEP_DAYS * 86400
        chats = self.data.setdefault("chats", {})
        for key in list(chats):
            item = chats[key]
            if not isinstance(item, dict) or float(item.get("last") or 0) < cutoff:
                chats.pop(key, None)

    def last(self, chat_key):
        with self.lock:
            item = self.data.get("chats", {}).get(str(chat_key))
            return float(item.get("last") or 0) if item else 0.0

    def mark(self, chat_key, when=None):
        with self.lock:
            self._prune()
            self.data.setdefault("chats", {})[str(chat_key)[:200]] = {
                "last": float(time.time() if when is None else when),
            }
            self._save()

    def due(self, chat_key, *, days=DEFAULT_DAYS, now=None):
        now = time.time() if now is None else float(now)
        gap = max(1, int(days or DEFAULT_DAYS)) * 86400
        return now - self.last(chat_key) >= gap


def targets(raw):
    """解析配置里的群列表，只认 xxx@chatroom。"""
    items = []
    for part in str(raw or "").replace("，", ",").split(","):
        value = part.strip()
        if not value:
            continue
        if value.startswith("group:"):
            value = value.split(":", 1)[1].strip()
        if value.endswith("@chatroom"):
            items.append("group:" + value)
    return items


def due_now(now, hhmm, grace_minutes=180):
    """到点判定：过了时间但在宽限期内也算，避免 bot 重启错过。"""
    try:
        hour, minute = [int(x) for x in str(hhmm or "10:00").split(":")[:2]]
    except (TypeError, ValueError):
        hour, minute = 10, 0
    local = time.localtime(now)
    target = time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, hour, minute, 0, 0, 0, -1,
    ))
    delta = float(now) - target
    return -60 <= delta <= max(0, int(grace_minutes or 0)) * 60
