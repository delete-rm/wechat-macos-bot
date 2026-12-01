"""撤回感知：撤回事件到达时，找到它撤回的是哪条消息。

借鉴 anti-recall 的核心洞察——**微信撤回是原地改写**，消息身份不变，只有类型
和内容被替换。所以"哪条被撤回了"必须靠 id 回查，不能靠文本比对（文本已经没了）。

这里不复制 anti-recall 的归档（那是另一个进程的事），只做 bot 需要的那一步：
知道**刚才聊过的那句话被撤了**，从而不要基于它继续回复。

三级匹配，从强到弱：

  1. 撤回 XML 里若带 newmsgid / 原消息 id，直接对上
  2. 同一发送者、在上一条消息附近（默认 120 秒）最近的一条
  3. 同一会话里时间最接近、且还没被回应过的一条（弱兜底，标注 confidence）
"""

from __future__ import annotations

import html
import re

from .timeutil import to_seconds

_SYSMSG = re.compile(r"<sysmsg[^>]*>(.*)</sysmsg>", re.S)
_REVOKE_CONTENT = re.compile(r"<content>(.*?)</content>", re.S)
_REVOKER = re.compile(r'"?([^"<]{1,40}?)"?\s*撤回了一条消息')
_NEWMSGID = re.compile(r"<newmsgid>\s*(\d+)\s*</newmsgid>")
_REPLACE = re.compile(r"<replacemsg>(.*?)</replacemsg>", re.S)


def is_recall(xml_text):
    return "revokemsg" in str(xml_text or "")


def parse_recall(xml_text):
    """解析撤回事件。不是撤回就返回 None。"""
    raw = str(xml_text or "")
    if not is_recall(raw):
        return None

    body = raw
    sysmatch = _SYSMSG.search(raw)
    if sysmatch:
        body = sysmatch.group(1)

    revoker = ""
    text = ""
    candidates = []
    for match in _REVOKE_CONTENT.finditer(body):
        candidates.append(html.unescape(match.group(1)).strip())
    for match in _REPLACE.finditer(body):
        # replacemsg 常包 CDATA：<![CDATA["张三" 撤回了一条消息]]>
        value = re.sub(r"^<!\[CDATA\[|\]\]>$", "", match.group(1).strip())
        candidates.append(html.unescape(value).strip())

    for value in candidates:
        hit = _REVOKER.search(value)
        if hit:
            revoker = hit.group(1).strip()
            text = value
            break
        if value and not text:
            text = value

    msgid = ""
    idmatch = _NEWMSGID.search(body)
    if idmatch:
        msgid = idmatch.group(1)

    return {
        "revoker": revoker,
        "text": text,
        "newmsgid": msgid,
        "raw": raw,
    }


def find_target(recall, history, window_seconds=120.0):
    """在近期历史里找被撤回的那条。

    history: [{"sender", "text", "ts", "answered"}]，按时间升序。
    返回 {"entry", "confidence", "reason"} 或 None。
    """
    entries = [item for item in (history or []) if item.get("text")]
    if not entries:
        return None

    wanted = str(recall.get("newmsgid") or "").strip()
    if wanted:
        for item in reversed(entries):
            if str(item.get("newmsgid") or "") == wanted:
                return {"entry": item, "confidence": "exact", "reason": "newmsgid 命中"}

    revoker = str(recall.get("revoker") or "").strip()
    # anchor 和历史的 ts 都可能是毫秒（事件原样传下来的），统一成秒再比。
    anchor = to_seconds(recall.get("ts"), default=0.0) or None
    near = [
        item
        for item in entries
        if anchor is None
        or (anchor - to_seconds(item.get("ts"), default=0.0)) <= window_seconds
    ]
    near = near or entries

    # 群聊撤回提示只带昵称，历史里记的也是昵称，可直接比。
    if revoker:
        for item in reversed(near):
            if str(item.get("sender") or "") == revoker and not item.get("answered"):
                return {"entry": item, "confidence": "sender", "reason": f"{revoker} 最近一条"}
        for item in reversed(near):
            if str(item.get("sender") or "") == revoker:
                return {"entry": item, "confidence": "sender-answered", "reason": f"{revoker} 最近一条（已回应）"}

    # 弱兜底：时间最近、还没回应的那条。只用于阻止误回，不用来纠正已发出的回复。
    for item in reversed(near):
        if not item.get("answered"):
            return {"entry": item, "confidence": "recent", "reason": "时间最近的未回应消息"}
    return None
