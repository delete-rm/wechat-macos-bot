"""定时群周报：每周固定时间把「这个群这周怎么样」发到群里。

和主动插话的区别：这是用户明确配置的定时任务，不是 bot 自己找存在感，
所以默认关闭，开了之后也只在指定群、指定时间发一次。

三条约束：

  1. 按本地日期记账，重启不会重复发；
  2. 过点超过宽限就不补发——周一早上补一份周日没发的周报很怪；
  3. 每个群独立记账，新加的群不会因为别的群发过就被跳过。
"""

from __future__ import annotations

import json
import os
import threading
import time

WEEKDAYS = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
    "周一": 0, "周二": 1, "周三": 2, "周四": 3, "周五": 4, "周六": 5, "周日": 6,
    "星期一": 0, "星期二": 1, "星期三": 2, "星期四": 3, "星期五": 4,
    "星期六": 5, "星期日": 6, "周天": 6, "星期天": 6,
}


def parse_weekday(text, default=6):
    body = str(text or "").strip().lower()
    if body.isdigit():
        value = int(body)
        return value if 0 <= value <= 6 else default
    return WEEKDAYS.get(body, default)


def day_key(when=None):
    return time.strftime(
        "%Y-%m-%d", time.localtime(when if when is not None else time.time())
    )


class WeeklyState:
    """每个群记最后一次发送日期，失败不记，下一分钟还能重试。"""

    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("sent"), dict):
                return data
        except (OSError, ValueError):
            pass
        return {"sent": {}}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def sent_today(self, key, when=None):
        with self.lock:
            return self.data.get("sent", {}).get(str(key)) == day_key(when)

    def mark(self, key, when=None):
        with self.lock:
            sent = self.data.setdefault("sent", {})
            sent[str(key)] = day_key(when)
            # 只保留最近 60 天，避免状态文件无限长。
            cutoff = day_key((when or time.time()) - 60 * 86400)
            self.data["sent"] = {
                name: day for name, day in sent.items() if day >= cutoff
            }
            self._save()


def due(now, weekday, hhmm, grace_minutes=180):
    """现在是不是该发周报。返回 (bool, 距目标分钟)。"""
    from . import night

    hour, minute = night.parse_hhmm(hhmm, (18, 0))
    local = time.localtime(now)
    if local.tm_wday != parse_weekday(weekday):
        return False, -1
    target = hour * 60 + minute
    current = local.tm_hour * 60 + local.tm_min
    delta = current - target
    return 0 <= delta <= max(0, int(grace_minutes)), delta
