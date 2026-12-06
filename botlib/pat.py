"""微信「拍一拍」：识别是谁拍了谁，以及怎么回。

为什么单独成模块：

  拍一拍在微信里不是一条普通文本。4.1.15 是 appmsg（type=49，appmsg/type=62），
  正文在 <title> 里，谁拍的谁在被拍的在 <patinfo> 里；4.1.12 及更早是
  sysmsg/<pat>。如果只把 <title> 当一句话塞给模型，会出现两个问题：

    1. 群里拍别人也会被当成在跟 bot 说话（只看「拍了拍」必然误触）；
    2. 模型只看到「张三拍了拍李四」，不知道自己被拍了，于是回一句"哈哈"。

  所以这里既解析结构，也给出「到底拍的是不是 bot」这个确定判断。

数据来源：onebot 的 raw_message（原始 XML）。选 raw 而不是依赖 pat_* 字段，
是因为 Go 侧 WechatMessage 没有把 pat_from_wxid/pat_target_wxid 透传出来，
hook 里加了也到不了 bot；raw_message 是唯一两端都稳定带着的。Windows 的
wcferry 桥同样把 xml 放进 raw_message，所以一份解析两边通用。

任何解析失败都返回 None，调用方按普通消息处理，不会因为这里挂掉丢消息。
"""

from __future__ import annotations

import html
import random
import re
import time

_PAT_MARKERS = ("patinfo", "pattedusername", "patmsg", "拍了拍")

_PATINFO_BLOCK = re.compile(r"<patinfo[^>]*>([\s\S]*?)</patinfo>", re.I)
_PAT_BLOCK = re.compile(r"<pat(?:msg)?[^>]*>([\s\S]*?)</pat(?:msg)?>", re.I)
_TITLE = re.compile(r"<title[^>]*>([\s\S]*?)</title>", re.I)
_CDATA = re.compile(r"^\s*<!\[CDATA\[([\s\S]*?)\]\]>\s*$")
_TEMPLATE = re.compile(r"<template[^>]*>([\s\S]*?)</template>", re.I)


def _field(block, name):
    match = re.search(
        r"<" + re.escape(name) + r"[^>]*>([\s\S]*?)</" + re.escape(name) + r">",
        block,
        re.I,
    )
    if not match:
        return ""
    return _clean(match.group(1))


def _clean(value):
    text = str(value or "").strip()
    wrapped = _CDATA.match(text)
    if wrapped:
        text = wrapped.group(1).strip()
    return html.unescape(text).strip()


def looks_like_pat(raw):
    """便宜的预筛：绝大多数消息不该做正则。"""
    text = str(raw or "")
    return any(marker in text for marker in _PAT_MARKERS)


def parse(raw):
    """从原始 XML 解析拍一拍；不是拍一拍返回 None。

    返回 {from_wxid, target_wxid, chat_wxid, suffix, template, title}。
    没有 target_wxid 时仍返回结果，但 is_valid() 为假——只有标题没有结构
    说明不是能判定对象的拍一拍，调用方不该据此触发。
    """
    text = str(raw or "")
    if not text or not looks_like_pat(text):
        return None

    block = ""
    match = _PATINFO_BLOCK.search(text) or _PAT_BLOCK.search(text)
    if match:
        block = match.group(1)

    target = _field(block, "pattedusername") if block else ""
    source = _field(block, "fromusername") if block else ""
    chat = _field(block, "chatusername") if block else ""
    title = ""
    title_match = _TITLE.search(text)
    if title_match:
        title = _clean(title_match.group(1))
    template = _field(block, "template") if block else ""
    if not template:
        template_match = _TEMPLATE.search(text)
        if template_match:
            template = _clean(template_match.group(1))

    if not target and not title:
        return None
    # 只有「拍了拍」字样、却既没有结构也没有标题，多半是普通聊天里提到了拍一拍。
    if not block and "拍了拍" not in title:
        return None

    return {
        "from_wxid": source,
        "target_wxid": target,
        "chat_wxid": chat if chat.endswith("@chatroom") else "",
        "suffix": _field(block, "patsuffix") if block else "",
        "template": template,
        "title": title,
    }


def is_valid(info):
    return bool(info and info.get("target_wxid"))


def is_for_bot(info, bot_wxid):
    """是不是拍了机器人。没有目标 id 时一律不算，宁可漏也不误触。"""
    if not is_valid(info) or not bot_wxid:
        return False
    return info.get("target_wxid") == str(bot_wxid)


def describe(info, name_of=None):
    """给模型看的一句话。带后缀（「拍了拍我的头」）时保留原话。"""
    if not info:
        return ""
    title = str(info.get("title") or "").strip()
    if title:
        return title
    source = info.get("from_wxid") or "某人"
    target = info.get("target_wxid") or "某人"
    if name_of:
        source = name_of(source, source)
        target = name_of(target, target)
    suffix = str(info.get("suffix") or "").strip()
    return f"{source} 拍了拍 {target}{(' ' + suffix) if suffix else ''}"


def reply_text(info, name_of=None, style="playful", replies=None, rng=None):
    """文字回应的候选。拍的是自己时才有意义，调用方负责判定。

    style 取 playful / gentle / quiet：
      playful 带一点被拍到的反应，gentle 简短温和，quiet 只回一个语气词。
    随机性由调用方传入 rng 决定更可控，这里只负责给文本。
    """
    source = str((info or {}).get("from_wxid") or "")
    name = name_of(source, "") if (name_of and source) else ""
    # 只有真名才带称呼。名字没学到时 name_of 返回空串，绝不能把 wxid 念出来。
    if not name or str(name).lower().startswith("wxid_"):
        name = ""
    # suffix 是「拍了拍我的头」里的「的头」这种片段，硬拼进回话会变成
    # 「怎么啦（的头）」。它只对理解动作有用，回应时保持干净。
    tail = ""

    pool = {
        "playful": [
            "诶？拍我干嘛" + tail,
            "拍到了，有事说事" + tail,
            "在呢在呢，别拍啦" + tail,
            "被你拍醒了" + tail,
        ],
        "gentle": [
            "在的" + tail,
            "嗯，我在" + tail,
            "怎么啦" + tail,
        ],
        "quiet": [
            "嗯？",
            "在",
        ],
    }
    choices = list(replies) if replies else pool.get(style, pool["gentle"])
    if not choices:
        return "在"
    pick = (rng or random.choice)
    text = pick(choices) if not replies else choices[0]
    if name and len(choices) > 1 and text:
        # 第一句带上称呼，像人一样知道是谁在拍自己。
        text = f"{name}，" + text
    return text


def streak_text(info, name_of=None, style="playful", replies=None, rng=None):
    """连拍第二、第三下时的回应：比第一句更短、更像被同一个人反复戳。

    为什么单独一组：第一次拍是「碰一下」，第二次开始就是「在吗在吗」。
    如果每次都用同一句「诶？拍我干嘛」，连拍三次会像复读机；这里给一句
    更短的反应，既不调模型，也不让对方觉得 bot 卡住了。
    """
    source = str((info or {}).get("from_wxid") or "")
    name = name_of(source, "") if (name_of and source) else ""
    if not name or str(name).lower().startswith("wxid_"):
        name = ""
    pool = {
        "playful": ["又来？", "别拍啦", "好了好了，在呢"],
        "gentle": ["嗯，我在", "怎么了？"],
        "quiet": ["在", "嗯"],
    }
    choices = list(replies) if replies else pool.get(style, pool["gentle"])
    if not choices:
        return "在"
    pick = (rng or random.choice)
    text = pick(choices) if not replies else choices[0]
    if name and len(choices) > 1 and text:
        text = f"{name}，" + text
    return text


class PatGate:
    """拍一拍的节奏控制：同一个人别连刷，不同的人别互相挡。

    直接用「每会话 60 秒一次」会误伤：A 拍了 bot，10 秒后 B 也拍一下，
    B 明明没刷屏却完全没反应，看起来就是坏了。

    所以分两层：

      * 同一人 60 秒内只回一次（防连拍刷屏）；
      * 同一会话 15 秒内最多一句（防多人同时拍把屏幕刷满），
        但 15 秒后再有人拍，可以回一句更短的。

    decide() 返回 "normal" / "brief" / "emoji" / ""。

    "emoji" 表示同一个人已经连拍第三次：再回文字就成复读机了，交给调用方
    挑一张已学会的表情回敬；没有可用表情时退回 brief 文案。
    """

    def __init__(self, per_sender=60, per_chat=15, clock=None):
        self.per_sender = max(0, int(per_sender))
        self.per_chat = max(0, int(per_chat))
        self.clock = clock or time.time
        self._sender = {}
        self._chat = {}
        self._streak = {}

    def decide(self, chat_key, sender=""):
        now = self.clock()
        chat_key = str(chat_key or "")
        sender = str(sender or "")
        if sender:
            last = self._sender.get((chat_key, sender))
            if last is not None and now - last < self.per_sender:
                # 同一个人 60 秒内反复拍：第二下用更短的话，第三下起用表情。
                # 以前这里直接返回 ""，第三下开始完全没反应，看起来像 bot 死了。
                # 已经回过几次：1 = 这是第二下，2 = 这是第三下。
                count = int(self._streak.get((chat_key, sender)) or 1)
                if count >= 2:
                    return "emoji"
                return "brief"
        last_chat = self._chat.get(chat_key)
        if last_chat is not None and now - last_chat < self.per_chat:
            # 刚回过一次（多半是别人拍的），这次用更短的一句，别让屏幕连着刷。
            return "brief"
        return "normal"

    def mark(self, chat_key, sender=""):
        now = self.clock()
        chat_key = str(chat_key or "")
        key = (chat_key, str(sender or ""))
        last = self._sender.get(key)
        if last is not None and now - last < self.per_sender:
            self._streak[key] = int(self._streak.get(key) or 1) + 1
        else:
            self._streak[key] = 1
        self._chat[chat_key] = now
        if sender:
            self._sender[key] = now

    def clear(self):
        self._sender.clear()
        self._chat.clear()
        self._streak.clear()
