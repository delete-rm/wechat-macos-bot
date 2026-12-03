"""在微信里用一句人话设提醒：不用打开界面，也不用记格式。

支持的写法（尽量贴近真人说法）：

  提醒我明天下午三点开会
  明天 15:30 提醒我交材料
  30 分钟后提醒我关火
  两小时后叫我收衣服
  周五上午十点提醒我发周报
  12月20号 9点 提醒我抢票

解析刻意保守：没有明确时间就不建提醒（交给普通聊天/模型处理），
时间已经过去也不建，避免「明天」被解析成本周已过的日子。

时间解析和时间格式化都在本机完成，不联网、不花 token。
"""

from __future__ import annotations

import re
import time

_TRIGGER = re.compile(
    r"(?:提醒我|提醒一下|提醒下|叫我|喊我|记得提醒|到点提醒|定时提醒)"
)
# 「30 分钟后」「两小时后」「3 天后」
_REL_AMOUNT = re.compile(
    r"(半|一|二|两|三|四|五|六|七|八|九|十|\d{1,3})\s*个?\s*"
    r"(分钟|分|小时|钟头|天|周|星期)\s*(?:后|以后|之后)"
)
_CN_NUM = {
    "半": 0.5, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_REL_DAY = {"今天": 0, "今晚": 0, "明天": 1, "明晚": 1, "后天": 2, "大后天": 3}
_WEEKDAY = re.compile(r"(下|这|本)?(?:周|星期|礼拜)([一二三四五六日天1-7])")
_DATE = re.compile(r"(\d{1,2})\s*(?:月|/)\s*(\d{1,2})\s*(?:日|号)?")
_HHMM = re.compile(r"(?<!\d)(\d{1,2})\s*[:：]\s*(\d{2})(?!\d)")
_PERIOD = re.compile(r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|半夜)")
_CN_HOUR = re.compile(r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|半夜)?\s*"
                      r"(十[一二]?|[一二三四五六七八九]|\d{1,2})\s*[点時时]"
                      r"(半|一刻|三刻|\d{1,2}\s*分?)?")
_WEEKDAY_NUM = {
    "一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
    "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6,
}


def _num(text):
    if text in _CN_NUM:
        return _CN_NUM[text]
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _hour_value(text):
    value = _num(text)
    if value is not None:
        return int(value)
    if text == "十":
        return 10
    if text.startswith("十"):
        rest = _CN_NUM.get(text[1:])
        return 10 + int(rest) if rest is not None else None
    if text.endswith("十"):
        head = _CN_NUM.get(text[:-1])
        return int(head) * 10 if head is not None else None
    if "十" in text:
        head, _, tail = text.partition("十")
        head_value = _CN_NUM.get(head, 1) if head else 1
        tail_value = _CN_NUM.get(tail, 0) if tail else 0
        return int(head_value) * 10 + int(tail_value)
    return None


def parse_time(text, now=None):
    """返回 (epoch, '说明') 或 (0, '')。只解析一个时间点。"""
    body = str(text or "").strip()
    if not body:
        return 0, ""
    now = time.time() if now is None else float(now)
    local = time.localtime(now)

    # 1) 相对时间：「30 分钟后」「两小时后」「3 天后」
    match = _REL_AMOUNT.search(body)
    if match:
        amount = _num(match.group(1))
        unit = match.group(2)
        if amount:
            seconds = amount * {
                "分钟": 60, "分": 60,
                "小时": 3600, "钟头": 3600,
                "天": 86400,
                "周": 7 * 86400, "星期": 7 * 86400,
            }[unit]
            return now + seconds, f"{match.group(0)}"

    # 2) 先求出「哪一天」（没有就是今天）
    day = None
    day_label = ""
    for word, offset in _REL_DAY.items():
        if word in body:
            day = time.mktime((
                local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
            )) + offset * 86400
            day_label = word
            break
    if day is None:
        match = _WEEKDAY.search(body)
        if match:
            wanted = _WEEKDAY_NUM.get(match.group(2))
            if wanted is not None:
                today = time.mktime((
                    local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
                ))
                delta = (wanted - local.tm_wday) % 7
                prefix = (match.group(1) or "").strip()
                if prefix == "下":
                    delta = delta or 7
                elif prefix not in ("这", "本"):
                    delta = delta or 7
                day = today + delta * 86400
                day_label = match.group(0)
                if day is not None and not re.search(
                    r"[点時时:：]", body
                ):
                    # 「下周三提醒我开会」这种只说了日期、没说时刻的，
                    # 按下午 3 点算——上午太早，晚上又太晚。
                    day = day + 15 * 3600
                    if day <= now:
                        return 0, ""
                    return day, match.group(0)
    if day is None:
        match = _DATE.search(body)
        if match:
            month, date = int(match.group(1)), int(match.group(2))
            try:
                day = time.mktime((
                    local.tm_year, month, date, 0, 0, 0, 0, 0, -1
                ))
            except (ValueError, OverflowError):
                day = None
            if day is not None:
                today = time.mktime((
                    local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
                ))
                if day < today - 86400:
                    try:
                        day = time.mktime((
                            local.tm_year + 1, month, date, 0, 0, 0, 0, 0, -1
                        ))
                    except (ValueError, OverflowError):
                        day = None
                day_label = match.group(0)

    # 3) 再求「几点」
    hour = minute = None
    time_label = ""
    match = _HHMM.search(body)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        time_label = match.group(0)
        # 24 小时制里「3:00」多半是凌晨；但「下午 3:00」要加成 15 点。
    if hour is None:
        match = _CN_HOUR.search(body)
        if match:
            hour = _hour_value(match.group(2))
            tail = (match.group(3) or "").strip()
            if tail == "半":
                minute = 30
            elif tail == "一刻":
                minute = 15
            elif tail == "三刻":
                minute = 45
            elif tail:
                minute = int(re.sub(r"\D", "", tail) or 0)
            else:
                minute = 0
            time_label = match.group(0)
            period = match.group(1) or ""
            if not period:
                # 「下午三点」的「下午」可能写在更前面。
                period = next(
                    (p for p in _PERIOD.findall(body) if p), ""
                )
            if period in ("下午", "傍晚", "晚上", "夜里", "半夜") and hour and hour < 12:
                hour += 12
            elif period == "中午" and hour and hour < 11:
                hour += 12
            elif period == "凌晨" and hour == 12:
                hour = 0
    if hour is None:
        return 0, ""
    # 时间点没有日期时，取「下一个该时刻」：今天已过就顺延到明天。
    if day is None:
        base = time.mktime((
            local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
        ))
        target = base + hour * 3600 + (minute or 0) * 60
        if target <= now + 60:
            target += 86400
        return target, time_label
    target = day + hour * 3600 + (minute or 0) * 60
    if target <= now:
        # 明确说了「今天 9 点」但现在已过，说明用户说错了；不猜，返回 0。
        return 0, ""
    return target, (day_label + " " + time_label).strip()


def _clean_task(text, trigger):
    body = str(text or "")
    body = body[: trigger.start()] + body[trigger.end():]
    body = _REL_AMOUNT.sub(" ", body)
    for word in _REL_DAY:
        body = body.replace(word, " ")
    body = _WEEKDAY.sub(" ", body)
    body = _DATE.sub(" ", body)
    body = _HHMM.sub(" ", body)
    body = _CN_HOUR.sub(" ", body)
    body = re.sub(r"\s+", " ", body).strip(" ，,。.：:、")
    return body[:120]


def parse(text, now=None):
    """返回 {due, task, when, label} 或 None。"""
    raw = str(text or "").strip()
    if not raw or len(raw) > 120:
        return None
    trigger = _TRIGGER.search(raw)
    if not trigger:
        return None
    due, label = parse_time(raw, now=now)
    if not due:
        return None
    task = _clean_task(raw, trigger)
    if not task:
        return None
    return {
        "due": due,
        "task": task,
        "label": label,
        "when": time.strftime("%m-%d %H:%M", time.localtime(due)),
    }


def human_delta(due, now=None):
    """「还有 25 分钟」这种相对说法，用于确认回复。"""
    now = time.time() if now is None else float(now)
    seconds = int(float(due) - now)
    if seconds <= 0:
        return "已到时间"
    if seconds < 3600:
        return f"{max(1, seconds // 60)} 分钟后"
    if seconds < 86400:
        return f"{seconds // 3600} 小时后"
    return f"{seconds // 86400} 天后"
