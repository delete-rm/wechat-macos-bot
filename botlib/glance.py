"""速览卡：每轮回复前塞一小段「这个会话现在该知道的事」。

为什么需要它：

  群规、报名方式、最新公告、刚定下来的结论，这些信息每条消息都可能在用，
  但模型自己不会去翻。以前只有等人明确问「群规是什么」才会命中知识库，
  正常聊天里模型完全不知道这些背景，答出来的话就容易跑偏。

  这里把它们压成一张很短的卡片（默认 600 字），跟在 system 后面一起发。
  好处是不用多调一次模型、不用多一轮检索；代价是每轮多几十到几百 token，
  所以默认有上限、有开关、按会话缓存，内容不变就不重新拼。

只读本地数据，不联网、不调模型。
"""

from __future__ import annotations

import time

MAX_KB = 5
MAX_DECISIONS = 3
MAX_NOTICE_LINES = 6


def _clip(text, limit):
    body = " ".join(str(text or "").split())
    if len(body) <= limit:
        return body
    return body[: max(1, limit - 1)].rstrip() + "…"


def build(*, kb=None, notices=None, decisions=None, chat_key="", now=None,
          max_chars=600, kb_limit=MAX_KB, decision_limit=MAX_DECISIONS):
    """拼一张速览卡。任何一块取不到都跳过，绝不抛错。"""
    now = time.time() if now is None else float(now)
    sections = []

    notice_text = ""
    if notices is not None:
        try:
            item = notices.latest(chat_key)
            if item:
                lines = [l.strip() for l in item["text"].splitlines() if l.strip()]
                head = "；".join(_clip(l, 60) for l in lines[:MAX_NOTICE_LINES])
                if head:
                    notice_text = "最新公告：" + head
        except Exception:
            notice_text = ""
    if notice_text:
        sections.append(notice_text)

    kb_lines = []
    if kb is not None:
        try:
            rows = sorted(
                kb.list(chat_key),
                key=lambda item: float(item.get("updated_at") or 0),
                reverse=True,
            )[: max(1, int(kb_limit or MAX_KB))]
            for item in rows:
                title = _clip(item.get("title"), 18)
                body = _clip(item.get("body"), 70)
                if body:
                    kb_lines.append(f"- {title}：{body}" if title else f"- {body}")
        except Exception:
            kb_lines = []
    if kb_lines:
        sections.append("群知识库（谁问都能照着答）：\n" + "\n".join(kb_lines))

    decision_lines = []
    if decisions is not None:
        try:
            rows = decisions.collect(chat_key=chat_key, days=14, limit=decision_limit, now=now)
            for item in rows:
                text = _clip(item.get("text"), 60)
                if text:
                    decision_lines.append(f"- {item.get('when') or ''} {text}".strip())
        except Exception:
            decision_lines = []
    if decision_lines:
        sections.append("最近定下来的事：\n" + "\n".join(decision_lines))

    if not sections:
        return ""

    body = (
        "# 这个会话的背景速览（供你理解上下文，不要整段复述、不要主动炫耀）\n\n"
        + "\n\n".join(sections)
    )
    limit = max(120, int(max_chars or 600))
    if len(body) > limit:
        body = body[: max(1, limit - 1)].rstrip() + "…"
    return body
