"""每轮回复的上下文构成与耗时透视。

为什么需要：

  「这条回复怎么这么贵」「为什么它没提到我昨天说的话」——用量账本只能回答
  「这一次花了多少」，回答不了「花在哪」。上下文里同时有记忆、画像、事实、
  速览、检索摘录、历史窗口、OCR 附注和图片，任何一块失控都会悄悄吃掉预算。

这里的做法：

  - 只记录**长度和条目数**，不落任何正文，因此可以放心留在本地；
  - 每轮回写一行 JSONL 到 `state_dir/trace.jsonl`，环形裁剪到 2000 行；
  - 同时给出各阶段耗时（拼上下文 / 调模型 / 出站清洗），慢在哪一眼可见；
  - 全部计算都是 O(块数)，对回复延迟的影响可以忽略。

设计边界：这是观察层，不是决策层。任何异常都必须吞掉，绝不能因为统计
失败而让一条回复发不出去。
"""

from __future__ import annotations

import json
import os
import threading
import time

MAX_LINES = 2000
MAX_KEEP = 400

_LOCK = threading.Lock()


def _size(value):
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        total = 0
        for item in value:
            if isinstance(item, dict):
                total += _size(item.get("text") or "")
            else:
                total += _size(item)
        return total
    return 0


def prompt_blocks(*, persona="", extra_persona="", who_text="", memory_text="",
                  profile_text="", facts_text="", glance_text="", archive_text="",
                  earlier_text="", history_chars=0, incoming="", notes=(), images=0):
    """把一轮 prompt 拆成可读的构成表。返回值只含长度，不含正文。"""
    system_chars = _size(persona) + _size(extra_persona)
    blocks = [
        ("人设", system_chars),
        ("谁是谁", _size(who_text)),
        ("记忆", _size(memory_text)),
        ("画像", _size(profile_text)),
        ("事实", _size(facts_text)),
        ("速览", _size(glance_text)),
        ("检索", _size(archive_text)),
        ("早前摘要", _size(earlier_text)),
        ("历史", int(history_chars or 0)),
        ("本轮消息", _size(incoming)),
        ("媒体附注", _size(list(notes or ()))),
    ]
    total = sum(chars for _label, chars in blocks)
    return {
        "blocks": [
            {"label": label, "chars": chars}
            for label, chars in blocks if chars > 0
        ],
        "total_chars": total,
        "images": int(images or 0),
        # 粗略 token 估算：中文约 1 字 1 token，英文约 4 字符 1 token。
        # 这里只用于「哪一块占大头」的相对比较，不用于计费。
        "approx_tokens": int(total / 1.6),
    }


class Trace:
    """环形追加的轮次记录。任何 IO 失败都静默放弃。"""

    def __init__(self, path):
        self.path = str(path)
        self._lock = threading.Lock()

    def add(self, record):
        if not isinstance(record, dict):
            return
        record = dict(record)
        record.setdefault("ts", time.time())
        try:
            os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
            with self._lock:
                with open(self.path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._trim_locked()
        except OSError:
            return

    def _trim_locked(self):
        try:
            if os.path.getsize(self.path) < 400 * 1024:
                return
            with open(self.path, encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError:
            return
        if len(lines) <= MAX_LINES:
            return
        keep = lines[-MAX_KEEP:]
        temp = self.path + ".tmp"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                handle.writelines(keep)
            os.replace(temp, self.path)
        except OSError:
            return

    def recent(self, limit=40):
        try:
            with open(self.path, encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError:
            return []
        out = []
        for line in lines[-max(1, min(500, int(limit or 40))):]:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                out.append(item)
        out.reverse()
        return out

    def summary(self, limit=200):
        """最近若干轮的均值：哪一块最占地方、模型平均多久。"""
        rows = self.recent(limit)
        if not rows:
            return {"turns": 0}
        totals = {}
        latencies = []
        for row in rows:
            for block in row.get("blocks") or []:
                label = str(block.get("label") or "")
                totals[label] = totals.get(label, 0) + int(block.get("chars") or 0)
            if row.get("model_ms"):
                latencies.append(float(row["model_ms"]))
        turns = len(rows)
        avg = {label: round(chars / turns) for label, chars in totals.items()}
        return {
            "turns": turns,
            "avg_chars": round(sum(avg.values()) / 1) if avg else 0,
            "avg_blocks": avg,
            "avg_model_ms": round(sum(latencies) / len(latencies)) if latencies else 0,
            "slowest_ms": round(max(latencies)) if latencies else 0,
        }

    def clear(self):
        try:
            with self._lock:
                open(self.path, "w", encoding="utf-8").close()
            return True
        except OSError:
            return False
