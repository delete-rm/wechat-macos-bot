"""跨来源去重。

同一条消息可能被重发两次（重连、多帧、通知与读屏各来一份），所以用两种身份：

  平台 id    强身份，TTL 长。onebot 缺 id 时会退化成 "0"，此时不可用。
  内容指纹   弱身份，TTL 短。只用来兜住"同一句话刚刚已经处理过"。

两者 TTL 不同是关键：群聊里「哈哈」两小时后再说一次是很正常的事，用长 TTL
的内容指纹会把它当成重复吞掉。
"""

from __future__ import annotations

import hashlib
import re
import time

_BLANK = re.compile(r"[\s\u3000]+")


def content_fingerprint(sender, text):
    normalized = _BLANK.sub("", str(text or ""))
    return hashlib.md5(f"{sender or ''}::{normalized}".encode("utf-8")).hexdigest()


class SeenSet:
    def __init__(self, ttl_seconds=7200.0, content_ttl_seconds=90.0, max_entries=4000, clock=None):
        self._ttl = float(ttl_seconds)
        self._content_ttl = float(content_ttl_seconds)
        self._max_entries = int(max_entries)
        self._clock = clock or time.time
        self._expiry = {}
        self._last_prune = 0.0

    def is_duplicate(self, message_id, sender, text):
        now = self._clock()
        self._maybe_prune(now)
        key = self._id_key(message_id)
        if key and self._alive(key, now):
            return True
        if str(text or "").strip():
            return self._alive(self._content_key(sender, text), now)
        return False

    def claim(self, message_id, sender, text):
        """登记并返回 True（新消息）；已见过则返回 False。"""
        if self.is_duplicate(message_id, sender, text):
            return False
        now = self._clock()
        key = self._id_key(message_id)
        if key:
            self._expiry[key] = now + self._ttl
        if str(text or "").strip():
            self._expiry[self._content_key(sender, text)] = now + self._content_ttl
        return True

    def _id_key(self, message_id):
        value = str(message_id or "").strip()
        return f"id:{value}" if value and value != "0" else ""

    def _content_key(self, sender, text):
        return "c:" + content_fingerprint(sender, text)

    def _alive(self, key, now):
        expiry = self._expiry.get(key)
        if expiry is None:
            return False
        if expiry <= now:
            self._expiry.pop(key, None)
            return False
        return True

    def _maybe_prune(self, now):
        if now - self._last_prune < 30:
            return
        self._last_prune = now
        for key in [k for k, expiry in self._expiry.items() if expiry <= now]:
            self._expiry.pop(key, None)
        overflow = len(self._expiry) - self._max_entries
        if overflow > 0:
            for key in list(self._expiry)[:overflow]:
                self._expiry.pop(key, None)
