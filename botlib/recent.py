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

    def record(self, *, chat_key, sender, text, message_id="", ts=None, media=None):
        entry = {
            "chat_key": chat_key,
            "sender": sender,
            "text": text,
            "message_id": str(message_id or ""),
            "newmsgid": str(message_id or ""),
            # 事件给的是毫秒，这里统一成秒；否则 TTL 比较和撤回窗口都会算错。
            "ts": to_seconds(ts, default=self._clock()),
            "answered": False,
            # 媒体本地路径：撤回时原图会被微信清掉，只能靠这里留的引用
            # 在撤回瞬间复制进长期档案。
            "media": [str(item) for item in (media or []) if str(item or "").strip()],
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

    def media_for(self, chat_key, message_id):
        """取某条消息落过的媒体路径（撤回时用来抢救原图）。"""
        wanted = str(message_id or "")
        if not wanted:
            return []
        with self._lock:
            for item in reversed(self._items):
                if item["chat_key"] != chat_key:
                    continue
                if str(item.get("message_id") or "") == wanted:
                    return list(item.get("media") or [])
        return []

    def add_media(self, chat_key, message_id, paths):
        """补登记后来才解析出来的本地图片路径（撤回时抢救用）。"""
        wanted = str(message_id or "")
        saved = [str(p) for p in (paths or []) if str(p or "").strip()]
        if not wanted or not saved:
            return 0
        count = 0
        with self._lock:
            for item in reversed(self._items):
                if item["chat_key"] != chat_key:
                    continue
                if str(item.get("message_id") or "") != wanted:
                    continue
                bucket = item.setdefault("media", [])
                for path in saved:
                    if path not in bucket:
                        bucket.append(path)
                        count += 1
                break
        return count

    def _trim(self):
        now = self._clock()
        self._items = [i for i in self._items if (now - i["ts"]) <= self.ttl]
        if len(self._items) > self.limit:
            self._items = self._items[-self.limit:]
