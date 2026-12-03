"""群聊洞察：热词、活跃度、关键词订阅。

为什么把这三件事放一起：

  它们都只依赖本地档案里的**原话和时间**，不需要模型，也不需要联网。
  每算一次都是零 token，因此可以在界面里随手刷新，而不是攒成日报才看。

三条设计约束：

  1. 热词按「出现的人」去重，而不是按消息条数。一个人刷屏 50 遍同一个词，
     不该把它顶成全群热词。
  2. 热词要过滤虚词和 bot 自己的话，否则「哈哈哈」「这个」会永远排第一。
  3. 关键词订阅只匹配原话，命中后只通知配置里的管理员，不往群里发。

这里不保存任何状态，全部是只读统计；状态（订阅规则）存在
<state_dir>/watches.json，由 WatchBook 管理。
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid

from . import brain as brain_mod

# 虚词、语气词和聊天里的高频噪声。热词榜不排掉这些就毫无信息量。
STOP = {
    "这个", "那个", "什么", "怎么", "现在", "然后", "所以", "但是", "因为",
    "可以", "不是", "就是", "一个", "一下", "我们", "你们", "他们", "她们",
    "自己", "感觉", "真的", "有点", "还是", "已经", "应该", "可能", "没有",
    "知道", "觉得", "时候", "东西", "事情", "问题", "今天", "明天", "昨天",
    "哈哈", "哈哈哈", "哈哈哈哈", "嘿嘿", "嘻嘻", "嗯嗯", "好的", "收到",
    "谢谢", "早安", "晚安", "在吗", "有人", "不会", "不用", "不要", "这么",
    "那么", "这种", "那种", "的话", "一样", "一直", "其实", "不过", "而且",
}

# 至少两个汉字或一个长度 ≥3 的英文词才进榜：单字统计没有意义。
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]{2,}")
_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9_+#.-]{2,}")


def _tokens(text):
    raw = str(text or "")
    out = set()
    for run in _CJK_RUN.findall(raw):
        # 只用 2~3 字滑窗。4 字窗口会切出「下周三搬」这种跨词碎片，
        # 去重后仍然难看；3 字已经能覆盖「下周三」「报价单」这类常用短语。
        for size in (2, 3):
            for index in range(0, len(run) - size + 1):
                token = run[index:index + size]
                if token not in STOP:
                    out.add(token)
    for word in _WORD.findall(raw):
        if word.lower() not in STOP:
            out.add(word.lower())
    return out


def hotspots(store, *, days=3, limit=24, now=None, chat_key=""):
    """最近几天的群内热词。

    返回 [{word, people, count, sample, last_ts}]，按「用过的人数」排序。
    只统计真人原话：bot 自己的复述会污染榜单。
    """
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days or 3)) * 86400
    rows = store.events_since(since, chat_key=chat_key, limit=20000, max_chars=300)
    stats = {}
    for item in rows:
        if item.get("role") == "bot":
            continue
        text = str(item.get("text") or "")
        if not text or text.startswith("["):
            continue
        who = str(item.get("sender") or item.get("sender_id") or "某人")
        for token in _tokens(text):
            entry = stats.setdefault(token, {
                "word": token,
                "people": set(),
                "count": 0,
                "sample": "",
                "last_ts": 0.0,
            })
            entry["people"].add(who)
            entry["count"] += 1
            ts = float(item.get("ts") or 0)
            if ts >= entry["last_ts"]:
                entry["last_ts"] = ts
                entry["sample"] = text[:80]
    ranked = []
    for entry in stats.values():
        people = len(entry["people"])
        if people < 2:
            continue
        # 人气为主，频次只做温和加权；避免刷屏词压过真正被多人使用的词。
        score = people + math.log1p(entry["count"])
        ranked.append({
            "word": entry["word"],
            "people": people,
            "count": entry["count"],
            "score": round(score, 2),
            "sample": entry["sample"],
            "last_ts": entry["last_ts"],
        })
    # 同分时先处理更长的词，这样「下周三」会先入榜，「周三」「下周」
    # 随后因被包含而淘汰。
    ranked.sort(
        key=lambda row: (row["people"], len(row["word"]), row["count"]),
        reverse=True,
    )
    # 中文滑窗会同时产出「下周三」「周三」「下周」。如果长词的覆盖人数
    # 不少于短词，短词只是同一个词的碎片，去掉；否则保留（可能是两个
    # 不同的说法，比如「服务器」和「服务」各有各的语境）。
    keep = []
    for row in ranked:
        covered = any(
            row["word"] != other["word"]
            and row["word"] in other["word"]
            for other in keep
        )
        if not covered:
            keep.append(row)
    return keep[: max(1, int(limit or 24))]


def pulse(store, *, days=7, now=None):
    """最近几天按小时/按天的活跃度，给界面画一条小脉冲。

    只做聚合，不返回任何聊天内容。空数据返回全 0，不报错。
    """
    now = time.time() if now is None else float(now)
    days = max(1, min(30, int(days or 7)))
    since = now - days * 86400
    rows = store.events_since(since, limit=50000, max_chars=1)
    buckets = [0] * days
    people = [set() for _ in range(days)]
    for item in rows:
        ts = float(item.get("ts") or 0)
        if ts < since:
            continue
        index = min(days - 1, int((ts - since) // 86400))
        buckets[index] += 1
        if item.get("role") != "bot":
            people[index].add(str(item.get("sender") or ""))
    labels = []
    # 最后一格必须是今天，而不是「从 since 起算的第 N 天」。否则窗口跨过
    # 零点时会少掉今天，界面看着像今天没有消息。
    for offset in range(days - 1, -1, -1):
        day = now - offset * 86400
        labels.append(time.strftime("%m-%d", time.localtime(day)))
    return {
        "days": days,
        "counts": buckets,
        "people": [len(group) for group in people],
        "labels": labels,
        "total": sum(buckets),
    }


def timerange_stats(store, *, days=7, now=None, limit=30):
    """按会话统计活跃度：条数、参与人数、最后一条时间。"""
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days or 7)) * 86400
    rows = store.events_since(since, limit=50000, max_chars=1)
    groups = {}
    for item in rows:
        key = str(item.get("chat_key") or "")
        bucket = groups.setdefault(key, {
            "key": key,
            "name": item.get("chat_name") or key,
            "count": 0,
            "people": set(),
            "last_ts": 0.0,
        })
        bucket["count"] += 1
        if item.get("role") != "bot":
            bucket["people"].add(str(item.get("sender") or ""))
        bucket["last_ts"] = max(bucket["last_ts"], float(item.get("ts") or 0))
    out = []
    for bucket in groups.values():
        out.append({
            "key": bucket["key"],
            "name": bucket["name"],
            "count": bucket["count"],
            "people": len(bucket["people"]),
            "last_ts": bucket["last_ts"],
        })
    out.sort(key=lambda row: row["count"], reverse=True)
    return out[: max(1, int(limit or 30))]


# ---------------------------------------------------------------- 关键词订阅


def _match_any(text, terms):
    body = str(text or "").lower()
    return [term for term in terms if term and term.lower() in body]


class WatchBook:
    """关键词订阅：群里提到某个词时私聊提醒管理员。

    只读原话，不触发回复，也不在群里说话。目标固定取 admin_target，
    不接受规则里自定义目标，避免变成转发器。
    """

    def __init__(self, path, clock=None):
        self.path = path
        self._clock = clock or time.time
        self._lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {"items": []}
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return {"items": []}
        return data

    def _save(self, data):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, self.path)

    def add(self, name, terms, chat_key=""):
        words = [str(term).strip() for term in terms if str(term).strip()]
        if not words:
            return None
        entry = {
            "id": uuid.uuid4().hex[:10],
            "name": str(name or words[0])[:40],
            "terms": words[:20],
            "chat_key": str(chat_key or ""),
            "created_at": self._clock(),
            "last_hit": 0,
            "hits": 0,
        }
        with self._lock:
            data = self._load()
            data.setdefault("items", []).append(entry)
            self._save(data)
        return entry

    def remove(self, item_id):
        with self._lock:
            data = self._load()
            before = len(data.get("items") or [])
            data["items"] = [
                item for item in data.get("items") or [] if item.get("id") != item_id
            ]
            if len(data["items"]) == before:
                return False
            self._save(data)
            return True

    def list(self):
        with self._lock:
            return [dict(item) for item in self._load().get("items") or []]

    def mark_hit(self, item_id, when=None):
        with self._lock:
            data = self._load()
            for item in data.get("items") or []:
                if item.get("id") == item_id:
                    item["hits"] = int(item.get("hits") or 0) + 1
                    item["last_hit"] = float(when or self._clock())
                    self._save(data)
                    return True
        return False


def match_watches(watches, chat_key, text):
    """返回这条消息命中的订阅列表。同一会话/全局规则都算。"""
    hits = []
    for watch in watches or []:
        scope = str(watch.get("chat_key") or "")
        if scope and scope != str(chat_key or ""):
            continue
        matched = _match_any(text, watch.get("terms") or [])
        if matched:
            hits.append((watch, matched))
    return hits


def card_prompt(card):
    """把人物卡交给模型做一句话概括时的指令。

    只允许基于材料，不允许补人设。找不到材料时调用方根本不会走到这里。
    """
    lines = [
        "下面是一个人在群里最近说过的话。用两句话说明：他是谁、最近在忙什么。",
        "只依据材料，不确定就写不确定；不要评价性格，不要编造职业或住址。",
        "",
        f"## {card.get('name')}（共 {card.get('total')} 条）",
    ]
    for item in (card.get("recent") or [])[:8]:
        lines.append(f"- {item.get('when')}：{item.get('text')}")
    return "\n".join(lines)


def voice_search(store, query, *, chat_key="", limit=20):
    """语音转写全文检索。

    入站语音会被写成 `[语音] 转写正文`，所以普通检索能命中，但混着
    一堆文字消息。这里只返回语音条目，并按转写正文再次过滤，避免
    「声音」这类词把普通文字也带进来。
    """
    needle = str(query or "").strip()
    items = store.search(needle, chat_key=chat_key, kind="voice", limit=limit)
    if not needle:
        return items
    lowered = needle.lower()
    return [
        item for item in items
        if lowered in str(item.get("text") or "").lower()
    ]


def sticker_search(store, query, *, chat_key="", limit=20):
    """表情包语义反查：按「描述/含义」找发过的表情。

    表情的文本是学到的含义（例如「[表情包] 无语」），所以直接走本地
    二元词索引；只保留 media_kind=sticker 的条目。
    """
    return store.search(
        str(query or "").strip(), chat_key=chat_key, kind="sticker", limit=limit
    )

