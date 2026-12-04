"""会话窗口：一段聊天 = 一个窗口。

借鉴 dsh-wechatbot 的核心取舍：

  一个窗口 = 一段上下文  同一窗口内的群聊记录互相可见，不再只记"这个人跟我说了什么"
  静默即归档           静默超过 archive_after 就总结进 MEMORY.md，然后丢掉上下文
  行数上限              窗口再长也有上限，超了从最老的开始丢

和你原来的 `history[uid]` 相比，关键差别是**群聊上下文**：群里 A 说了话、B 接着
说到同一件事，模型两边都看得到；而按 uid 存历史时它只看得见"当前说话人"那一条线。
"""

from __future__ import annotations

import re
import time

# 被窗口上限挤出去的行不再直接丢掉，而是压成一小段「更早的对话」。
# 群里常见：聊了半小时，最早定下的「那就周五发版」被挤出窗口，之后模型
# 一直在猜时间。压缩只保留有信息量的行，成本是每轮多几十到一百多字。
_SUBSTANCE = re.compile(
    r"\d{2,}|[?？]|(?:定|改|发版|截止|上线|金额|价格|地址|时间|周[一二三四五六日天]|"
    r"明天|后天|下周|今天|决定|确认|结论|必须|不要|记得)"
)
_MAX_EARLIER_LINES = 60
_MAX_EARLIER_CHARS = 900


def condense(lines, max_chars=_MAX_EARLIER_CHARS, per_line=80):
    """把被挤出的历史压成几行。纯本地、不调模型，取不到就返回空串。"""
    picked = []
    for line in lines or []:
        text = " ".join(str(line.get("text") or "").split())
        if not text or text.startswith("["):
            continue
        if len(text) < 6 and not _SUBSTANCE.search(text):
            continue
        if not _SUBSTANCE.search(text):
            continue
        who = str(line.get("name") or "")
        body = text[:per_line] + ("…" if len(text) > per_line else "")
        picked.append(f"{who}：{body}" if who else body)
    if not picked:
        return ""
    text = "\n".join(picked)
    if len(text) > max_chars:
        text = text[-max_chars:]
        text = text[text.find("\n") + 1:] if "\n" in text else text
    return text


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
        "earlier",
        "earlier_line_count",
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
        # 被上限挤出去的原始行。只留最近一批，够压缩出「更早的对话」即可。
        self.earlier = []
        self.earlier_line_count = 0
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
            removed = self.lines[:dropped]
            self.earlier.extend(removed)
            self.earlier_line_count += len(removed)
            del self.earlier[:-_MAX_EARLIER_LINES]
            self.lines = self.lines[dropped:]
            self.incoming = max(0, self.incoming - dropped)

    def earlier_text(self, max_chars=_MAX_EARLIER_CHARS):
        """窗口外的历史摘要。没有可压缩内容时返回空串。"""
        return condense(self.earlier, max_chars=max_chars)

    def idle_seconds(self, now=None):
        return (now if now is not None else self._clock()) - self.last_activity_at

    def recent_reply(self, text, *, within=3, threshold=0.86):
        """刚说过的内容不要再说一遍。

        群里常见：同一句话被两个人先后 @，或者模型对追问复读了上一轮。
        比较时去掉空白和标点，用二元组重合度；阈值刻意偏高——
        宁可偶尔重复，也不要把「明天见」和「明天几点」判成同一句。
        """
        import re as _re

        def norm(value):
            body = _re.sub(r"[\s，,。.！!？?、；;：:~～…]+", "", str(value or ""))
            if len(body) < 2:
                return body, set()
            return body, {body[i:i + 2] for i in range(len(body) - 1)}

        target_text, target = norm(text)
        if not target:
            return False
        for previous in self.replies[-max(1, int(within or 3)):]:
            other_text, other = norm(previous)
            if not other:
                continue
            overlap = len(target & other) / float(min(len(target), len(other)))
            # 短句里一个「好的」就能占满重合度，必须要求几乎等长，
            # 否则「好的」会把「好的谢谢」判成重复。
            if overlap >= threshold:
                if min(len(target_text), len(other_text)) < 8:
                    if target_text != other_text:
                        continue
                return True
        return False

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
