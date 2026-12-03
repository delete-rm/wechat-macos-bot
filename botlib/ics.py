"""把群里定下的事情导出成日历（ICS）。

群里最常见的丢事方式不是忘了讨论，而是「说好了周五发版」之后再没人提。
把待办、提醒和约定时间导成一份 .ics，手机上一点就能加到系统日历，
到点由日历提醒——比再做一个 bot 推送更可靠，也不依赖微信在线。

数据来源都是本机已有结构，不调模型：

  待办跟进   followups.json 里的「明天发你」「下周三开会」
  定时提醒   schedules.json 里的明确时间提醒

格式细节：

  - 全天事件用 DTSTART;VALUE=DATE；
  - 有时分的事件统一转成 UTC，避免手机时区不同导致错位；
  - 每 75 字节折行（RFC 5545），中文按 UTF-8 字节算，不能按字符算；
  - 转义反斜杠、分号、逗号和换行。
"""

from __future__ import annotations

import time


def _escape(text):
    body = str(text or "")
    body = body.replace("\\", "\\\\")
    body = body.replace(";", "\\;")
    body = body.replace(",", "\\,")
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    body = body.replace("\n", "\\n")
    return body


def _fold(line):
    """按 75 字节折行；续行以单个空格开头。"""
    raw = str(line)
    if len(raw.encode("utf-8")) <= 75:
        return [raw]
    out = []
    current = ""
    size = 0
    for char in raw:
        width = len(char.encode("utf-8"))
        limit = 74 if out else 75
        if size + width > limit:
            out.append(current)
            current = char
            size = width
        else:
            current += char
            size += width
    if current:
        out.append(current)
    # 续行前面加一个空格，因此每行实际是 " " + 内容。
    return [out[0]] + [" " + row for row in out[1:]]


def _utc(ts):
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(float(ts)))


def _date(ts):
    return time.strftime("%Y%m%d", time.localtime(float(ts)))


def _uid(prefix, value):
    safe = str(value or "").replace("\n", "")[:60]
    return f"{prefix}-{safe}@wxbot.local"


def build(followups=None, schedules=None, *, title="微信群待办", now=None):
    """返回 ICS 文本。followups / schedules 是已经展示给界面的 dict 列表。"""
    now = time.time() if now is None else float(now)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//wxbot//calendar//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:" + _escape(title),
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]
    count = 0
    for item in followups or []:
        day = float(item.get("day") or 0)
        topic = str(item.get("topic") or "").strip()
        if not day or not topic:
            continue
        owner = str(item.get("owner") or "").strip()
        summary = f"{topic}"[:120]
        if owner and owner not in ("我",):
            summary = f"[{owner}] {summary}"
        description = str(item.get("verb") or "")
        if item.get("chat_name"):
            description = (description + "\n来自：" + str(item["chat_name"])).strip()
        lines.extend([
            "BEGIN:VEVENT",
            "UID:" + _uid("followup", item.get("id") or day),
            "DTSTAMP:" + _utc(now),
            "DTSTART;VALUE=DATE:" + _date(day),
            "SUMMARY:" + _escape(summary),
            "DESCRIPTION:" + _escape(description),
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ])
        count += 1
    for item in schedules or []:
        due = float(item.get("due") or 0)
        text = str(item.get("text") or "").strip()
        if not due or not text:
            continue
        lines.extend([
            "BEGIN:VEVENT",
            "UID:" + _uid("schedule", item.get("id") or due),
            "DTSTAMP:" + _utc(now),
            "DTSTART:" + _utc(due),
            "SUMMARY:" + _escape(text[:120]),
            "DESCRIPTION:" + _escape("微信定时提醒：" + text),
            "BEGIN:VALARM",
            "TRIGGER:-PT10M",
            "ACTION:DISPLAY",
            "DESCRIPTION:" + _escape(text[:80]),
            "END:VALARM",
            "END:VEVENT",
        ])
        count += 1
    lines.append("END:VCALENDAR")
    folded = []
    for line in lines:
        folded.extend(_fold(line))
    return "\r\n".join(folded) + "\r\n", count
