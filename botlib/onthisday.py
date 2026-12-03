"""去年今天：把这个群往年同一天说过的话翻出来。

为什么值得做：

  聊天记录越积越多，但没人会主动往前翻。真正有情绪价值的时刻，往往是
  「去年今天大家在聊什么」——那时候还在的人、当时定的计划、说过的玩笑。
  这是纯本地档案能做出、而通用模型做不到的事。

实现上刻意简单：

  - 只看同一个会话（不跨群拼凑，避免把别人的私事带到这个群）；
  - 按本地日历匹配「月-日」，跨年；
  - 每年最多取几条，优先有信息量的长句，过滤纯表情/占位；
  - 不调模型，原话直出，附上说话人和年份。
"""

from __future__ import annotations

import time

MAX_PER_YEAR = 4
MAX_YEARS = 3
MIN_CHARS = 6
MAX_CHARS = 120


def _interesting(text):
    body = str(text or "").strip()
    if len(body) < MIN_CHARS:
        return False
    if body.startswith("[") and body.endswith("]"):
        return False
    if body in ("哈哈哈", "哈哈", "笑死", "6", "好", "收到", "嗯", "在"):
        return False
    return True


def collect(store, *, chat_key, now=None, years=MAX_YEARS, per_year=MAX_PER_YEAR):
    """返回 [{'year', 'label', 'items': [...]}]，最近的年份在前。"""
    if not chat_key:
        return []
    now = time.time() if now is None else float(now)
    local = time.localtime(now)
    month, day = local.tm_mon, local.tm_mday
    result = []
    for back in range(1, max(1, int(years or MAX_YEARS)) + 1):
        try:
            # 用当天 00:00 和次日 00:00 卡边界，而不是「中午 ±12 小时」：
            # 后者在夏令时或跨月时会把相邻日期算进来。
            start = time.mktime((
                local.tm_year - back, month, day, 0, 0, 0, 0, 0, -1,
            ))
            if month == 12 and day == 31:
                end = time.mktime((
                    local.tm_year - back + 1, 1, 1, 0, 0, 0, 0, 0, -1,
                ))
            else:
                end = time.mktime((
                    local.tm_year - back, month, day + 1, 0, 0, 0, 0, 0, -1,
                ))
        except (OverflowError, ValueError):
            continue
        if end <= start:
            continue
        rows = store.events_since(
            start, until=end, chat_key=chat_key, limit=800, max_chars=MAX_CHARS
        )
        picked = []
        for row in rows:
            if row.get("role") == "bot":
                continue
            text = str(row.get("text") or "").strip()
            if not _interesting(text):
                continue
            picked.append({
                "sender": str(row.get("sender") or "某人"),
                "text": text[:MAX_CHARS],
                "when": time.strftime(
                    "%H:%M", time.localtime(float(row.get("ts") or start))
                ),
            })
        if not picked:
            continue
        # 均匀取样而不是只取最后几条：一整天里早晚各一句更像"那天的样子"。
        if len(picked) > per_year:
            step = len(picked) / float(per_year)
            picked = [picked[int(index * step)] for index in range(per_year)]
        result.append({
            "year": local.tm_year - back,
            "label": f"{month} 月 {day} 日",
            "items": picked,
        })
    return result


def render(data):
    if not data:
        return ""
    lines = [f"📅 往年今天（{data[0]['label']}）"]
    for block in data:
        lines.append("")
        lines.append(f"{block['year']} 年：")
        for item in block["items"]:
            lines.append(f"- {item['sender']}：{item['text']}")
    lines.append("")
    lines.append("（来自本地档案，没联网、没调模型。）")
    return "\n".join(lines)
