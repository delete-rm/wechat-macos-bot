"""群内关系图：谁经常接谁的话。

数据来源只有本地档案的「时间相邻」：

  A 发言后 5 分钟内 B 发言   → A → B 一次
  A 的消息里 @ 了 B          → A → B 一次（权重更高）

这不是社交网络分析，也不试图判断亲疏；它只回答「这个群里谁和谁互动多」。
全部离线计算，不调用模型。
"""

from __future__ import annotations

import re
import time

AT = re.compile(r"@([^\s\u2005]{1,24})")


def build(store, *, chat_key, days=14, now=None, max_nodes=12, window_seconds=300):
    """返回 {nodes, links, total}，可直接给前端画力导向图或弦图。"""
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days or 14)) * 86400
    rows = store.events_since(since, chat_key=chat_key, limit=12000, max_chars=200)
    rows = [row for row in rows if row.get("role") != "bot"]
    if not rows:
        return {"nodes": [], "links": [], "total": 0}

    counts = {}
    last = {}
    link = {}
    for item in rows:
        who = str(item.get("sender") or "").strip()
        if not who:
            continue
        counts[who] = counts.get(who, 0) + 1
        ts = float(item.get("ts") or 0)
        text = str(item.get("text") or "")
        for name in AT.findall(text):
            name = name.strip("：:，,。")
            if name and name != who:
                key = (who, name)
                link[key] = link.get(key, 0) + 3
        prev = last.get("who")
        prev_ts = last.get("ts") or 0
        if prev and prev != who and ts - prev_ts <= window_seconds:
            key = (prev, who)
            link[key] = link.get(key, 0) + 1
        last = {"who": who, "ts": ts}

    top = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:max_nodes]
    keep = {name for name, _count in top}
    nodes = [
        {"id": name, "name": name, "count": count}
        for name, count in top
    ]
    links = [
        {"source": a, "target": b, "weight": weight}
        for (a, b), weight in link.items()
        if a in keep and b in keep
    ]
    links.sort(key=lambda row: row["weight"], reverse=True)
    return {
        "nodes": nodes,
        "links": links[:80],
        "total": sum(counts.values()),
        "people": len(counts),
    }

