"""话题脉络：把最近的消息聚成「现在群里在聊哪几件事」。

为什么不用模型：

  每问一次「在聊什么」都调一次模型，既慢又贵；而且模型看不到全部消息，
  容易只根据最后几句编一个话题。

这里用本地词袋 + 时间邻近聚类：

  1. 每条消息抽 2~3 字词；
  2. 与已有话题共享 ≥2 个词、且距该话题最后一条 ≤45 分钟 → 归入；
  3. 少于 4 条、或只有一个人说的话题不展示（那是独白，不是讨论）；
  4. 标题取话题里出现次数最多、且更长的词。

输出只带「谁、从什么时候聊到什么时候、几句、原话摘录」，不做结论。
"""

from __future__ import annotations

import re
import time

from . import insight

MAX_GAP_SECONDS = 45 * 60
MIN_MESSAGES = 4
MAX_TOPICS = 6


def _clean(text):
    body = str(text or "").strip()
    body = re.sub(r"@\S+\s*", "", body)
    return body[:200]


def build(store, *, chat_key, hours=6, now=None, min_messages=MIN_MESSAGES):
    now = time.time() if now is None else float(now)
    since = now - max(1, int(hours or 6)) * 3600
    rows = store.events_since(since, chat_key=chat_key, limit=3000, max_chars=200)
    rows = [
        row for row in rows
        if row.get("role") != "bot"
        and _clean(row.get("text"))
        and not str(row.get("text")).startswith("[")
    ]
    clusters = []
    for item in rows:
        text = _clean(item.get("text"))
        tokens = set(token for token in insight._tokens(text) if len(token) >= 2)
        if not tokens:
            continue
        ts = float(item.get("ts") or 0)
        best = None
        best_overlap = 0
        for cluster in clusters:
            if ts - cluster["last_ts"] > MAX_GAP_SECONDS:
                continue
            # 只跟最近几条比，不跟整个话题的累计词袋比：否则聊久了
            # 话题会像雪球一样把所有新消息都吸进来。
            overlap = len(tokens & cluster["recent_tokens"])
            if overlap >= 1 and overlap > best_overlap:
                best = cluster
                best_overlap = overlap
        record = {
            "sender": str(item.get("sender") or "某人"),
            "text": text,
            "ts": ts,
            "when": item.get("when") or "",
        }
        if best is None:
            clusters.append({
                "tokens": set(tokens),
                "recent_tokens": set(tokens),
                "counts": dict((token, 1) for token in tokens),
                "messages": [record],
                "people": {record["sender"]},
                "start_ts": ts,
                "last_ts": ts,
            })
        else:
            best["tokens"] |= tokens
            best["recent_tokens"] = set(tokens)
            for token in tokens:
                best["counts"][token] = best["counts"].get(token, 0) + 1
            best["messages"].append(record)
            best["people"].add(record["sender"])
            best["last_ts"] = ts

    result = []
    for cluster in clusters:
        if len(cluster["messages"]) < max(2, int(min_messages or MIN_MESSAGES)):
            continue
        if len(cluster["people"]) < 2:
            continue
        # 标题优先取出现次数多、且更长的词；全是虚词时退回第一条。
        ranked = sorted(
            cluster["counts"].items(),
            key=lambda kv: (kv[1], len(kv[0])),
            reverse=True,
        )
        title = ranked[0][0] if ranked else ""
        if not title:
            title = cluster["messages"][0]["text"][:12]
        samples = [cluster["messages"][0]]
        if len(cluster["messages"]) > 1:
            samples.append(cluster["messages"][-1])
        result.append({
            "title": title,
            "count": len(cluster["messages"]),
            "people": sorted(cluster["people"]),
            "start_ts": cluster["start_ts"],
            "last_ts": cluster["last_ts"],
            "start": time.strftime("%H:%M", time.localtime(cluster["start_ts"])),
            "last": time.strftime("%H:%M", time.localtime(cluster["last_ts"])),
            "samples": samples,
        })
    result.sort(key=lambda row: row["last_ts"], reverse=True)
    return result[:MAX_TOPICS]


def render(topics, *, limit=2):
    """给微信内回复用的短文本。"""
    if not topics:
        return "最近没有持续的讨论。"
    lines = [f"现在大概在聊 {len(topics)} 件事："]
    for topic in topics[:limit]:
        people = "、".join(topic["people"][:3])
        lines.append(
            f"- {topic['title']}：{topic['count']} 条，{people}，"
            f"{topic['start']}–{topic['last']}"
        )
        if topic.get("samples"):
            lines.append(f"  最新：{topic['samples'][-1]['sender']}：{topic['samples'][-1]['text'][:40]}")
    return "\n".join(lines)

