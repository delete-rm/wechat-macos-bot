"""约定兑现核查：定下来的事，后来到底做了没有。

群聊里最常见的失效方式不是「忘了定」，而是**定了之后没人再提**：
「那就周五发版」——周五过去了，没人说发没发；「下周三交材料」——
周三之后一片安静。决策账本只记「说了什么」，不判断「有没有下文」。

这里补上后半段，全部本地规则：

  1. 从决策账本里取带时间的结论（今天/明天/周五/3月5日…）；
  2. 找到那个时间点；
  3. 看时间点之后，群里有没有人再提到这件事的关键词；
  4. 没有 → 「未见后续」，有 → 「有过后续」并给出原话。

刻意保守：只对能解析出具体日期的结论做核查；只有一两个泛词
（「这个」「那个」）的不查，避免满屏误报。
"""

from __future__ import annotations

import re
import time

from . import followup, insight

MAX_ITEMS = 12
_WEEKDAY_NUM = {
    "一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
    "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6,
}
_REL = {"今天": 0, "今晚": 0, "明天": 1, "明晚": 1, "后天": 2, "大后天": 3}
_WEEKDAY = re.compile(r"(下|这|本)?(?:周|星期|礼拜)([一二三四五六日天1-7])")
_DATE = re.compile(r"(\d{1,2})\s*(?:月|/)\s*(\d{1,2})\s*(?:日|号)?")
_STOP = {
    "这个", "那个", "这样", "那样", "我们", "你们", "他们", "大家", "事情",
    "方案", "问题", "东西", "时候", "一下", "可以", "就是", "然后", "所以",
}


def _resolve_day(text, now):
    """从结论原话里找日期，返回当天 0 点的时间戳；找不到返回 0。"""
    local = time.localtime(now)
    today = time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
    ))
    for word, offset in _REL.items():
        if word in text:
            return today + offset * 86400
    match = _WEEKDAY.search(text)
    if match:
        wanted = _WEEKDAY_NUM.get(match.group(2))
        if wanted is None:
            return 0
        delta = (wanted - local.tm_wday) % 7
        prefix = (match.group(1) or "").strip()
        if prefix == "下":
            delta = delta or 7
        elif prefix not in ("这", "本"):
            delta = delta or 7
        return today + delta * 86400
    match = _DATE.search(text)
    if match:
        try:
            return time.mktime((
                local.tm_year, int(match.group(1)), int(match.group(2)),
                0, 0, 0, 0, 0, -1,
            ))
        except (ValueError, OverflowError):
            return 0
    return 0


def _keywords(text):
    """取判定「后来有没有再提」的词。太泛的词丢掉。"""
    words = []
    for token in insight._tokens(str(text or "")):
        if len(token) < 2 or token in _STOP or token.isdigit():
            continue
        if token not in words:
            words.append(token)
    return words[:8]


def check(store, *, chat_key, now=None, days=60, max_items=MAX_ITEMS):
    """返回 [{text, sender, when, due, status, followup, days_late}]。"""
    from . import decisions

    now = time.time() if now is None else float(now)
    rows = decisions.collect(store, chat_key=chat_key, days=days, now=now, limit=200)
    result = []
    for item in rows:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        due = _resolve_day(text, now)
        if not due:
            continue
        # 「今天定周五发版」里的「今天」是说话时间，不是约定时间。
        sent_at = float(item.get("ts") or 0)
        if due <= sent_at:
            due = followup._resolve_day(text, sent_at) or due
        if due <= sent_at:
            continue
        words = _keywords(text)
        if not words:
            continue
        # 从约定当天 0 点起就算兑现窗口：当天下午说「发版发了」是最正常的
        # 后续，按 due+1 天起算会把它漏掉。
        window_end = due
        follow = []
        try:
            later = store.events_since(
                window_end, chat_key=chat_key, limit=2000, max_chars=200
            )
        except Exception:
            later = []
        for row in later:
            body = str(row.get("text") or "")
            if row.get("role") == "bot":
                continue
            if any(word in body for word in words):
                follow.append({
                    "sender": str(row.get("sender") or "某人"),
                    "text": body[:80],
                    "when": time.strftime(
                        "%m-%d %H:%M", time.localtime(float(row.get("ts") or now))
                    ),
                })
                if len(follow) >= 2:
                    break
        days_late = int((now - due) / 86400)
        if due > now:
            status = "未到"
        elif follow:
            status = "有后续"
        else:
            status = "未见后续"
        result.append({
            "text": text[:100],
            "sender": item.get("sender") or "",
            "when": item.get("when") or "",
            "due": due,
            "due_label": time.strftime("%m-%d", time.localtime(due)),
            "status": status,
            "followup": follow,
            "days_late": max(0, days_late),
        })
    # 最该被提醒的排前面：未见后续、拖得最久。
    order = {"未见后续": 0, "未到": 1, "有后续": 2}
    result.sort(key=lambda row: (order.get(row["status"], 3), -row["days_late"]))
    return result[: max(1, int(max_items or MAX_ITEMS))]


def render(items, limit=6):
    if not items:
        return ""
    lines = ["🧾 约定兑现核查", ""]
    shown = 0
    for item in items:
        if item["status"] == "有后续":
            continue
        shown += 1
        due = item.get("due_label") or ""
        if item["status"] == "未到":
            lines.append(f"- {item['text']}（{due} 还没到）")
        else:
            lines.append(
                f"- {item['text']}（{due} 定的，已经 {item['days_late']} 天没下文）"
            )
        if shown >= limit:
            break
    if shown == 0:
        lines.append("定下来的事后来都有人跟进，没有发现断线的。")
    return "\n".join(lines)
