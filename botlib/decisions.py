"""群决策账本：从聊天里找出「定了什么」，而不是只找「答应了什么」。

followup 记的是「我明天发你」这类**承诺**，decisions 记的是
「那就定周五发版」「就按 A 方案来」这类**结论**。两者容易混：

  承诺 → 有明确责任人、有截止时间，到期要追问；
  结论 → 可能谁都不用做，但以后会反复被问「上次到底定的啥」。

实现上不调模型、不另存数据库，直接从本地档案按时间扫描：

  1. 命中明确的定论句式（定了/就按/结论是/最终选）；
  2. 去掉疑问句（「定了吗」不是结论）；
  3. 同一句话被多人重复时合并，保留最早一次；
  4. 之后 15 分钟内有**另一个人**说「好/行/可以/同意」，标记为已确认。

所以它不会把「我觉得可以定一下」这种讨论中的话当成最终决定。
"""

from __future__ import annotations

import re
import time

from . import insight

MAX_DECISIONS = 40
CONFIRM_WINDOW = 15 * 60

# 只保留带「定论」意味的句式。刻意避开「要不要定」「定不定」这类问句，
# 它们会在后面被疑问句过滤掉。
_PATTERNS = (
    # 「那就定周五发版」和「那就定了周五发版」都要认，但不能把
    # 「定一下方案」「定不定」这种还没拍板的话算成结论。
    re.compile(
        r"(?:那就|那|咱们|我们|这边)?(?:定|决定|确定)(?:了|下来|好啦|好)?"
        r"\s*[：:，,]?\s*((?!(?:一下|不|没|吗|呢|吧)).{2,60})"
    ),
    re.compile(r"就按\s*(.{2,50}?)\s*(?:来|办|执行|走|做)"),
    re.compile(r"(?:最终|最后)(?:选|用|定)(?:了|的是)?\s*(.{2,50})"),
    re.compile(r"结论(?:是|就是)\s*[：:，,]?\s*(.{2,60})"),
)

_QUESTION = re.compile(r"[?？]\s*$|(?:吗|呢|么|不)\s*[?？]?\s*$")
_CONFIRM = re.compile(
    r"^(?:好|行|可以|没问题|同意|支持|赞成|OK|ok|Ok|👌|收到|就这么办|那就这样)[。.!！~～]*$"
)
_NOISE = re.compile(r"^\[(?:图片|语音|表情|视频|文件|链接)")


def _clean(text):
    body = re.sub(r"@\S+\s*", "", str(text or "")).strip()
    return body[:200]


def _candidate(text):
    """返回 (结论正文, 命中句式) 或 ("", "")。"""
    body = _clean(text)
    if not body or _NOISE.match(body) or _QUESTION.search(body):
        return "", ""
    # 超过 80 字多半是在解释背景，不是在宣布结论。
    if len(body) > 80:
        return "", ""
    for pattern in _PATTERNS:
        match = pattern.search(body)
        if match:
            value = match.group(1).strip(" ，,。.；;：:")
            if len(value) >= 2:
                return value, match.group(0)[:24]
    return "", ""


def collect(store, *, chat_key="", days=30, limit=MAX_DECISIONS, now=None):
    """扫最近 N 天，返回结论列表（最新在前）。

    返回项：{text, sender, ts, when, confirmed, confirmers, raw}
    """
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days or 30)) * 86400
    rows = store.events_since(since, chat_key=chat_key, limit=20000, max_chars=300)
    rows = sorted(
        (row for row in rows if row.get("role") != "bot"),
        key=lambda row: float(row.get("ts") or 0),
    )
    found = []
    seen = {}
    for index, item in enumerate(rows):
        text = _clean(item.get("text"))
        if not text or _NOISE.match(text):
            continue
        value, pattern = _candidate(text)
        if not value:
            continue
        key = re.sub(r"\s+", "", value)
        stamp = float(item.get("ts") or 0)
        sender = str(item.get("sender") or "某人")
        if key in seen:
            entry = seen[key]
            # 同一结论被第二个人复述，说明不是一个人的自言自语。
            if sender not in entry["senders"]:
                entry["senders"].append(sender)
            continue
        entry = {
            "text": value,
            "pattern": pattern,
            "senders": [sender],
            "ts": stamp,
            "raw": text[:120],
            "confirmed": False,
            "confirmers": [],
        }
        seen[key] = entry
        found.append((index, entry))

    # 确认：结论之后 15 分钟内，另一个人的短肯定。
    for index, entry in found:
        if entry["confirmed"]:
            continue
        end = float(entry["ts"]) + CONFIRM_WINDOW
        for later in rows[index + 1:]:
            stamp = float(later.get("ts") or 0)
            if stamp > end:
                break
            who = str(later.get("sender") or "")
            if not who or who in entry["senders"]:
                continue
            if _CONFIRM.match(_clean(later.get("text"))):
                entry["confirmed"] = True
                entry["confirmers"].append(who)

    result = []
    for _index, entry in found:
        result.append({
            "text": entry["text"],
            "senders": entry["senders"],
            "sender": entry["senders"][0],
            "ts": entry["ts"],
            "when": time.strftime("%m-%d %H:%M", time.localtime(entry["ts"])),
            "confirmed": entry["confirmed"],
            "confirmers": entry["confirmers"],
            "raw": entry["raw"],
        })
    result.sort(key=lambda row: row["ts"], reverse=True)
    return result[: max(1, int(limit or MAX_DECISIONS))]


def render(items, chat_name="", limit=5):
    if not items:
        return "这个会话还没有记到明确的结论。"
    lines = []
    if chat_name:
        lines.append(f"{chat_name} 最近的结论：")
    for item in items[:limit]:
        mark = "已确认" if item.get("confirmed") else "待确认"
        who = "、".join(item.get("senders") or [])[:20]
        lines.append(f"- {item['when']} {who}：{item['text']}（{mark}）")
    if len(items) > limit:
        lines.append(f"……另有 {len(items) - limit} 条，在管理界面的「决策账本」里看。")
    return "\n".join(lines)


def relevant(store, query, *, chat_key="", days=90, limit=5, now=None):
    """按关键词找相关结论，用于「上次说的报价那事定了吗」。"""
    tokens = set(insight._tokens(str(query or "")))
    if not tokens:
        return []
    hits = []
    for item in collect(store, chat_key=chat_key, days=days, limit=400, now=now):
        words = set(insight._tokens(item["text"]))
        overlap = len(tokens & words)
        if overlap:
            hits.append((overlap, item))
    hits.sort(key=lambda pair: (pair[0], pair[1]["ts"]), reverse=True)
    return [item for _score, item in hits[: max(1, int(limit or 5))]]


# 时间/数量这类「可变量」在比较结论时要先剥掉：
# 「周五发版」和「周四发版」主题相同、内容相反，正是要抓的反转；
# 如果直接比二元词，重叠只有「发版」一个，反而会被判成不相关。
_VARIABLE = re.compile(
    r"(?:周|星期|礼拜)[一二三四五六日天]|"
    r"\d{1,2}\s*(?:月|日|号|点|分|时|天|周)|"
    r"(?:今天|明天|后天|大后天|昨天|前天|上午|下午|中午|晚上|早上|凌晨|今晚|明早)|"
    r"[一二三四五六七八九十百千万两]+(?:点|号|天|周|月|日|个)"
)
_GENERIC = {
    "我们", "你们", "他们", "这个", "那个", "一下", "可以", "就是",
    "决定", "确定", "结论", "最终", "最后", "方案", "事情", "问题",
}


def skeleton(text):
    """把结论削成「主题骨架」：去掉时间和数量，只留事情本身。"""
    body = _VARIABLE.sub("", str(text or ""))
    body = re.sub(r"[\s，,。.；;：:、]", "", body)
    return body


def conflicts(store, *, chat_key="", days=90, limit=10, now=None):
    """找出同一会话里前后不一致的结论。

    只报「主题骨架相同、但完整说法不同」的成对结论，并且要求两次之间
    至少隔 30 分钟（同一场讨论里的口头修正不算反转）。

    返回 [{before, after, topic, gap_hours}]，按时间倒序。
    """
    items = collect(store, chat_key=chat_key, days=days, limit=400, now=now)
    items = sorted(items, key=lambda item: item["ts"])
    found = []
    for index, later in enumerate(items):
        key = skeleton(later["text"])
        if len(key) < 2:
            continue
        for earlier in items[:index]:
            if later["ts"] - earlier["ts"] < 30 * 60:
                continue
            if skeleton(earlier["text"]) != key:
                continue
            if re.sub(r"\s+", "", earlier["text"]) == re.sub(r"\s+", "", later["text"]):
                continue
            found.append({
                "topic": key[:24],
                "before": earlier,
                "after": later,
                "gap_hours": round((later["ts"] - earlier["ts"]) / 3600, 1),
                "confidence": "高" if (earlier["confirmed"] and later["confirmed"]) else "中",
            })
            break
    found.sort(key=lambda item: item["after"]["ts"], reverse=True)
    return found[: max(1, int(limit or 10))]


def render_conflicts(items, limit=5):
    if not items:
        return "没有发现前后不一致的结论。"
    lines = ["发现这几处可能改过口："]
    for item in items[:limit]:
        before, after = item["before"], item["after"]
        lines.append(
            f"- {item['topic']}：{before['when']} 说「{before['text']}」，"
            f"后来 {after['when']} 改成「{after['text']}」（{item['confidence']}）"
        )
    return "\n".join(lines)
