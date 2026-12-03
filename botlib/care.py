"""情绪关怀：对方语音里持续低落时，主动说一句人话。

为什么不能只靠闲聊：一个人在群里抱怨"最近好累"时，bot 可能正在冷却、
或者压根没被 @，于是什么都没说。等他连着几条语音都是 SAD，再让 bot 找
个空档问一句，比对着关键词立刻贴上去自然得多。

四条约束（都是踩过的坑）：
  1. 只认语音里的情绪。文字里的"累死了"当口头禅太常见，语音里的低落更真。
  2. 要连续。单条 SAD 不触发；默认 2 条以上、且都在 30 分钟内。
  3. 每天最多一次，每个会话单独算。天天问候就成了骚扰。
  4. 不在深夜发。夜里两点的"你还好吗"只会让人更焦虑。

状态存 <state_dir>/care.json，只记日期和会话，不存聊天内容。
"""

from __future__ import annotations

import json
import os
import threading
import time

from . import night as night_mod

# 触发关怀的情绪。SAD 之外，ANGRY 也常是"需要有人接住"的信号。
CARING_EMOTIONS = ("SAD", "ANGRY", "FEARFUL")
# 默认连续几条低落才触发，避免单条误判。
DEFAULT_MIN_HITS = 2
# 只看最近这段时间内的语音，"上周难过"不该今天触发。
DEFAULT_WINDOW_SECONDS = 30 * 60
# 深夜不发。
QUIET_FROM, QUIET_TO = 0, 8


def should_care(cfg, history, now=None):
    """history: [(ts, emotion)] 按时间正序。返回 (bool, 命中条数)。"""
    if not cfg.get("care_mode"):
        return False, 0
    now = now if now is not None else time.time()
    hour = time.localtime(now).tm_hour
    if QUIET_FROM <= hour < QUIET_TO:
        return False, 0
    window = float(cfg.get("care_window_minutes") or 30) * 60
    need = int(cfg.get("care_min_hits") or DEFAULT_MIN_HITS)
    hits = [
        ts for ts, emotion in history
        if emotion in CARING_EMOTIONS and now - float(ts) <= window
    ]
    return len(hits) >= max(1, need), len(hits)


def build_prompt(hits, style="gentle"):
    """主动关心那一轮的指令。短、具体、不说教。"""
    tone = {
        "gentle": "轻一点，像朋友随口问一句，不要像心理咨询。",
        "playful": "可以稍微逗一下，但别拿对方的情绪开玩笑。",
        "direct": "直接问，不要绕。",
    }.get(style, "轻一点，像朋友随口问一句。")
    return "\n".join([
        "对方最近连着 %d 条语音听起来不太对劲。" % int(hits),
        "主动发一条，20 字以内，%s" % tone,
        "不要提「我注意到你的语音情绪」这种话，不要说教，不要堆「你还好吗」之外的套话。",
        "如果对方不想说，就别追问第二条。",
    ])


class CareBook:
    """每天每个会话最多关心一次。"""

    def __init__(self, state_dir):
        self.path = os.path.join(state_dir, "care.json")
        self._lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        try:
            directory = os.path.dirname(self.path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1)
                handle.write("\n")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def done_today(self, key, when=None):
        entry = self._load().get(str(key or "")) or {}
        return str(entry.get("date") or "") == night_mod.day_key(when)

    def mark(self, key, text, when=None):
        key = str(key or "")
        if not key:
            return
        with self._lock:
            data = self._load()
            data[key] = {
                "date": night_mod.day_key(when),
                "text": str(text or "")[:120],
                "updated": int(when if when is not None else time.time()),
            }
            self._save(data)

    def status(self):
        return self._load()
