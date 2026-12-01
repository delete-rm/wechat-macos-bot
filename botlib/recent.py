"""近期消息记录：撤回时要靠它回查"刚才是哪句话"。

和会话窗口的区别：

  窗口    按群/人聚合，用于拼上下文，有归档生命周期
  本记录  按时间平铺，只保留最近 N 条，专门回答"这条撤回撤的是哪句"

之所以要单独存：撤回事件到达时，被撤回的那句话可能还没进任何窗口（还在合并
等待期），或者已经进了窗口但窗口被归档清掉了。
"""

from __future__ import annotations

import threading
import time

from .timeutil import to_seconds


class RecentLog:
    def __init__(self, limit=500, ttl_seconds=900, clock=None):
        self.limit = int(limit)
        self.ttl = float(ttl_seconds)
        self._clock = clock or time.time
        self._items = []
        self._lock = threading.Lock()

    def record(self, *, chat_key, sender, text, message_id="", ts=None):
        entry = {
            "chat_key": chat_key,
            "sender": sender,
            "text": text,
            "message_id": str(message_id or ""),
            "newmsgid": str(message_id or ""),
            # 事件给的是毫秒，这里统一成秒；否则 TTL 比较和撤回窗口都会算错。
            "ts": to_seconds(ts, default=self._clock()),
            "answered": False,
        }
        with self._lock:
            self._items.append(entry)
            self._trim()
        return entry

    def mark_answered(self, chat_key, upto=None):
        """把这轮已回复的消息标掉，撤回时优先找没回应的。"""
        with self._lock:
            for item in self._items:
                if item["chat_key"] != chat_key:
                    continue
                if upto is None or item["ts"] <= upto:
                    item["answered"] = True

    def for_chat(self, chat_key):
        now = self._clock()
        with self._lock:
            return [
                dict(item)
                for item in self._items
                if item["chat_key"] == chat_key and (now - item["ts"]) <= self.ttl
            ]

    def all(self):
        now = self._clock()
        with self._lock:
            return [dict(i) for i in self._items if (now - i["ts"]) <= self.ttl]

    def _trim(self):
        now = self._clock()
        self._items = [i for i in self._items if (now - i["ts"]) <= self.ttl]
        if len(self._items) > self.limit:
            self._items = self._items[-self.limit:]
