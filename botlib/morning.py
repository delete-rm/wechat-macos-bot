"""晨间简报：把夜里错过的消息压成一份「醒来先看这个」。

它跟日报的区别：

  日报（digest）  固定 22:30，总结**今天**聊了什么，给入睡前看。
  晨报（morning） 早上固定时间，总结**你睡着之后**发生了什么，给醒来后看。

两条刻意约束：

  1. 只算「夜间窗口」：默认从昨晚 23:00 到你设置的发送时间。白天的事
     昨天的日报已经说过了，再讲一遍是重复。
  2. 先列事实，再让模型写。统计部分（几个群、多少条、谁在说话、
     有没有需要你回应的）永远存在，模型失败也照样能发。
"""

from __future__ import annotations

import time

from . import radar as radar_mod

MAX_CHATS = 8
MAX_LINES_PER_CHAT = 40


def window(now=None, start_hour=23):
    """夜间窗口：昨天 start_hour 点到 now。"""
    now = time.time() if now is None else float(now)
    local = time.localtime(now)
    today_start = time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
    ))
    start = today_start - (24 - int(start_hour)) * 3600
    if start > now:
        start -= 86400
    return start, now


def collect(store, *, now=None, start_hour=23, limit=MAX_LINES_PER_CHAT):
    """取夜间消息，按会话分组，并附带雷达高分项。"""
    start, end = window(now, start_hour)
    rows = store.events_since(start, until=end, limit=5000, max_chars=200)
    groups = {}
    for item in rows:
        if item.get("role") == "bot":
            continue
        key = str(item.get("chat_key") or "")
        bucket = groups.setdefault(key, {
            "key": key,
            "name": item.get("chat_name") or key,
            "is_group": key.startswith("group:"),
            "count": 0,
            "people": {},
            "lines": [],
            "last_ts": 0,
        })
        bucket["count"] += 1
        who = str(item.get("sender") or "某人")
        bucket["people"][who] = bucket["people"].get(who, 0) + 1
        bucket["last_ts"] = max(bucket["last_ts"], float(item.get("ts") or 0))
        if len(bucket["lines"]) < limit:
            bucket["lines"].append({
                "who": who,
                "text": str(item.get("text") or "")[:200],
                "ts": float(item.get("ts") or 0),
            })
    result = []
    total = 0
    for bucket in groups.values():
        total += bucket["count"]
        bucket["people"] = sorted(
            ({"name": name, "count": count} for name, count in bucket["people"].items()),
            key=lambda row: row["count"], reverse=True,
        )[:5]
        bucket["lines"].sort(key=lambda line: line["ts"])
        result.append(bucket)
    result.sort(key=lambda bucket: bucket["count"], reverse=True)
    important = radar_mod.collect(store, since=start, until=end, min_score=4, limit=12)
    return {
        "start": start,
        "end": end,
        "chats": result[:MAX_CHATS],
        "total": total,
        "important": important,
    }


def build_prompt(data):
    """给模型写晨报的指令。要求短、按会话、先说要划重点的。"""
    lines = [
        "下面是用户睡着以后收到的消息。写一份醒来后看的晨报：",
        "- 第一段用一句话说清「昨晚有没有要紧事」；",
        "- 按会话各写一两句，谁在推进什么、有没有需要用户回应的；",
        "- 单独列出「可能需要你回复的」，没有就写「无」；",
        "- 不编造，不逐条复述，总长度不超过 350 字。",
        "",
    ]
    for bucket in data.get("chats") or []:
        lines.append(f"## {bucket['name']}（{bucket['count']} 条）")
        for line in bucket["lines"][:30]:
            lines.append(f"{line['who']}：{line['text']}")
        lines.append("")
    if data.get("important"):
        lines.append("## 本地评分认为重要的消息")
        for item in data["important"][:8]:
            lines.append(
                f"- {item.get('chat_name')} {item.get('sender')}：{item.get('text')}"
            )
    return "\n".join(lines)


def fallback_text(data, now=None):
    """模型不可用时的统计版。永远能发出去。"""
    now = time.time() if now is None else float(now)
    stamp = time.strftime("%m-%d", time.localtime(now))
    if not data.get("total"):
        return f"晨间简报（{stamp}）\n夜里没有新消息。"
    lines = [
        f"晨间简报（{stamp}）",
        f"夜里 {len(data.get('chats') or [])} 个会话、共 {data['total']} 条。",
    ]
    for bucket in (data.get("chats") or [])[:5]:
        people = "、".join(row["name"] for row in bucket["people"][:3])
        lines.append(f"- {bucket['name']}：{bucket['count']} 条（{people}）")
    if data.get("important"):
        lines.append(f"其中 {len(data['important'])} 条可能需要你看一下：")
        for item in data["important"][:3]:
            lines.append(f"  · {item.get('sender')}：{item.get('text')}")
    return "\n".join(lines)


def render(data, summary="", now=None):
    body = str(summary or "").strip()
    if not body:
        return fallback_text(data, now)
    now = time.time() if now is None else float(now)
    stamp = time.strftime("%m-%d", time.localtime(now))
    return f"晨间简报（{stamp}）· {len(data.get('chats') or [])} 个会话 / {data.get('total') or 0} 条\n{body}"

