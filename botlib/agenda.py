"""周会准备：把群里这一周"已经定了什么、卡在哪、谁还欠着什么"排成议程。

开会最浪费时间的不是讨论，而是先花十分钟回忆上周聊到哪了。这里不写
会议纪要，也不生成套话，只从本地档案里抽四类硬信息：

  1. 已定结论（decisions）——有结论的先确认，别重新吵一遍；
  2. 断线的约定（ontrack）——定了日期但之后没人提的；
  3. 还没人接的问题（inbox）——留着当场分配；
  4. 待跟进承诺（followup）——谁答应过什么、到点没有。

每类都有上限，输出可以直接贴进会议邀请。纯本地，不调模型、不联网。
"""

from __future__ import annotations

import time

from . import decisions, followup, inbox, ontrack

MAX_DECISIONS = 6
MAX_BROKEN = 6
MAX_QUESTIONS = 6
MAX_FOLLOWUPS = 6


def _clip(text, limit):
    body = " ".join(str(text or "").split())
    return body if len(body) <= limit else body[: max(1, limit - 1)] + "…"


def build(store, chat_key, *, now=None, days=7, chat_name=""):
    """返回 {text, counts, sections}。任何一块失败都只跳过该块。"""
    now = time.time() if now is None else float(now)
    sections = []

    rows = []
    try:
        rows = decisions.collect(
            store, chat_key=chat_key, days=max(1, int(days)), limit=MAX_DECISIONS,
            now=now,
        )
    except Exception:
        rows = []
    if rows:
        lines = []
        for item in rows:
            mark = "已确认" if item.get("confirmed") else "待确认"
            who = "、".join(item.get("senders") or [])[:16]
            lines.append(f"- {item.get('when') or ''} {who}：{_clip(item.get('text'), 70)}（{mark}）")
        sections.append("一、已经定下来的（不用重新讨论）\n" + "\n".join(lines))

    try:
        broken = ontrack.check(store, chat_key, now=now, days=max(30, int(days) * 6))
        broken = [item for item in broken if item.get("state") != "有后续"][:MAX_BROKEN]
    except Exception:
        broken = []
    if broken:
        lines = []
        for item in broken:
            lines.append(
                f"- {item.get('when') or ''}：{_clip(item.get('text'), 70)}"
                f"（{item.get('state') or '未见后续'}）"
            )
        sections.append("二、定了但没下文的（会上确认一下）\n" + "\n".join(lines))

    try:
        questions = inbox.pending(
            store, now=now, max_age_hours=max(24, int(days) * 24),
            max_items=MAX_QUESTIONS, chat_key=chat_key,
        )
    except Exception:
        questions = []
    if questions:
        lines = []
        for item in questions:
            who = item.get("sender") or "某人"
            when = time.strftime("%m-%d %H:%M", time.localtime(float(item.get("ts") or 0)))
            lines.append(f"- {when} {who}：{_clip(item.get('text'), 70)}")
        sections.append("三、还没人接的问题（当场分配）\n" + "\n".join(lines))

    try:
        items = followup.list("open", limit=200)
        items = [
            item for item in items
            if not item.get("chat_key") or item.get("chat_key") == chat_key
        ][:MAX_FOLLOWUPS]
    except Exception:
        items = []
    if items:
        lines = []
        for item in items:
            who = item.get("assignee") or item.get("sender") or "某人"
            lines.append(f"- {who}：{_clip(item.get('text'), 70)}")
        sections.append("四、答应了还没做的（跟一下）\n" + "\n".join(lines))

    if not sections:
        return {
            "text": "",
            "counts": {"decisions": 0, "broken": 0, "questions": 0, "followups": 0},
            "sections": [],
        }

    head = f"📝 周会准备：{chat_name or '这个群'}"
    head += "（" + time.strftime("%m-%d %H:%M", time.localtime(now)) + "）"
    text = head + "\n\n" + "\n\n".join(sections)
    return {
        "text": text,
        "counts": {
            "decisions": len(rows),
            "broken": len(broken),
            "questions": len(questions),
            "followups": len(items),
        },
        "sections": sections,
    }
