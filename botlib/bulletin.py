"""公告草稿：把这一周定下来的事和改过的规则，起草成一则群公告。

群里真正难写的不是通知本身，而是「这周到底改了什么」。这里从三处取料：

  1. 最近确认的结论（decisions）——写成「本周安排」；
  2. 最近更新过的知识库条目（kb）——写成「规则与说明」；
  3. 最新公告里还没被知识库覆盖的句子——补在「其他」里。

输出是一份可以直接改的草稿，不自动发。纯本地，不调模型、不联网。
"""

from __future__ import annotations

import time

MAX_DECISIONS = 5
MAX_KB = 6
MAX_NOTICE_LINES = 4


def _clip(text, limit):
    body = " ".join(str(text or "").split())
    return body if len(body) <= limit else body[: max(1, limit - 1)] + "…"


def build(*, decisions=None, kb=None, notices=None, chat_key="", now=None,
          days=7, title=""):
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days)) * 86400
    sections = []

    rows = []
    if decisions is not None:
        try:
            rows = decisions.collect(
                chat_key=chat_key, days=max(1, int(days)),
                limit=MAX_DECISIONS, now=now,
            )
        except Exception:
            rows = []
    # 只把确认过的写进公告：没确认的还在讨论，写进去会误导。
    rows = [item for item in rows if item.get("confirmed")]
    if rows:
        lines = []
        for item in rows:
            lines.append(f"· {_clip(item.get('text'), 70)}")
        sections.append("本周安排\n" + "\n".join(lines))

    kb_rows = []
    if kb is not None:
        try:
            kb_rows = [
                item for item in kb.list(chat_key)
                if float(item.get("updated_at") or 0) >= since
            ]
            kb_rows.sort(key=lambda item: float(item.get("updated_at") or 0), reverse=True)
        except Exception:
            kb_rows = []
    if kb_rows:
        lines = []
        for item in kb_rows[:MAX_KB]:
            title_text = _clip(item.get("title"), 16)
            body = _clip(item.get("body"), 70)
            lines.append(f"· {title_text}：{body}" if title_text else f"· {body}")
        sections.append("规则与说明\n" + "\n".join(lines))

    notice_lines = []
    if notices is not None:
        try:
            latest = notices.latest(chat_key)
            if latest:
                seen = " ".join(item.get("body") or "" for item in kb_rows)
                for line in latest["text"].splitlines():
                    line = line.strip()
                    if not line or len(line) < 4:
                        continue
                    if line in seen:
                        continue
                    notice_lines.append(line)
        except Exception:
            notice_lines = []
    if notice_lines:
        sections.append(
            "其他\n" + "\n".join(f"· {_clip(line, 70)}" for line in notice_lines[:MAX_NOTICE_LINES])
        )

    if not sections:
        return {"text": "", "counts": {"decisions": 0, "rules": 0, "notice": 0}}

    head = title.strip() or "群公告"
    when = time.strftime("%m月%d日", time.localtime(now))
    body = f"【{head}】{when}\n\n" + "\n\n".join(sections) + "\n\n有疑问直接问。"
    return {
        "text": body,
        "counts": {
            "decisions": len(rows),
            "rules": len(kb_rows),
            "notice": len(notice_lines),
        },
    }
