"""群聊情商守卫、多模态回复策略与自然事件跟进辅助。

目标：让机器人不再“固定概率乱插嘴、永远干巴巴发纯文本”，而是：
  1. 避让冲突/私密倾诉：群里有人在吵架或倾诉隐私伤心事时，主动插话保持安静，
     除非被直接 @；
  2. 决定自然模态：什么时候顺手带一张已学会的原生表情包、什么时候发卡片图、
     什么时候回一条短语音；
  3. 识别值得温和跟进的生活事件（面试/看病/答辩/出差），生成不生硬的关心话术。
"""

from __future__ import annotations

import re

# 冲突/吵架/敏感倾诉信号：主动插话（非被 @）时应当礼貌闭嘴。
_CONFLICT_RE = re.compile(
    r"(滚出去|闭嘴|有病吧|神经病|傻逼|智障|别逼我|撕破脸|绝交|拉黑|退群|"
    r"吵架|分手|离婚|去世|走了|葬礼|抑郁|崩溃了|受不了了|哭死了|借钱|欠钱不还)"
)

# 用户显式要求“发语音/念出来”或“做成卡片图/发张图”。
_VOICE_ASK_RE = re.compile(r"(发个?语音|用语音|语音说|语音回复|念出来|读给我听)")
_CARD_ASK_RE = re.compile(r"(做成?图|发张?图|卡片图|生成卡片|画张?卡片|转成图|图片总结)")

# 情绪关键词 → 表情包匹配词（用来在 StickerBook 里挑最贴切的一张已学表情）。
_MOOD_STICKER_HINTS = (
    (re.compile(r"(哈哈|笑死|离谱|乐了|绷不住|牛逼|绝了|666)"), ("笑", "哈哈", "狗头", "赞")),
    (re.compile(r"(谢谢|感谢|辛苦|多谢|帮大忙)"), ("谢", "比心", "玫瑰", "抱拳")),
    (re.compile(r"(加油|冲|稳了|祝你|好运)"), ("加油", "赞", "冲", "比心")),
    (re.compile(r"(难过|委屈|累了|好累|心疼|抱抱|摸摸)"), ("抱抱", "摸摸", "安慰", "乖")),
    (re.compile(r"(惊了|卧槽|离大谱|震惊|居然)"), ("震惊", "吃瓜", "惊", "捂脸")),
)

# 情感/生活事件跟进补充（配合 followup.py 生成自然的“事后轻问一句”）。
_LIFE_EVENT_RE = re.compile(
    r"(面试|答辩|看病|复诊|手术|体检|考试|驾照|路考|出差|搬家|入职|汇报|演讲)"
)


def should_stay_quiet(messages, *, explicitly_addressed=False):
    """判断本轮群聊是否处于冲突或敏感私密情绪中，应礼貌回避主动插话。

    返回 (quiet: bool, reason: str)。被直接 @ 时不拦（用户主动找你）。
    """
    if explicitly_addressed:
        return False, ""
    combined = " ".join(str(m.get("text") or "") for m in (messages or []))
    hit = _CONFLICT_RE.search(combined)
    if hit:
        return True, f"敏感/冲突语境（{hit.group(1)}），回避主动插话"
    return False, ""


def pick_sticker_md5(book, hint_text):
    """从已学会的 StickerBook 里按情绪或关键词挑一张原生表情 md5（只用本地已学表情）。"""
    if book is None or not hint_text:
        return ""
    raw = str(hint_text or "").strip()
    keywords = [raw]
    for pattern, hints in _MOOD_STICKER_HINTS:
        if pattern.search(raw):
            keywords.extend(hints)

    entries = []
    if hasattr(book, "list"):
        try:
            entries = book.list() or []
        except Exception:
            entries = []
    elif hasattr(book, "items"):
        try:
            entries = list(book.items())
        except Exception:
            entries = []

    for kw in keywords:
        if not kw:
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            key = str(entry.get("key") or "")
            md5 = key[4:] if key.startswith("md5:") else ""
            if len(md5) != 32:
                continue
            desc = f"{entry.get('name', '')} {entry.get('meaning', '')} {entry.get('desc', '')}"
            if kw in desc:
                return md5.lower()
    return ""


def decide_modality(
    messages,
    *,
    reply_text="",
    explicitly_addressed=False,
    voice_enabled=False,
    sticker_book=None,
):
    """决定本轮回复最自然的呈现方式。

    返回 {action: 'text'|'voice'|'card'|'skip', sticker_md5: str, reason: str}。
    """
    quiet, reason = should_stay_quiet(messages, explicitly_addressed=explicitly_addressed)
    if quiet:
        return {"action": "skip", "sticker_md5": "", "reason": reason}

    joined = " ".join(str(m.get("text") or "") for m in (messages or []))
    if _CARD_ASK_RE.search(joined):
        return {"action": "card", "sticker_md5": "", "reason": "用户请求图片卡片"}
    if voice_enabled and _VOICE_ASK_RE.search(joined):
        return {"action": "voice", "sticker_md5": "", "reason": "用户请求语音回复"}

    sticker_md5 = ""
    if sticker_book is not None and reply_text and len(reply_text) <= 45:
        sticker_md5 = pick_sticker_md5(sticker_book, reply_text + " " + joined)

    return {"action": "text", "sticker_md5": sticker_md5, "reason": "常规文本回复"}


def warm_followup_hint(topic, sender=""):
    """为生活/情绪类跟进事件生成温和、不机械的提示句供模型参考。"""
    body = str(topic or "").strip()
    if not body:
        return ""
    hit = _LIFE_EVENT_RE.search(body)
    who = f"{sender} " if sender else "对方"
    if hit:
        event = hit.group(1)
        return (
            f"{who}之前提到过「{body}」（涉及{event}），现在时间到了。"
            f"可以顺口温和地关心一句“{event}怎么样了/顺不顺利”，别像闹钟打卡一样生硬。"
        )
    return f"{who}之前提到过「{body}」，如语境合适可以自然问一句进展。"
