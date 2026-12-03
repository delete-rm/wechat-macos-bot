"""替你接手：被 @ 时把「群里还没人回的问题」一起带上。

为什么是「被 @ 时」而不是主动插话：

  群里同时有十几个问题没人回是常态，但 bot 主动跳出来逐条回答会刷屏。
  真正需要它接手的时刻，是有人明确 @ 它，说明「轮到你了」。
  这时候把它进来之前漏掉的提问一并交给模型，它就能一次答完，
  而不用等人再重复一遍。

三条约束，避免变成翻旧账：

  1. 只取同一个会话、最近 `handoff_hours` 小时内的提问；
  2. 只取「之后没有任何人接」的（见 inbox.pending 的判定）；
  3. 同一问题只提醒一次，记在 state_dir 里，之后不再注入。

状态文件只存消息 id 和时间，不存正文，体积很小。
"""

from __future__ import annotations

import json
import os
import threading
import time

from . import inbox

MAX_ITEMS = 5
DEFAULT_HOURS = 12
KEEP_SECONDS = 3 * 86400


class HandoffBook:
    """记录已经交给模型接手过的提问 id，避免每轮重复塞进 prompt。"""

    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("seen"), dict):
                return data
        except (OSError, ValueError):
            pass
        return {"seen": {}}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _prune(self, now):
        seen = self.data.get("seen") or {}
        stale = [
            key for key, ts in seen.items()
            if now - float(ts or 0) > KEEP_SECONDS
        ]
        for key in stale:
            seen.pop(key, None)
        self.data["seen"] = seen

    def claim(self, ids, now=None):
        """把还没提醒过的 id 标成已提醒，返回本次真正要用的那些。"""
        now = time.time() if now is None else float(now)
        with self.lock:
            self._prune(now)
            seen = self.data.setdefault("seen", {})
            fresh = []
            for value in ids:
                key = str(value or "")
                if not key or key in seen:
                    continue
                seen[key] = now
                fresh.append(value)
            if fresh:
                self._save()
            return fresh

    def forget(self, ids):
        with self.lock:
            seen = self.data.setdefault("seen", {})
            changed = False
            for value in ids:
                if seen.pop(str(value or ""), None) is not None:
                    changed = True
            if changed:
                self._save()


def collect(store, book, chat_key, *, now=None, hours=DEFAULT_HOURS,
            max_items=MAX_ITEMS):
    """取出该会话里值得接手的提问，并标记为已提醒。返回 (text, items)。"""
    if not chat_key or store is None:
        return "", []
    now = time.time() if now is None else float(now)
    try:
        items = inbox.pending(
            store,
            now=now,
            max_age_hours=max(1, int(hours or DEFAULT_HOURS)),
            max_items=max(1, int(max_items or MAX_ITEMS)),
            chat_key=chat_key,
        )
    except Exception:
        return "", []
    if not items:
        return "", []
    fresh_ids = book.claim([item.get("id") for item in items], now=now) if book else [
        item.get("id") for item in items
    ]
    fresh = set(str(value) for value in fresh_ids)
    items = [item for item in items if str(item.get("id")) in fresh]
    if not items:
        return "", []
    lines = [
        "# 你进来之前，这个群里还没人接的问题",
        "",
        "（下面是别人 @ 你之前就在等的提问。能答就顺带答一句，"
        "答不了就说不知道、别硬编；不要逐条复述原文。）",
        "",
    ]
    for item in items:
        when = item.get("when") or ""
        who = item.get("sender") or "某人"
        age = item.get("age_hours")
        hint = f"{age} 小时前" if age and age >= 1 else "刚才"
        lines.append(f"- {who}（{when or hint}）：{item.get('text') or ''}")
    return "\n".join(lines), items
