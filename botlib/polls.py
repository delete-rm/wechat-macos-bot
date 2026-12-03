"""群投票 / 报名统计：把「同意的扣 1」「A 还是 B」数清楚。

微信群里的投票几乎都不走投票工具，而是一句话：

  「周六去的扣 1」
  「A 方案还是 B 方案，回复字母」
  「1. 周五 2. 周六 3. 都行」

消息一多，发起人只能往上翻着数。这里用本地规则还原：

  1. 找出投票发起句，解析选项（有编号/字母就按选项，没有就是扣 1）；
  2. 只统计发起之后、下一个投票之前、且 2 小时内的短回复；
  3. 同一个人重复回复只算最后一次；
  4. 输出每个选项的人数和名单，以及「还没表态的人」需要调用方提供。

不调模型、不联网。识别不确定时宁可说「没找到投票」，也不编票数。
"""

from __future__ import annotations

import re
import time

MAX_WINDOW = 2 * 3600
MAX_REPLY_CHARS = 40

_AT = re.compile(r"@\S+\s*")
_NOISE = re.compile(r"^\[(?:图片|语音|表情|视频|文件|链接)|^https?://")

_PROMPT = re.compile(
    r"(?:同意|赞成|支持|参加|报名|要来|去的|选的?|投).{0,8}(?:扣|回|打|发|回复)\s*[1１一]|"
    r"(?:扣|回|打|发)\s*[1１一].{0,8}(?:报名|参加|同意|支持|统计)|"
    r"(?:投票|表决|统计一下|接龙)\s*[：:]|"
    r"(?:选|投)\s*[A-Da-d1-9]\s*(?:还是|或|、)\s*[A-Da-d1-9]"
)

# 微信里换行经常被上游压成空格，所以不能只按行解析。选项标记要求
# 出现在开头、空白或标点之后，避免把「3.5 折」拆成选项 3。
_OPTION_SPLIT = re.compile(
    r"(?:^|(?<=[\s：:，,、;；]))([A-Da-d1-9])\s*[.、)）．:：]\s*"
)
_SIMPLE = {
    "yes": re.compile(r"^(?:\+?1|１|一|111+|支持|同意|赞成|参加|报名|去|来|要|✅|👌|🙋)"),
    "no": re.compile(r"^(?:2|２|二|不去|不参加|反对|不同意|不行|没空|❌)"),
    "maybe": re.compile(r"^(?:3|３|三|再看|待定|可能|都行|随便)"),
}
_ACK = re.compile(r"^(?:好的?|收到|嗯+|哦+|OK|ok)[。.!！~～]*$")


def _clean(text):
    return _AT.sub("", str(text or "")).strip()


def is_prompt(text):
    body = _clean(text)
    if not body or len(body) > 200 or _NOISE.match(body):
        return False
    # 多行编号本身就是投票格式，不必再要求「扣 1」之类的提示词。
    if len(parse_options(body)) >= 2:
        return True
    return bool(_PROMPT.search(body))


def parse_options(text):
    """从发起句里解析选项。没有结构化选项时返回空列表。"""
    body = str(text or "")
    matches = list(_OPTION_SPLIT.finditer(body))
    options = []
    for index, match in enumerate(matches):
        label = match.group(1).upper()
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        value = body[start:end].strip(" \t\r\n，,。.；;：:")
        if value and label not in {item["label"] for item in options}:
            options.append({"label": label, "text": value[:24]})
    return options if len(options) >= 2 else []


def _choice(text, options):
    """把一条回复归到某个选项；归不上返回 ""。"""
    body = _clean(text)
    if not body or len(body) > MAX_REPLY_CHARS or _NOISE.match(body) or _ACK.match(body):
        return ""
    if options:
        lowered = body.upper()
        for option in options:
            label = option["label"]
            # 中文没有 \b，不能靠词边界；用「标记后紧跟空白/结尾」判断。
            if re.match(
                rf"^\s*(?:\+?{re.escape(label)}|选\s*{re.escape(label)})(?:\s|$)",
                lowered,
            ):
                return label
            if option["text"] and option["text"] in body:
                return label
        # 「1 周五」这种同时带编号和文字的，上面已经命中；
        # 只回一个「A」也认。
        if len(lowered) <= 3 and lowered[:1] in {item["label"] for item in options}:
            return lowered[:1]
        return ""
    for name, pattern in _SIMPLE.items():
        if pattern.search(body):
            return name
    return ""


def collect(store, *, chat_key="", days=7, now=None, limit=8):
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days or 7)) * 86400
    rows = store.events_since(since, chat_key=chat_key, limit=20000, max_chars=500)
    rows = [
        row for row in sorted(rows, key=lambda item: float(item.get("ts") or 0))
        if row.get("role") != "bot"
    ]
    prompts = []
    for index, item in enumerate(rows):
        text = _clean(item.get("text"))
        if is_prompt(text):
            prompts.append((index, item, parse_options(text)))
    results = []
    for order, (index, item, options) in enumerate(prompts):
        end_index = prompts[order + 1][0] if order + 1 < len(prompts) else len(rows)
        start = float(item.get("ts") or 0)
        end = min(start + MAX_WINDOW, now)
        votes = {}
        for later in rows[index + 1:end_index]:
            stamp = float(later.get("ts") or 0)
            if stamp > end:
                break
            who = str(later.get("sender") or "")
            if not who:
                continue
            choice = _choice(later.get("text"), options)
            if not choice:
                continue
            votes[who] = choice
        if options:
            labels = [(opt["label"], opt["text"]) for opt in options]
        else:
            labels = [("yes", "同意/报名"), ("no", "反对/不去"), ("maybe", "待定")]
        buckets = []
        for label, name in labels:
            people = sorted(who for who, choice in votes.items() if choice == label)
            buckets.append({
                "label": label,
                "text": name,
                "count": len(people),
                "people": people,
            })
        results.append({
            "chat_key": item.get("chat_key") or chat_key,
            "prompt": _clean(item.get("text"))[:120],
            "sender": str(item.get("sender") or ""),
            "ts": start,
            "when": time.strftime("%m-%d %H:%M", time.localtime(start)),
            "options": options,
            "buckets": buckets,
            "total": len(votes),
        })
    results.sort(key=lambda row: row["ts"], reverse=True)
    return results[: max(1, int(limit or 8))]


def render(result, limit_people=8):
    if not result:
        return ""
    lines = [
        f"{result['when']} {result['sender']} 发起的：{result['prompt']}",
        f"共 {result['total']} 人表态。",
    ]
    for bucket in result["buckets"]:
        head = f"- {bucket['text']}（{bucket['count']}）"
        people = bucket["people"]
        if people:
            shown = "、".join(people[:limit_people])
            if len(people) > limit_people:
                shown += f" 等 {len(people)} 人"
            head += "：" + shown
        lines.append(head)
    return "\n".join(lines)


def latest(store, *, chat_key="", now=None, days=7):
    rows = collect(store, chat_key=chat_key, days=days, now=now, limit=1)
    return rows[0] if rows else None
