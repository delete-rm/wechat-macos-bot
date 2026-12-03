"""群周报：这一周这个群发生了什么，和上周比是热了还是冷了。

和现有能力的分工：

  digest        每天一条当天小结，发完不存
  journal       把 digest 存成 Markdown
  weekly        统计「我自己发了多少语音」
  groupweekly   按**群**做周报：消息量、活跃人、话题、结论、待办、链接，
                并且和上一周逐项对比

为什么要有环比：单看「本周 320 条」没有意义；「比上周少 42%」才说明
这个群在变冷。所有数字都来自本地档案，不调模型、不联网。
"""

from __future__ import annotations

import time
from collections import Counter

from . import decisions, insight, links, minutes

WEEK = 7 * 86400


def _pct(now_value, before_value):
    if not before_value:
        return None
    return round((now_value - before_value) / before_value * 100, 1)


def _stats(store, chat_key, since, until):
    rows = store.events_since(since, until=until, chat_key=chat_key, limit=20000, max_chars=300)
    people = Counter()
    hours = Counter()
    real = 0
    for row in rows:
        if row.get("role") == "bot":
            continue
        who = str(row.get("sender") or "").strip()
        if who:
            people[who] += 1
        real += 1
        ts = float(row.get("ts") or 0)
        if ts:
            # 必须按本地时区算：直接除以 3600 得到的是 UTC 小时，
            # 在国内会整体差 8 小时，「最活跃 21 点」变成「13 点」。
            hours[time.localtime(ts).tm_hour] += 1
    return {
        "messages": real,
        "people": people,
        "peak_hour": (hours.most_common(1)[0][0] if hours else None),
    }


def build(store, *, chat_key, now=None, weeks=1):
    """返回本周与上周的对比。"""
    now = time.time() if now is None else float(now)
    end = now
    start = now - WEEK * max(1, int(weeks or 1))
    prev_start = start - WEEK * max(1, int(weeks or 1))
    current = _stats(store, chat_key, start, end)
    previous = _stats(store, chat_key, prev_start, start)

    topics = minutes.build(store, chat_key=chat_key, hours=24 * 7, now=now)
    conclusions = decisions.collect(
        store, chat_key=chat_key, days=7, limit=20, now=now
    )
    shared_links = links.collect(store, chat_key=chat_key, days=7, now=now, limit=20)
    hotspots = insight.hotspots(store, days=7, now=now, chat_key=chat_key)

    active = current["people"].most_common(8)
    before_active = previous["people"].most_common(8)
    return {
        "chat_key": chat_key,
        "start": start,
        "end": end,
        "days": 7 * max(1, int(weeks or 1)),
        "messages": current["messages"],
        "people": len(current["people"]),
        "messages_delta": _pct(current["messages"], previous["messages"]),
        "people_delta": _pct(len(current["people"]), len(previous["people"])),
        "previous": {
            "messages": previous["messages"],
            "people": len(previous["people"]),
        },
        "peak_hour": current["peak_hour"],
        "active": [{"name": name, "count": count} for name, count in active],
        "previous_active": [
            {"name": name, "count": count} for name, count in before_active
        ],
        "hotspots": hotspots[:12],
        "decisions": conclusions[:10],
        "questions": topics["questions"][:8],
        "promises": topics["promises"][:8],
        "links": shared_links[:8],
    }


def render(data, limit=6):
    def delta(value, unit="%"):
        if value is None:
            return "上周没有数据"
        if value > 0:
            return f"↑ {value}{unit}"
        if value < 0:
            return f"↓ {abs(value)}{unit}"
        return "持平"

    lines = [
        f"本周 {data['messages']} 条消息 / {data['people']} 人（{delta(data['messages_delta'])}）。",
    ]
    if data.get("peak_hour") is not None:
        lines.append(f"最活跃时段：{data['peak_hour']}:00 前后。")
    if data.get("active"):
        shown = "、".join(
            f"{item['name']}({item['count']})" for item in data["active"][:limit]
        )
        lines.append(f"发言最多：{shown}")
    if data.get("hotspots"):
        lines.append(
            "热词：" + "、".join(item["word"] for item in data["hotspots"][:limit])
        )
    if data.get("decisions"):
        lines.append("")
        lines.append("本周结论：")
        for item in data["decisions"][:5]:
            mark = "已确认" if item.get("confirmed") else "待确认"
            lines.append(f"- {item['text']}（{mark}）")
    if data.get("promises"):
        lines.append("")
        lines.append("本周待办：")
        for item in data["promises"][:5]:
            lines.append(f"- {item['who']}：{item['text']}")
    if data.get("questions"):
        lines.append("")
        lines.append("还没答的问题：")
        for item in data["questions"][:5]:
            lines.append(f"- {item['who']}：{item['text']}")
    if data.get("links"):
        lines.append("")
        lines.append("本周链接：")
        for item in data["links"][:5]:
            lines.append(f"- {item['url']}")
    return "\n".join(lines)
