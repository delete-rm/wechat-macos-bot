"""语音周报：把一周的语音转写和情绪汇成一段给人看的总结。

数据来源是对话台账（transcript/*.jsonl）里带 voice 字段的记录——
bot 每发一条语音回复都会记一条，`voice` 里带秒数和音色。入站语音的
转写和情绪记在消息里，但台账只存文本，所以周报从两条路取数：

  1. 出站：台账 bot 行的 voice.seconds / voice.voice_id
  2. 入站：events.jsonl 里 eventsig 记录的语音元数据（如果有）

刻意不引 LLM：周报是"我这一周说了多少、听上去怎么样"的客观汇总，
让模型重新叙述一遍既费 token 又容易编。真正需要主观解读时，GUI 会把
这份汇总交给模型写成一段话（可选）。
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter

WEEK_SECONDS = 7 * 24 * 3600


def _iter_jsonl(path):
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return


def collect(state_dir, now=None, days=7):
    """扫台账，汇总最近 days 天的语音使用情况。"""
    now = now if now is not None else time.time()
    since = now - days * 24 * 3600
    directory = os.path.join(state_dir, "transcript")
    if not os.path.isdir(directory):
        return {"days": days, "chats": [], "totals": _empty_totals()}

    chats = {}
    for name in os.listdir(directory):
        if not name.endswith(".jsonl"):
            continue
        key = name[:-6].replace("_", ":", 1) if "_" in name else name[:-6]
        for row in _iter_jsonl(os.path.join(directory, name)):
            ts = _as_time(row.get("ts"))
            if not ts or ts < since:
                continue
            voice = row.get("voice")
            if not isinstance(voice, dict):
                continue
            entry = chats.setdefault(key, _empty_chat(key))
            entry["count"] += 1
            try:
                entry["seconds"] += float(voice.get("seconds") or 0)
            except (TypeError, ValueError):
                pass
            voice_id = str(voice.get("voice_id") or "")
            if voice_id:
                entry["voices"][voice_id] += 1
            backend = str(voice.get("backend") or "")
            if backend:
                entry["backends"][backend] += 1
            last = str(row.get("last_text") or row.get("text") or "")
            if last:
                entry["last_text"] = last[:60]
            entry["last_ts"] = max(entry["last_ts"], ts)

    out = []
    for key, entry in chats.items():
        out.append({
            "key": key,
            "count": entry["count"],
            "seconds": round(entry["seconds"], 1),
            "voices": dict(entry["voices"]),
            "backends": dict(entry["backends"]),
            "last_text": entry["last_text"],
            "last_ts": entry["last_ts"],
        })
    out.sort(key=lambda item: item["count"], reverse=True)
    return {"days": days, "since": since, "chats": out, "totals": _totals(out)}


def _as_time(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _empty_totals():
    return {"chats": 0, "count": 0, "seconds": 0.0, "voices": {}, "backends": {}}


def _empty_chat(key):
    return {
        "key": key,
        "count": 0,
        "seconds": 0.0,
        "voices": Counter(),
        "backends": Counter(),
        "last_text": "",
        "last_ts": 0.0,
    }


def _totals(chats):
    voices, backends = Counter(), Counter()
    total = _empty_totals()
    for item in chats:
        total["count"] += item["count"]
        total["seconds"] += item["seconds"]
        voices.update(item["voices"])
        backends.update(item["backends"])
    total["chats"] = len(chats)
    total["voices"] = dict(voices)
    total["backends"] = dict(backends)
    total["seconds"] = round(total["seconds"], 1)
    return total


def render_text(report, chat_names=None):
    """把周报渲染成一段中文，给 GUI 直接展示或贴进 prompt。"""
    names = chat_names or {}
    total = report.get("totals") or {}
    lines = [
        "最近 %d 天，bot 一共发了 %d 条语音，累计 %.0f 秒（约 %.1f 分钟）。"
        % (report.get("days", 7), total.get("count", 0),
           total.get("seconds", 0), total.get("seconds", 0) / 60.0),
    ]
    chats = report.get("chats") or []
    if not chats:
        lines.append("这周还没有语音记录。")
        return "\n".join(lines)
    for item in chats[:5]:
        label = names.get(item["key"]) or item["key"]
        lines.append(
            "· %s：%d 条，%.0f 秒" % (label, item["count"], item["seconds"])
        )
        if item.get("last_text"):
            lines.append("  最后一句：%s" % item["last_text"])
    return "\n".join(lines)
