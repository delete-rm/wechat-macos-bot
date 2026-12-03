"""评评理：两个人各说各话时，把事实和分歧摊开，不站队。

群里吵架最常见的结果是双方都在输出情绪，没人把「你到底在说什么」
对齐清楚。这里不判谁对，只做三件事：

  1. 把最近一段时间里双方各自的原话抽出来（只引用，不改写）；
  2. 找出两边的共同点和真正的分歧点（按词重叠 + 时间顺序）；
  3. 给一句「下一步建议怎么谈」，避免继续对喷。

只读本地档案，输出有长度上限。可选让模型润色，但默认纯本地。
"""

from __future__ import annotations

import re
import time

from . import insight

MAX_EACH = 4
MAX_LINE = 100
_WINDOW_HOURS = 24


def _clean(text):
    body = str(text or "").strip()
    body = re.sub(r"\[(?:图片|语音|表情|视频|文件|链接)\]", "", body)
    return " ".join(body.split())


def _useful(text):
    body = _clean(text)
    if len(body) < 6 or len(body) > 300:
        return False
    if body.startswith("http"):
        return False
    return True


def gather(store, chat_key, people, *, hours=_WINDOW_HOURS, now=None, limit_each=MAX_EACH):
    """按人取最近原话。people 是 [(label, sender_key)]。"""
    now = time.time() if now is None else float(now)
    since = now - max(1, int(hours)) * 3600
    rows = store.events_since(since, chat_key=chat_key, limit=4000, max_chars=400)
    rows = sorted(rows, key=lambda row: float(row.get("ts") or 0))
    result = {}
    for label, who in people:
        picked = [
            row for row in rows
            if str(row.get("sender") or "") == str(who) and _useful(row.get("text"))
        ]
        result[label] = picked[-max(1, int(limit_each)):]
    return result, rows


def _common_and_split(left, right):
    left_words = set()
    right_words = set()
    for row in left:
        left_words.update(insight._tokens(_clean(row.get("text"))))
    for row in right:
        right_words.update(insight._tokens(_clean(row.get("text"))))
    common = sorted(left_words & right_words)
    split = sorted(left_words ^ right_words)
    # 只留长度 >= 2 的词，单字噪声太大。
    common = [w for w in common if len(w) >= 2][:8]
    split = [w for w in split if len(w) >= 2][:10]
    return common, split


def render(left_label, right_label, left, right, *, limit_each=MAX_EACH):
    if not left and not right:
        return "这两个人最近都没有留下可引用的原话，先让他们各自说一句。"
    lines = ["🧭 把两边的话摊开看（不判对错）", ""]
    for label, rows in ((left_label, left), (right_label, right)):
        lines.append(f"【{label}】最近说的：")
        if not rows:
            lines.append("- 这段时间没有留下可引用的原话。")
        for row in rows[-max(1, int(limit_each)):]:
            when = time.strftime("%m-%d %H:%M", time.localtime(float(row.get("ts") or 0)))
            lines.append(f"- {when}：{_clean(row.get('text'))[:MAX_LINE]}")
        lines.append("")
    common, split = _common_and_split(left, right)
    if common:
        lines.append("两边都在说的：" + "、".join(common))
    if split:
        lines.append("只有一边提到的：" + "、".join(split))
    lines.append("")
    lines.append("建议先对齐一个具体问题再谈，别翻旧账。")
    return "\n".join(lines)


_ASK = re.compile(
    r"(?:评评理|评个理|谁对谁错|谁有理|帮我们评评|分析一下(?:我们|他俩|他们))"
)


def parse_request(text):
    """从「帮我评评理 @小王 @小李」里认出要评的两个人。"""
    body = str(text or "")
    if not _ASK.search(body):
        return None
    names = re.findall(r"@([^\s@，,。:：]{1,20})", body)
    # 去重保序
    seen = []
    for name in names:
        name = name.strip()
        if name and name not in seen:
            seen.append(name)
    if len(seen) < 2:
        return None
    return seen[:2]
