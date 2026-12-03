"""错过回放：离开这段时间，群里发生了什么。

和晨报/日报的区别：

  晨报  固定夜里到早上，一次性简报
  日报  固定 22:30，当天小结
  回放  随时问「我不在这会儿错过什么了」，按**你离开的时间**算

排序不按时间，而按「值得你看」：

  1. @ 你 / 私聊你的消息永远最前；
  2. 带时间压力、钱、风险的高分消息；
  3. 明确的结论（决策账本）；
  4. 还没人答的提问。

不需要先告诉 bot 你几点离开：用上一条自己发的消息或上次已读时间推断，
实在推断不出就按最近 N 小时。零 token。
"""

from __future__ import annotations

import re
import time

from . import decisions, inbox, radar

DEFAULT_HOURS = 8
MAX_ITEMS = 30
MAX_CHARS = 90

_BOT = "bot"


def _clean(text, limit=MAX_CHARS):
    body = re.sub(r"@\S+\s*", "", str(text or "")).strip()
    return body[:limit]


def last_own_message(store, chat_key="", now=None):
    """找自己最后一条发言的时间，用来推断「从什么时候开始没看」。"""
    now = time.time() if now is None else float(now)
    rows = store.events_since(now - 7 * 86400, chat_key=chat_key, limit=8000, max_chars=200)
    for row in reversed(rows):
        if row.get("role") == _BOT:
            return float(row.get("ts") or 0)
    return 0.0


def build(store, *, chat_key="", hours=0, now=None, limit=MAX_ITEMS):
    """返回 {since, hours, items, stats}。

    hours=0 表示「自动推断」：优先用自己最后一条发言，其次 DEFAULT_HOURS。
    """
    now = time.time() if now is None else float(now)
    if hours and int(hours) > 0:
        since = now - min(7 * 24, int(hours)) * 3600
        inferred = False
    else:
        own = last_own_message(store, chat_key, now)
        if own and now - own <= 7 * 86400:
            since = own
        else:
            since = now - DEFAULT_HOURS * 3600
        inferred = True
    rows = store.events_since(since, chat_key=chat_key, limit=6000, max_chars=300)
    rows = [row for row in rows if row.get("role") != _BOT and _clean(row.get("text"))]
    items = []
    for row in rows:
        # 先看原话再清洗：_clean 会把 @ 前缀整段删掉，
        # 洗完再判断等于永远发现不了「被点名」。
        raw = str(row.get("text") or "")
        at_me = bool(re.search(r"@(?:我|你)", raw))
        text = _clean(raw)
        score, reasons = radar.score(
            text,
            is_at=at_me,
            is_private=str(row.get("chat_key") or "").startswith("user:"),
            ts=row.get("ts"),
            has_media=bool(row.get("media_kind")),
        )
        if score < 3 and not at_me:
            continue
        items.append({
            "ts": float(row.get("ts") or 0),
            "when": time.strftime(
                "%m-%d %H:%M", time.localtime(float(row.get("ts") or 0))
            ),
            "who": str(row.get("sender") or ""),
            "where": str(row.get("chat_name") or row.get("chat_key") or ""),
            "text": text,
            "score": score,
            "reasons": reasons,
            "at_me": at_me,
        })
    # 按「分数 → 时间」排。@ 已经在分数里加了 4 分，不必再单独置顶：
    # 给 @ 加双保险会让一条「@你 下午好」压过「明天必须交」。
    items.sort(key=lambda item: (item["score"], item["ts"]), reverse=True)
    items = items[: max(1, int(limit or MAX_ITEMS))]
    # 结论放在开头，用户最先想知道「定了什么」。
    conclusions = decisions.collect(
        store, chat_key=chat_key,
        days=max(1, int((now - since) // 86400) + 1), limit=8, now=now,
    )
    conclusions = [item for item in conclusions if float(item.get("ts") or 0) >= since]
    unanswered = [
        item for item in inbox.pending(store, chat_key=chat_key, now=now)
        if float(item.get("ts") or 0) >= since
    ]
    return {
        "since": since,
        "since_label": time.strftime("%m-%d %H:%M", time.localtime(since)),
        "hours": round((now - since) / 3600, 1),
        "inferred": inferred,
        "items": items,
        "decisions": conclusions,
        "unanswered": unanswered[:8],
        "stats": {
            "messages": len(rows),
            "picked": len(items),
            "decisions": len(conclusions),
            "unanswered": len(unanswered),
        },
    }


def render(data, limit=6):
    stats = data.get("stats") or {}
    head = (
        f"从 {data['since_label']} 起（{_human_hours(data['hours'])}）"
        f"有 {stats.get('messages', 0)} 条，挑出 {stats.get('picked', 0)} 条重要的。"
    )
    lines = [head]
    if data.get("decisions"):
        lines.append("")
        lines.append("定了的事：")
        for item in data["decisions"][:4]:
            lines.append(f"- {item['text']}")
    if data.get("items"):
        lines.append("")
        lines.append("值得看：")
        for item in data["items"][:limit]:
            why = "、".join(item.get("reasons") or [])[:24]
            lines.append(
                f"- {item['when']} {item['where']} {item['who']}：{item['text']}"
                + (f"（{why}）" if why else "")
            )
    if data.get("unanswered"):
        lines.append("")
        lines.append("还没回：")
        for item in data["unanswered"][:4]:
            lines.append(f"- {item.get('who') or ''}：{item.get('text') or ''}")
    if len(lines) == 1:
        lines.append("这段时间没有特别需要补看的内容。")
    return "\n".join(lines)


def _human_hours(hours):
    value = float(hours or 0)
    if value >= 1.5:
        return f"{value:.1f} 小时".replace(".0", "")
    return f"{max(1, int(round(value * 60)))} 分钟"
