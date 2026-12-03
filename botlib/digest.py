"""群聊日报 / 每日摘要：把一天发生的事压成一条便条，私聊发给你。

和「记忆」的区别：记忆是给模型用的、按会话、会被截断；日报是**给人看的**，
按天、按会话、带统计。两者都不该互相污染。

这块要花模型 token，所以默认关闭，并且有硬上限：
  - 每个会话最多取 N 条原话（默认 120），不再往回翻；
  - 只汇总有动静的会话，静默的群不生成；
  - 模型失败直接退化成纯统计（条数/活跃人/时间范围），不重试、不卡住。
"""

from __future__ import annotations

import time

MAX_LINES_PER_CHAT = 120
MAX_CHATS = 6
MAX_CHARS_PER_LINE = 120


def day_bounds(now=None):
    """今天 0 点到现在：(start, end)，都用本地时间。"""
    now = time.time() if now is None else float(now)
    local = time.localtime(now)
    start = time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
    ))
    return start, now


def collect(store, *, now=None, chats=None, max_lines=MAX_LINES_PER_CHAT):
    """从档案里取出今天的消息，按会话分组。

    chats 是白名单（会话 key 集合）；为空表示所有会话。
    """
    start, end = day_bounds(now)
    try:
        items = store.search("", limit=2000, max_chars=MAX_CHARS_PER_LINE)
    except Exception:
        return []
    groups = {}
    for item in items:
        ts = float(item.get("ts") or 0)
        if ts < start or ts > end:
            continue
        key = str(item.get("chat_key") or "")
        if chats and key not in chats:
            continue
        bucket = groups.setdefault(key, {
            "key": key,
            "name": item.get("chat_name") or key,
            "chat_type": item.get("chat_type") or "",
            "lines": [],
            "people": {},
        })
        if len(bucket["lines"]) >= max_lines:
            continue
        role = item.get("role")
        who = "你" if role == "bot" else (item.get("sender") or "某人")
        bucket["people"][who] = bucket["people"].get(who, 0) + 1
        bucket["lines"].append({
            "who": who,
            "text": str(item.get("text") or "")[:MAX_CHARS_PER_LINE],
            "ts": ts,
            "recalled": bool(item.get("recalled")),
        })
    result = []
    for bucket in groups.values():
        bucket["lines"].sort(key=lambda line: line["ts"])
        bucket["count"] = len(bucket["lines"])
        bucket["people"] = sorted(
            ({"name": name, "count": count} for name, count in bucket["people"].items()),
            key=lambda row: row["count"], reverse=True,
        )[:5]
        result.append(bucket)
    # 活跃的会话排前面，只取前几个，避免日报变成一篇长文。
    result.sort(key=lambda bucket: bucket["count"], reverse=True)
    return result[:MAX_CHATS]


def build_prompt(buckets):
    """把一天的素材拼成给模型的指令。要求短、按会话分段、带待办。"""
    chunks = [
        "下面是今天几个聊天里发生的事。写成一份给自己看的小结：",
        "- 每个会话一两句话，说清发生了什么、谁在推进什么事；",
        "- 单独列出「需要我跟进的」待办和承诺，没有就写「无」；",
        "- 不要复述聊天原文，不要编造没发生的事；",
        "- 总长度不超过 400 字，用短句，不要 Markdown 标题。",
        "",
    ]
    for bucket in buckets:
        chunks.append(f"## {bucket['name']}（{bucket['count']} 条）")
        for line in bucket["lines"][:60]:
            flag = "[已撤回] " if line.get("recalled") else ""
            chunks.append(f"{line['who']}：{flag}{line['text']}")
        chunks.append("")
    return "\n".join(chunks)


def fallback_text(buckets, now=None):
    """模型不可用时的纯统计版本。仍然有用，而且绝不编内容。"""
    start, end = day_bounds(now)
    total = sum(bucket["count"] for bucket in buckets)
    lines = [f"今日小结（{time.strftime('%m-%d', time.localtime(start))}）"]
    if not buckets:
        lines.append("今天没有新消息。")
        return "\n".join(lines)
    lines.append(f"共 {len(buckets)} 个会话、{total} 条消息。")
    for bucket in buckets:
        people = "、".join(row["name"] for row in bucket["people"][:3])
        extra = f"（{people}）" if people else ""
        lines.append(f"- {bucket['name']}：{bucket['count']} 条{extra}")
    return "\n".join(lines)


def render(buckets, summary=""):
    """最终发出去的正文：模型小结 + 一行统计兜底。"""
    body = str(summary or "").strip()
    if not body:
        return fallback_text(buckets)
    total = sum(bucket["count"] for bucket in buckets)
    head = f"今日小结 · {len(buckets)} 个会话 / {total} 条"
    return head + "\n" + body
