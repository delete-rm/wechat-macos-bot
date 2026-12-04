"""微信内的管理命令：不用打开管理界面，直接对 bot 说人话。

只接受**管理员私聊**发来的命令，避免群里任何人一句「闭嘴」就把 bot 关掉。

支持：

  安静 2 小时 / 静音 30 分钟 / 闭嘴      → 暂停群聊主动接话
  恢复 / 解除静音 / 可以说话了            → 立刻恢复
  状态                                    → 报当前静音和队列情况

静音只挡「群聊里非 @ 的主动接话」；被 @ 和私聊始终可用——真有急事
还是能找到人，而不是彻底失联。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

MUTE = re.compile(
    r"(?:安静|静音|闭嘴|别说话|先别说|消停)\s*"
    r"(?:(\d+)\s*(秒|分钟|分|小时|时|天))?"
)
UNMUTE = re.compile(r"(?:恢复|解除静音|可以说话|出来吧|说话吧|解除安静)")
STATUS = re.compile(r"^(?:状态|现在怎么样|运行状态|bot ?状态)[?？]?$")
CHECK = re.compile(r"^(?:体检|自检|检查配置|配置检查|诊断|doctor)[?？]?$")
# 用量查询：管理员想知道「今天花了多少」时不用去翻账单。
USAGE = re.compile(
    r"^(?:用量|花费|花了多少|今天花(?:了)?多少|token ?用量|额度|还剩多少额度)[?？]?$"
)
# 微信里直接改预算，出门在外也能给刷屏群踩刹车。
BUDGET = re.compile(
    r"^(?:预算|每日预算|每天预算|额度上限)\s*(?:改成|设为|设成|设置为|调成)?\s*"
    r"(\d+(?:\.\d{1,2})?)?\s*(?:元|块)?[?？]?$"
)
HELP = re.compile(r"^(?:帮助|help|菜单|功能|怎么用|能干什么|你会什么)[?？]?$", re.I)

UNITS = {"秒": 1, "分钟": 60, "分": 60, "小时": 3600, "时": 3600, "天": 86400}
DEFAULT_SECONDS = 3600


def parse(text):
    """返回 {action, seconds} 或 None。"""
    body = str(text or "").strip()
    if not body or len(body) > 40:
        return None
    if STATUS.match(body):
        return {"action": "status", "seconds": 0}
    if CHECK.match(body):
        return {"action": "check", "seconds": 0}
    if USAGE.match(body):
        return {"action": "usage", "seconds": 0}
    if HELP.match(body):
        return {"action": "help", "seconds": 0}
    match = BUDGET.match(body)
    if match:
        raw = match.group(1)
        return {
            "action": "budget",
            "amount": float(raw) if raw else None,
            "seconds": 0,
        }
    # 「我先恢复一下状态」是在说别的事；恢复命令要短，且不能带「状态」。
    if UNMUTE.search(body) and len(body) <= 12 and "状态" not in body:
        return {"action": "unmute", "seconds": 0}
    match = MUTE.search(body)
    if not match:
        return None
    # 「今天好安静」是在描述状态，不是在命令 bot。命令要足够短，
    # 而且「安静/静音/闭嘴」最好在句首或以「先/去/快」开头。
    before = body[: match.start()]
    if len(before) > 2 or (before and not re.match(r"^(?:先|去|快|给我|现在)", before)):
        return None
    amount = int(match.group(1) or 0)
    unit = match.group(2) or "小时"
    seconds = (amount * UNITS.get(unit, 3600)) if amount else DEFAULT_SECONDS
    return {"action": "mute", "seconds": max(60, min(30 * 86400, seconds))}


def human(seconds):
    seconds = int(seconds or 0)
    if seconds >= 86400:
        return f"{seconds // 86400} 天"
    if seconds >= 3600:
        return f"{seconds // 3600} 小时"
    return f"{max(1, seconds // 60)} 分钟"


class MuteBook:
    """全局静音 + 单群静音，落盘到 state_dir。"""

    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                raise ValueError
        except (OSError, ValueError):
            data = {}
        return {
            "global_until": float(data.get("global_until") or 0),
            "chats": {
                str(key): float(value)
                for key, value in (data.get("chats") or {}).items()
            },
        }

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
        temp = self.path + ".tmp"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, indent=2)
            os.replace(temp, self.path)
        except OSError:
            pass

    def mute(self, seconds, chat_key="", now=None):
        now = time.time() if now is None else float(now)
        until = now + max(60, int(seconds or 0))
        with self.lock:
            if chat_key:
                self.data["chats"][str(chat_key)] = until
            else:
                self.data["global_until"] = until
            # 顺手清掉已经过期的单群记录。
            self.data["chats"] = {
                key: value for key, value in self.data["chats"].items()
                if value > now
            }
            self._save()
        return until

    def unmute(self, chat_key=""):
        with self.lock:
            if chat_key:
                self.data["chats"].pop(str(chat_key), None)
            else:
                self.data["global_until"] = 0
                self.data["chats"] = {}
            self._save()
        return True

    def muted(self, chat_key="", now=None):
        """返回 (是否静音, 剩余秒数)。"""
        now = time.time() if now is None else float(now)
        with self.lock:
            until = max(
                float(self.data.get("global_until") or 0),
                float(self.data["chats"].get(str(chat_key)) or 0),
            )
            return (until > now, max(0, int(until - now)))
