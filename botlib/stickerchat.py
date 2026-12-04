"""表情包对聊：只发表情时，用一个表情接住，而不是回一句干巴巴的「哈哈」。

为什么值得做：

  群里大量消息就是一张表情。以前这类消息要么被当噪声跳过，要么让模型
  写一句「哈哈哈哈」，两种都不像真人。真人这时最自然的反应是回一张
  同样情绪的表情。

实现边界（很重要，错一条就会变成烦人精）：

  - 默认关闭 `sticker_reply`，开了也只在「这一轮**只有**表情、没有文字」时触发；
  - 只回**已经学会的**表情（有 md5、能发原生表情），绝不临时下载一张来历不明的图；
  - 同一会话有冷却，且同一张表情不会被连续回敬；
  - 私聊里先看对方最近是不是在认真说话，是就交给模型。

任何一步拿不到东西都返回 None，调用方照常走模型，不会因为本模块挂掉。
"""

from __future__ import annotations

import re
import time

_TEXT_NOISE = re.compile(r"^[\s\[\]（）()、，,。.!！?？~～]+$")


def only_stickers(messages):
    """这一轮是不是「只有表情」。返回 [{key, name, path}] 或空列表。"""
    found = []
    for msg in messages or []:
        text = str(msg.get("text") or "")
        # 「[表情包]」「[表情包:xxx]」这类占位符去掉后还剩字，说明还说了话。
        stripped = re.sub(r"\[表情包?[:：]?[^\]]*\]", "", text)
        stripped = re.sub(r"\[表情\]", "", stripped).strip()
        if stripped and not _TEXT_NOISE.match(stripped):
            return []
        stickers = msg.get("stickers") or []
        if not stickers:
            return []
        found.extend(stickers)
    return found


def md5_of(key):
    """StickerBook 的 key 是 `md5:<32位>`；取不出来就返回空串。"""
    body = str(key or "")
    if body.startswith("md5:"):
        body = body[4:]
    body = body.strip().lower()
    if len(body) == 32 and all(ch in "0123456789abcdef" for ch in body):
        return body
    return ""


class ReplyState:
    """冷却 + 最近回敬过的表情。落盘不是必需的，重启后从空开始可以接受。"""

    def __init__(self, cooldown_seconds=600, clock=None):
        self.cooldown = max(0, int(cooldown_seconds))
        self.clock = clock or time.time
        self.last = {}
        self.recent = {}

    def allow(self, chat_key):
        now = self.clock()
        last = float(self.last.get(str(chat_key)) or 0)
        # 从没见过这个会话时 last=0；如果没有这一句，时钟从 0 开始的测试实例
        # 会永远处于冷却。真实时钟不受影响（time.time() 远大于冷却窗口）。
        if last <= 0:
            return True
        return now - last >= self.cooldown

    def mark(self, chat_key, md5=""):
        """记一次回应时间。拍一拍这类没有具体表情的回应不传 md5。"""
        self.last[str(chat_key)] = self.clock()
        if not md5:
            return
        ring = self.recent.setdefault(str(chat_key), [])
        ring.append(str(md5))
        del ring[:-5]

    def used_recently(self, chat_key, md5):
        return str(md5) in (self.recent.get(str(chat_key)) or [])


def pick(stickers, known, state, chat_key):
    """从这一轮的表情里挑一个可回敬的 md5。

    known(key) 返回该表情的词典条目或 None。优先回敬同一张（最能接住情绪），
    但它刚被用过就退而求其次，找同一个人这次发的另一张。
    """
    candidates = []
    for item in stickers or []:
        key = item.get("key") or ""
        md5 = md5_of(key)
        if not md5:
            continue
        if known is None or not known(key):
            continue
        candidates.append(md5)
    if not candidates:
        return ""
    for md5 in candidates:
        if not state.used_recently(chat_key, md5):
            return md5
    return ""
