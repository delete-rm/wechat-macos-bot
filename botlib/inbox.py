"""未回复队列：找出「别人在等你回，但一直没人接」的消息。

为什么值得单独做：

  群聊里 bot 只在被 @ 时说话，私聊也可能因为冷却、断线、没 seed 而漏掉。
  用户真正焦虑的不是「聊了什么」，而是「我是不是漏了谁的提问」。

判定刻意保守，宁可少报：

  - 只算提问或明确请求（问号、能不能、帮我、麻烦你…）；
  - 同会话之后只要出现过 bot 或本人的消息，就算已接上；
  - 排除 bot 自己的消息、系统消息和纯媒体占位；
  - 超过 `max_age_hours` 的旧问题不再提醒（翻旧账很烦）。

不写状态，纯按档案现算；每次打开界面都是最新的。
"""

from __future__ import annotations

import re
import time

ASK = re.compile(
    r"([？?]|吗|呢|能不能|可不可以|有没有|要不要|什么时候|怎么办|"
    r"帮我|麻烦你|请问|求问|有空吗|在吗|方便吗|可以吗|行不行)"
)
NOT_ASK = re.compile(r"(哈哈哈|哈哈|好的|收到|谢谢|晚安|早安|没事|不用了)")
# 链接本体不算提问：`?utm_source=` 里的问号会把纯链接误判成「在问你」。
_URL = re.compile(r"https?://\S+", re.I)

# 群里「哈哈」「收到」「+1」不是回答，不能把提问标记成已接上。
# 之前的实现只要别人说一句话就算 answered，群里问题几乎从不进队列。
_TRIVIAL = re.compile(
    r"^(?:哈+|呵+|嘿+|嗯+|哦+|啊+|好+|收到|ok|OK|1|\+1|赞|牛|厉害了|笑死|"
    r"\[[^\]]{1,8}\]|[🤣😂😄😁👍🙏]+)[\s!！。.~～]*$"
)


def _substantive(text):
    """这条消息是否像「真的接上了话」。"""
    body = str(text or "").strip()
    if len(body) < 4:
        return False
    return not _TRIVIAL.match(body)


def is_ask(text):
    body = str(text or "").strip()
    if not body or len(body) > 300:
        return False
    # 先把链接挖掉再判断；整条只剩链接时直接不算提问。
    body = _URL.sub(" ", body).strip()
    if not body:
        return False
    if NOT_ASK.search(body):
        return False
    return bool(ASK.search(body))


def pending(store, *, now=None, max_age_hours=48, max_items=40, chat_key="",
            exclude_ids=None):
    """返回还没被接上的提问，按时间正序（最早的先处理）。"""
    now = time.time() if now is None else float(now)
    since = now - max(1, int(max_age_hours or 48)) * 3600
    skip = set()
    for value in exclude_ids or []:
        if value:
            skip.add(str(value))
    rows = store.events_since(since, chat_key=chat_key, limit=6000, max_chars=300)
    result = []
    for index, item in enumerate(rows):
        if str(item.get("id") or "") in skip:
            continue
        if item.get("role") == "bot":
            continue
        text = str(item.get("text") or "")
        if not text or text.startswith("["):
            continue
        if not is_ask(text):
            continue
        ts = float(item.get("ts") or 0)
        key = str(item.get("chat_key") or "")
        # 提问之后**别人**说过话（或 bot 回了），就算接上了。
        # 只看 bot 会漏掉「小夏已经替我答了」的情况；把提问者自己的
        # 连续补充也算进来又会把追问误判成已回复，所以要求发送者不同。
        who = str(item.get("sender") or "")
        answered = False
        for later in rows[index + 1:]:
            if later.get("chat_key") != key:
                continue
            later_ts = float(later.get("ts") or 0)
            if later_ts < ts:
                continue
            later_sender = str(later.get("sender") or "")
            if later.get("role") == "bot":
                answered = True
                break
            if later_sender == who:
                continue
            # 群里被刷屏时，「哈哈」「收到」不构成回答。但直接点名提问者
            # 或贴文件/图片，即使很短也算真的接上了。
            later_text = str(later.get("text") or "")
            if (
                _substantive(later_text)
                or (who and who in later_text)
                or later_text.startswith("[")
            ):
                answered = True
                break
        if answered:
            continue
        age = now - ts
        if age > max_age_hours * 3600:
            continue
        result.append({
            "id": item.get("id"),
            "chat_key": key,
            "chat_name": item.get("chat_name") or key,
            "sender": item.get("sender") or "某人",
            "text": text[:200],
            "ts": ts,
            "when": item.get("when") or "",
            "age_hours": round(age / 3600, 1),
            "is_group": key.startswith("group:"),
        })
    result.sort(key=lambda row: row["ts"])
    return result[: max(1, int(max_items or 40))]


def summary_text(items):
    """压成一条通知。"""
    if not items:
        return ""
    lines = [f"有 {len(items)} 条可能还没回："]
    for item in items[:6]:
        lines.append(
            f"- {item.get('when', '')} {item.get('chat_name', '')} "
            f"{item.get('sender', '')}：{item.get('text', '')}"
        )
    return "\n".join(lines)

