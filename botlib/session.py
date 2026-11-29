"""会话窗口：一段聊天 = 一个窗口。

借鉴 dsh-wechatbot 的核心取舍：

  一个窗口 = 一段上下文  同一窗口内的群聊记录互相可见，不再只记"这个人跟我说了什么"
  静默即归档           静默超过 archive_after 就总结进 MEMORY.md，然后丢掉上下文
  行数上限              窗口再长也有上限，超了从最老的开始丢

和你原来的 `history[uid]` 相比，关键差别是**群聊上下文**：群里 A 说了话、B 接着
说到同一件事，模型两边都看得到；而按 uid 存历史时它只看得见"当前说话人"那一条线。
"""

from __future__ import annotations

import time


def window_key(chat_type, group_id, user_id, bot_wxid=""):
    if chat_type == "group" and group_id:
        return f"group:{group_id}"
    return f"user:{user_id}"


class Window:
    __slots__ = (
        "key",
        "chat_type",
        "group_id",
        "group_name",
        "opened_at",
        "last_activity_at",
        "lines",
        "replies",
        "incoming",
        "summarized",
        "_clock",
    )

    def __init__(self, key, chat_type, group_id="", group_name="", clock=None):
        self._clock = clock or time.time
        now = self._clock()
        self.key = key
        self.chat_type = chat_type
        self.group_id = group_id
        self.group_name = group_name or group_id
        self.opened_at = now
        self.last_activity_at = now
        self.lines = []
        self.replies = []
        self.incoming = 0
        self.summarized = False

    def add_incoming(self, sender, text, max_lines=16, sender_id=""):
        text = str(text or "").strip()
        if not text:
            return
        # sender_id 留着给"了解一个人"用：群里要按 wxid 拆开记，
        # 昵称会改、也可能重名，只有 wxid 稳定。
        self.lines.append({
            "role": "user",
            "name": sender or "群友",
            "text": text,
            "sender_id": str(sender_id or ""),
            # 晚安定时要判断"最近一小时有没有人在难受"，得知道每行什么时候来的。
            "ts": self._clock(),
        })
        self.incoming += 1
        self.last_activity_at = self._clock()
        self._trim(max_lines)

    def senders(self):
        """窗口里出现过的人：[(wxid, 昵称)]，按第一次出现的顺序。"""
        seen, out = set(), []
        for line in self.lines:
            if line.get("role") != "user":
                continue
            sid = str(line.get("sender_id") or "")
            token = sid or line.get("name") or ""
            if not token or token in seen:
                continue
            seen.add(token)
            out.append((sid, line.get("name") or ""))
        return out

    def add_reply(self, text):
        text = str(text or "").strip()
        if not text:
            return
        self.lines.append({"role": "assistant", "name": "我", "text": text})
        self.replies.append(text)
        self.last_activity_at = self._clock()

    def _trim(self, max_lines):
        if max_lines and len(self.lines) > max_lines:
            dropped = len(self.lines) - max_lines
            self.lines = self.lines[dropped:]
            self.incoming = max(0, self.incoming - dropped)

    def idle_seconds(self, now=None):
        return (now if now is not None else self._clock()) - self.last_activity_at

    def participants(self):
        names = []
        for line in self.lines:
            if line["role"] == "user" and line["name"] not in names:
                names.append(line["name"])
        return names


class SessionStore:
    """按窗口管理上下文。一个群/一个人同一时间只有一个活动窗口。"""

    def __init__(self, reuse_window_seconds=180, archive_after_seconds=300, max_lines=16, clock=None):
        self.reuse_window_seconds = float(reuse_window_seconds)
        self.archive_after_seconds = float(archive_after_seconds)
        self.max_lines = int(max_lines)
        self._clock = clock or time.time
        self._windows = {}

    def open_window(self, *, chat_type, group_id, user_id, group_name="", bot_wxid=""):
        """拿到可以继续的窗口；静默太久就换一个新的。"""
        key = window_key(chat_type, group_id, user_id, bot_wxid)
        window = self._windows.get(key)
        now = self._clock()
        if window is not None:
            if window.idle_seconds(now) <= self.reuse_window_seconds:
                if group_name:
                    window.group_name = group_name
                return window
            # 静默超过复用窗口：旧窗口交给归档流程，这里换新的。
            self._windows.pop(key, None)
        fresh = Window(
            key, chat_type, group_id=group_id, group_name=group_name, clock=self._clock
        )
        self._windows[key] = fresh
        return fresh

    def get(self, key):
        return self._windows.get(key)

    def all(self):
        return list(self._windows.values())

    def due_for_archive(self, now=None):
        now = now or self._clock()
        return [w for w in self._windows.values() if w.idle_seconds(now) >= self.archive_after_seconds]

    def close(self, key):
        return self._windows.pop(key, None)

    def status(self):
        now = self._clock()
        return [
            {
                "key": w.key,
                "name": w.group_name,
                "lines": len(w.lines),
                "incoming": w.incoming,
                "replies": len(w.replies),
                "idle_seconds": round(w.idle_seconds(now)),
            }
            for w in self._windows.values()
        ]


def summarize_window(window):
    """把窗口压成一条记忆。不调用模型：明细已在 transcript，记忆只要"感觉"。"""
    parts = [f"聊了 {window.incoming} 条消息"]
    participants = window.participants()
    if participants:
        shown = "、".join(participants[:4])
        parts.append(f"参与者：{shown}")
    topics = []
    for line in window.lines:
        if line["role"] != "user":
            continue
        text = " ".join(line["text"].split())
        if text and text not in topics:
            topics.append(text[:60])
        if len(topics) >= 3:
            break
    if topics:
        parts.append("提到：" + "；".join(topics))
    if window.replies:
        shown = " / ".join(window.replies[-3:])
        parts.append(f"我说过：{shown[:120]}")
    else:
        parts.append("我没有插话")
    return "，".join(parts) + "。"
