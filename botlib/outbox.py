"""发不出去的回复先存着，等发送通道恢复再补发。

为什么需要它：R3 发送要一个真实的 `newsendmsg` 闭包当模板（seed）。
这个句柄是**堆指针**，微信每重启一次就失效，而它只能靠"机主自己手动发一条消息"
被动捕获。所以刚重启完、还没人手动发消息的那段时间，bot 所有回复都会拿到
`not-ready`（消息压根没进队列）。

旧行为是直接丢掉这条回复：模型白算一轮，对方永远收不到，日志里只留一行
`[out] 未发出`。对聊天来说这就是"突然不回话了"，而且下一轮模型还会因为
没记进上下文，把同一句话重新组织一遍。

这里把这种**确定没发**的回复放进 outbox，由后台线程在通道恢复后按顺序补发。
注意只收 `not-ready`：`unconfirmed` 可能真的发出去了，重发会刷屏，绝不能进队列。
"""

from __future__ import annotations

import threading
import time


class Outbox:
    def __init__(self, ttl_seconds=600, max_items=20, clock=None):
        self.ttl = float(ttl_seconds)
        self.max_items = int(max_items)
        self._clock = clock or time.time
        self._items = []
        self._lock = threading.Lock()
        self._flushing = False
        self._thread = None

    def __len__(self):
        with self._lock:
            return len(self._items)

    def push(self, target, text, at_list=None, chat_type="private"):
        """排一条待补发的回复。同目标同文本不重复入队。"""
        text = str(text or "").strip()
        if not text:
            return False
        item = {
            "target": target,
            "text": text,
            "at": [x for x in (at_list or []) if x],
            "chat_type": chat_type,
            "at_time": self._clock(),
        }
        with self._lock:
            for existing in self._items:
                if existing["target"] == target and existing["text"] == text:
                    return False
            # 只保留最新的 N 条：通道一直不恢复时，堆几百条过期回复没意义，
            # 补发时一股脑吐出去反而像刷屏。
            self._items.append(item)
            if len(self._items) > self.max_items:
                # 最老的先丢：通道长期不恢复时，旧回复补发出去也已经过时了。
                self._items = self._items[-self.max_items:]
        return True

    def expire(self):
        """丢掉超时的条目，返回被丢掉的条数。"""
        now = self._clock()
        with self._lock:
            keep = [item for item in self._items if now - item["at_time"] <= self.ttl]
            dropped = len(self._items) - len(keep)
            self._items = keep
        return dropped

    def peek(self):
        with self._lock:
            return [dict(item) for item in self._items]

    def drain(self):
        """取走全部条目（补发时按顺序逐条重试）。"""
        with self._lock:
            items = self._items
            self._items = []
        return items

    def requeue(self, items):
        """补发中途失败：把没发出去的放回队首，保持原顺序。"""
        if not items:
            return
        with self._lock:
            self._items = list(items) + self._items
            if len(self._items) > self.max_items:
                self._items = self._items[-self.max_items:]

    @property
    def flushing(self):
        return self._flushing

    def begin_flush(self):
        with self._lock:
            if self._flushing:
                return False
            self._flushing = True
            return True

    def end_flush(self):
        with self._lock:
            self._flushing = False

    def status(self):
        items = self.peek()
        return {
            "count": len(items),
            "oldest_seconds": int(self._clock() - items[0]["at_time"]) if items else 0,
            "items": [
                {
                    "target": item["target"],
                    "text": item["text"][:80],
                    "age_seconds": int(self._clock() - item["at_time"]),
                }
                for item in items[:10]
            ],
        }
