"""重要消息雷达：从一堆聊天里挑出「值得你现在看」的几条。

为什么不是关键词告警：

  关键词告警只会命中你预先想到的词；真正要紧的消息常常没有那个词
  （「这个今天下班前能给我吗」没有「紧急」，但很急）。

这里用可解释的打分，而不是模型分类：

  - 被 @ / 私聊提问        +4
  - 明确的时间压力          +3
  - 钱、合同、截止、故障    +3
  - 疑问句                  +1
  - 带链接/文件/图片        +1
  - 深夜消息                +1（半夜发来的通常不是闲聊）

分数只用于排序，不用于替用户下结论。每条都带命中原因，界面能解释
「为什么这条排前面」。所有计算都在本地，零 token。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

URGENT = re.compile(
    r"(紧急|急|尽快|马上|立刻|今天|今晚|明早|明天|截止|deadline|DDL|"
    r"最后|来不及|抓紧|务必|必须|现在就要|尽快回复|在线等)",
    re.I,
)
MONEY = re.compile(r"(钱|付款|转账|报销|发票|合同|报价|尾款|定金|工资|退款|账单)")
RISK = re.compile(r"(故障|挂了|崩了|报错|事故|投诉|延期|违约|丢失|泄露|删库|掉线)")
QUESTION = re.compile(r"([？?]|吗|呢|能不能|可不可以|有没有|要不要|什么时候|怎么办)")
LINK = re.compile(r"https?://|www\.", re.I)
# 直接派活：「这个今天必须给我」「下班前发我」。
# 单靠「今天」会给「今天天气不错」加分，必须再看后面有没有落到自己头上的动作。
DIRECTED = re.compile(
    r"(?:必须|务必|尽快|今天|今晚|明天|明早|下班前|周末前|本周)"
    r".{0,8}?(?:给我|发我|交给我|给我看|回复我|回我|确认|处理|完成|搞定|改一下|看一下)"
)


def score(text, *, is_at=False, is_private=False, ts=None, has_media=False):
    """给一条消息打分。返回 (score, reasons)。"""
    body = str(text or "")
    if not body.strip():
        return 0, []
    points = 0
    reasons = []
    if is_at:
        points += 4
        reasons.append("被点名")
    elif is_private:
        points += 2
        reasons.append("私聊")
    if URGENT.search(body):
        points += 3
        reasons.append("时间压力")
    if MONEY.search(body):
        points += 3
        reasons.append("钱/合同")
    if RISK.search(body):
        points += 2
        reasons.append("风险")
    if DIRECTED.search(body):
        points += 2
        reasons.append("被指派")
    if QUESTION.search(body):
        points += 1
        reasons.append("在提问")
    if LINK.search(body):
        points += 1
        reasons.append("带链接")
    if has_media:
        points += 1
        reasons.append("带附件")
    if ts:
        hour = time.localtime(float(ts)).tm_hour
        if hour < 7 or hour >= 23:
            points += 1
            reasons.append("深夜")
    return points, reasons


def collect(store, *, since, until=None, min_score=4, limit=50):
    """从档案里取这段时间内分数够高的消息，按分数和时间排序。

    同一个人在同一会话连发多条时只保留分数最高的一条，避免刷屏。
    """
    rows = store.events_since(since, until=until, limit=8000, max_chars=240)
    picked = []
    best = {}
    for item in rows:
        if item.get("role") == "bot":
            continue
        text = str(item.get("text") or "")
        if not text or text.startswith("["):
            continue
        is_group = str(item.get("chat_key") or "").startswith("group:")
        points, reasons = score(
            text,
            is_private=not is_group,
            ts=item.get("ts"),
            has_media=bool(item.get("has_image")),
        )
        if points < min_score:
            continue
        entry = {
            "id": item.get("id"),
            "chat_key": item.get("chat_key"),
            "chat_name": item.get("chat_name") or item.get("chat_key"),
            "sender": item.get("sender") or "某人",
            "text": text[:160],
            "ts": item.get("ts") or 0,
            "when": item.get("when") or "",
            "score": points,
            "reasons": reasons,
            "has_image": bool(item.get("has_image")),
        }
        dedupe = (entry["chat_key"], entry["sender"])
        if dedupe not in best or points > best[dedupe]["score"]:
            best[dedupe] = entry
    picked = list(best.values())
    picked.sort(key=lambda row: (row["score"], row["ts"]), reverse=True)
    return picked[: max(1, int(limit or 50))]


def digest_text(items, *, title="重要消息"):
    """把雷达结果压成一条给管理员看的通知。"""
    if not items:
        return ""
    lines = [f"{title}（{len(items)} 条）"]
    for item in items[:8]:
        flags = "/".join(item.get("reasons") or [])
        lines.append(
            f"- {item.get('when', '')} {item.get('chat_name', '')} "
            f"{item.get('sender', '')}：{item.get('text', '')}"
            + (f"（{flags}）" if flags else "")
        )
    return "\n".join(lines)


class RadarState:
    """记录已经推送过的事件 id，避免同一件事反复提醒。"""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {"seen": [], "last_push": 0}
        if not isinstance(data, dict):
            return {"seen": [], "last_push": 0}
        data.setdefault("seen", [])
        data.setdefault("last_push", 0)
        return data

    def _save(self, data):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
            handle.write("\n")
        os.replace(tmp, self.path)

    def unseen(self, items):
        with self._lock:
            seen = set(str(x) for x in self._load().get("seen") or [])
        return [item for item in items if str(item.get("id")) not in seen]

    def mark(self, items):
        with self._lock:
            data = self._load()
            seen = [str(x) for x in data.get("seen") or []]
            for item in items:
                value = str(item.get("id"))
                if value not in seen:
                    seen.append(value)
            # 只留最近 2000 个，文件不会无限长。
            data["seen"] = seen[-2000:]
            data["last_push"] = time.time()
            self._save(data)

    def clear(self):
        with self._lock:
            self._save({"seen": [], "last_push": 0})

