"""新人指南：把群规、常见问题、最近结论和话题自动拼成一页。

群里来新人时，最常见的是「问一个早就有答案的问题」，然后被老成员嫌弃。
管理员也不可能每次都手动复制一份群规。

这里完全用本地数据生成：

  - 知识库里的条目（群规、报名、发版）放最前，因为是人工确认过的；
  - 高频问题取 FAQ 里已经达到门槛的；
  - 最近结论取决策账本；
  - 最后加一句「不确定就 @ 管理员」。

不调模型：新人指南最怕编造，原话拼起来反而最可靠。可以随时重新生成，
发到群里或贴到群公告里。
"""

from __future__ import annotations

import time

from . import decisions, faq

MAX_KB = 8
MAX_FAQ = 6
MAX_DECISIONS = 5


def build(store, book, *, chat_key, now=None, days=180):
    """返回 {text, stats, sections}。"""
    now = time.time() if now is None else float(now)
    sections = []
    stats = {"kb": 0, "faq": 0, "decisions": 0}

    rules = []
    try:
        for item in book.list(chat_key):
            title = str(item.get("title") or "").strip()
            body = str(item.get("body") or "").strip()
            if not body:
                continue
            rules.append(f"- {title}：{body}" if title else f"- {body}")
    except Exception:
        rules = []
    if rules:
        rules = rules[:MAX_KB]
        stats["kb"] = len(rules)
        sections.append(("群规与固定信息", rules))

    questions = []
    try:
        candidates = faq.collect(
            store, chat_key=chat_key, days=days, min_asks=2, now=now
        )
    except Exception:
        candidates = []
    for item in candidates:
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        if not question or not answer:
            continue
        questions.append(f"- {question} → {answer}")
        if len(questions) >= MAX_FAQ:
            break
    if questions:
        stats["faq"] = len(questions)
        sections.append(("新人常问", questions))

    conclusions = []
    try:
        rows = decisions.collect(
            store, chat_key=chat_key, days=min(90, max(7, days)), now=now
        )
    except Exception:
        rows = []
    for item in rows:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        mark = "（已确认）" if item.get("confirmed") else ""
        conclusions.append(f"- {text}{mark}")
        if len(conclusions) >= MAX_DECISIONS:
            break
    if conclusions:
        stats["decisions"] = len(conclusions)
        sections.append(("最近定下的事", conclusions))

    lines = ["📌 新人指南", ""]
    if not sections:
        lines.append("这个群还没有可用的群规或常见问题。")
        lines.append("管理员可以先在管理界面里记几条，或者直接说「记住 群规：…」。")
    else:
        for title, rows in sections:
            lines.append(f"【{title}】")
            lines.extend(rows)
            lines.append("")
        lines.append("还有不清楚的，直接 @ 管理员 或 @ 我。")
    return {
        "text": "\n".join(lines).strip(),
        "stats": stats,
        "sections": sections,
    }
