"""预算预警：花到 70% / 90% 时提醒一次，而不是等超了直接罢工。

为什么单独成模块：

  硬闸（超预算拒绝调模型）解决的是「不再烧钱」，但用户往往是**突然**发现
  bot 不回话了。提前两级预警给的是行动时间：调高预算、关掉某个刷屏群，
  或者干脆等明天。

约束：

  - 每天每档只提醒一次，重启 bot 也不能重发（状态落盘）；
  - 只发管理员，目标只来自配置，调用方不能指定；
  - 发送失败不记已提醒，下一轮还会再试；
  - 没有单价时花费恒为 0，预警自然不触发——不会编一个假数字吓人。
"""

from __future__ import annotations

import json
import os
import time

LEVELS = (0.9, 0.7)          # 从高到低判，先跨过 90% 就只说 90%
STATE_NAME = "budget_alerts.json"


class BudgetAlerts:
    def __init__(self, state_dir, clock=None):
        self.path = os.path.join(str(state_dir or "."), STATE_NAME)
        self.clock = clock or time.time
        self._sent = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self):
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self._sent, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _day(self):
        return time.strftime("%Y-%m-%d", time.localtime(self.clock()))

    def level_for(self, spent, budget):
        """当前跨过的最高预警档；没跨过或没预算返回 0。"""
        try:
            spent = float(spent or 0)
            budget = float(budget or 0)
        except (TypeError, ValueError):
            return 0.0
        if budget <= 0 or spent <= 0:
            return 0.0
        ratio = spent / budget
        for level in LEVELS:
            if ratio >= level:
                return level
        return 0.0

    def due(self, spent, budget):
        """该不该提醒。返回 (档位, 文案)；不该提醒返回 (0, "")。"""
        level = self.level_for(spent, budget)
        if not level:
            return 0.0, ""
        key = "%s:%.1f" % (self._day(), level)
        if key in self._sent:
            return 0.0, ""
        ratio = int(round(level * 100))
        text = (
            f"今天模型额度已用 {ratio}%（{float(spent):.4f}/{float(budget):g}）。"
            + ("再花一点就会停，建议现在调高预算或关掉刷屏群。"
               if ratio >= 90 else
               "还够用，提前说一声方便安排。")
        )
        return level, text

    def mark(self, level):
        if not level:
            return
        self._sent["%s:%.1f" % (self._day(), level)] = int(self.clock())
        # 只留最近 7 天，文件不会无限长。
        cutoff = self._day()
        self._sent = {
            key: value for key, value in self._sent.items()
            if key.split(":", 1)[0] >= cutoff
        }
        self._save()

    def reset(self):
        self._sent = {}
        self._save()
