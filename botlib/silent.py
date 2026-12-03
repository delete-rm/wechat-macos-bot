"""沉默成员盘点：这个群里谁很久没说话了。

群运营最常问的两个问题：「新人有没有被接住」「老人是不是已经退了」。
这里只按本地档案统计每个成员的最近发言时间和总条数，不猜测原因、
不生成评价，也绝不自动 @ 人。

排序按「最久没说话」优先；可选只看曾经活跃、现在安静的人，
避免把刚进群的新人误判成流失。
"""

from __future__ import annotations

import time

DEFAULT_DAYS = 30
MAX_ROWS = 30


def _name(row):
    return str(row.get("sender") or "").strip()


def build(store, chat_key, *, days=DEFAULT_DAYS, now=None, limit=MAX_ROWS,
          only_active_before=False, active_before=3):
    """返回 {rows, total, active, silent}。任何一步失败都返回空结构。"""
    now = time.time() if now is None else float(now)
    days = max(1, int(days or DEFAULT_DAYS))
    since = now - days * 86400
    try:
        rows = store.events_since(since, chat_key=chat_key, limit=50000, max_chars=200)
    except Exception:
        rows = []
    stats = {}
    for row in rows:
        if str(row.get("role") or "") == "bot":
            continue
        name = _name(row)
        if not name or name.startswith("wxid_"):
            # wxid 不能当展示名：宁可跳过，也不把内部 id 印到群里。
            continue
        item = stats.setdefault(name, {"name": name, "count": 0, "last": 0.0})
        item["count"] += 1
        item["last"] = max(item["last"], float(row.get("ts") or 0))

    if not stats:
        return {"rows": [], "total": 0, "active": 0, "silent": 0, "days": days}

    quiet_line = now - days * 86400 / 2
    result = []
    for item in stats.values():
        silent_days = max(0, int((now - item["last"]) / 86400))
        item = dict(item)
        item["silent_days"] = silent_days
        item["last_label"] = (
            time.strftime("%m-%d %H:%M", time.localtime(item["last"]))
            if item["last"] else "从没说过"
        )
        item["silent"] = item["last"] < quiet_line
        if only_active_before and item["count"] < max(1, int(active_before)):
            continue
        result.append(item)

    result.sort(key=lambda row: (-row["silent_days"], -row["count"]))
    silent = sum(1 for row in result if row["silent"])
    return {
        "rows": result[: max(1, int(limit or MAX_ROWS))],
        "total": len(stats),
        "active": len(stats) - sum(1 for row in stats.values() if row["last"] < quiet_line),
        "silent": silent,
        "days": days,
    }


def render(data, limit=15):
    if not data or not data.get("rows"):
        return "这段时间还没有足够的群成员发言记录。"
    lines = [
        f"👥 最近 {data['days']} 天：{data['total']} 人说过话，"
        f"其中 {data['silent']} 人已经半个周期没开口。",
        "",
    ]
    for row in data["rows"][:limit]:
        tail = "（一直很活跃）" if not row["silent"] else ""
        lines.append(
            f"- {row['name']}：{row['count']} 条，最后一次 {row['last_label']}"
            f"，{row['silent_days']} 天没说话{tail}"
        )
    if len(data["rows"]) > limit:
        lines.append(f"……另有 {len(data['rows']) - limit} 人，在管理界面里看。")
    return "\n".join(lines)
