"""群聊纪要：把一段讨论整理成「谁说了什么 / 争在哪 / 结论是什么」。

和话题脉络的区别：

  threads  当前在聊哪几件事（6 小时窗口，只做聚类）
  minutes  这个讨论具体说了什么（可选时间段，按人归并 + 结论抽取）

这里先做本地结构化：按人归并、按问句/结论/承诺分类，输出事实骨架。
需要一段「像人写的纪要」时，调用方可以把这个骨架交给模型润色——
但骨架本身已经可用，模型挂了也不影响。
"""

from __future__ import annotations

import re
import time

from . import decisions, followup, insight

MAX_LINES = 40
_AT = re.compile(r"@\S+\s*")
_NOISE = re.compile(r"^\[(?:图片|语音|表情|视频|文件|链接)")


def _clean(text):
    return _AT.sub("", str(text or "")).strip()[:200]


def build(store, *, chat_key, hours=3, now=None, limit=MAX_LINES):
    """返回 {people, questions, decisions, promises, stats, start, end}。"""
    now = time.time() if now is None else float(now)
    since = now - max(1, int(hours or 3)) * 3600
    rows = store.events_since(since, chat_key=chat_key, limit=4000, max_chars=300)
    rows = [
        row for row in sorted(rows, key=lambda item: float(item.get("ts") or 0))
        if row.get("role") != "bot" and _clean(row.get("text"))
        and not _NOISE.match(_clean(row.get("text")))
    ]
    people = {}
    questions = []
    promises = []
    for item in rows:
        who = str(item.get("sender") or "某人")
        text = _clean(item.get("text"))
        entry = people.setdefault(who, {"name": who, "count": 0, "topics": []})
        entry["count"] += 1
        if len(entry["topics"]) < 6 and len(text) >= 6:
            entry["topics"].append(text[:80])
        if insight._tokens(text) and re.search(r"[?？]|吗\s*$|呢\s*$", text):
            questions.append({"who": who, "text": text[:100]})
        promise = followup.parse(text, now=item.get("ts") or now)
        if promise:
            promises.append({
                "who": who,
                "text": text[:100],
                "due": time.strftime(
                    "%m-%d", time.localtime(float(promise.get("day") or now))
                ),
            })
    # decisions.collect 按天扫，1 小时窗口会退化成 1 天，带回旧结论。
    # 这里只保留窗口内的，宁可少一条也不要串到昨天的会上。
    conclusions = [
        item for item in decisions.collect(
            store, chat_key=chat_key, days=max(1, hours // 24 + 1), limit=200, now=now
        )
        if float(item.get("ts") or 0) >= since
    ][:8]
    stats = {
        "messages": len(rows),
        "people": len(people),
        "questions": len(questions),
        "decisions": len(conclusions),
        "promises": len(promises),
    }
    return {
        "chat_key": chat_key,
        "hours": hours,
        "start": since,
        "end": now,
        "stats": stats,
        "people": sorted(people.values(), key=lambda row: row["count"], reverse=True)[:12],
        "questions": questions[:12],
        "decisions": conclusions[:8],
        "promises": promises[:8],
    }


def build_prompt(data):
    """交给模型润色时的提示。只喂骨架，不喂全量聊天。"""
    lines = [
        "把下面这场群聊整理成一份 200 字以内的会议纪要。",
        "要求：只写事实；分「讨论」「结论」「待办」三段；没有的段写「无」。",
        "不要编造发言者没说过的话，不要写客套话。",
        "",
    ]
    for person in data.get("people") or []:
        lines.append(f"[{person['name']}] 发言 {person['count']} 条")
        for topic in person.get("topics") or []:
            lines.append("  - " + topic)
    if data.get("decisions"):
        lines.append("结论候选：")
        for item in data["decisions"]:
            lines.append(f"  - {item['text']}（{'已确认' if item['confirmed'] else '待确认'}）")
    if data.get("promises"):
        lines.append("承诺候选：")
        for item in data["promises"]:
            lines.append(f"  - {item['who']}：{item['text']}")
    return "\n".join(lines)


def render(data, summary=""):
    stats = data.get("stats") or {}
    lines = [
        f"最近 {data.get('hours')} 小时：{stats.get('messages', 0)} 条消息 / "
        f"{stats.get('people', 0)} 人。"
    ]
    if summary:
        lines.append("")
        lines.append(str(summary).strip())
        return "\n".join(lines)
    if data.get("decisions"):
        lines.append("")
        lines.append("结论：")
        for item in data["decisions"][:5]:
            mark = "已确认" if item.get("confirmed") else "待确认"
            lines.append(f"- {item['text']}（{mark}）")
    if data.get("promises"):
        lines.append("")
        lines.append("待办：")
        for item in data["promises"][:5]:
            lines.append(f"- {item['who']}：{item['text']}")
    if data.get("questions"):
        lines.append("")
        lines.append("还没答的问题：")
        for item in data["questions"][:5]:
            lines.append(f"- {item['who']}：{item['text']}")
    if not any(data.get(key) for key in ("decisions", "promises", "questions")):
        lines.append("这段没有明确的结论或待办。")
    return "\n".join(lines)
