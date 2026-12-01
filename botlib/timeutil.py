"""时间戳归一化：本项目同时存在秒和毫秒两种来源。

OneBot 事件里的 `time` 是毫秒（上游 onebot 的 `RawMessage` 这么给，media.py
里也按 `/1000` 用），而 Python 内部一律用 `time.time()` 的秒。

两种混用不会报错，只会静默算错：

  * `RecentLog` 用秒做 TTL，喂进毫秒后 `now - ts` 恒为负数 → 记录永不过期，
    撤回窗口从 120 秒缩成 120 毫秒；
  * 台账 `ts` 直接落毫秒，界面再乘 1000 显示成 5 万年后的时间。

所以所有"跨边界"的地方都过一遍 `to_seconds()`，而不是各自猜单位。
"""

from __future__ import annotations

import time

# 1e11 秒 ≈ 公元 5138 年；比它大只可能是毫秒（2026 年的毫秒约 1.7e12）。
_MS_THRESHOLD = 1e11


def to_seconds(value, default=None):
    """秒/毫秒时间戳 → 秒。取不到值返回 default（默认当前时间）。"""
    if value in (None, ""):
        return time.time() if default is None else default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return time.time() if default is None else default
    if number <= 0:
        return time.time() if default is None else default
    if number >= _MS_THRESHOLD:
        return number / 1000.0
    return number


def now_ms():
    return int(time.time() * 1000)
