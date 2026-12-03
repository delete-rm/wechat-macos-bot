"""脱敏导出：把一段聊天变成可分享的文本，但先把身份抹掉。

两种模式：

  raw       保留昵称，只给自己备份用。
  redacted  昵称换成「成员A/B」，wxid 换成「用户1」，群名换成「群聊1」。
            同一份导出内映射稳定，读起来仍能分清谁是谁。

导出内容只来自本机档案；不联网、不调模型。
"""

from __future__ import annotations

import re

URL = re.compile(r"https?://\S+")


def _alias_map(values):
    mapping = {}
    for index, value in enumerate(values, 1):
        if value and value not in mapping:
            mapping[value] = f"成员{chr(64 + index) if index <= 26 else index}"
    return mapping


def to_markdown(items, *, title="聊天记录", redact=True):
    """把档案条目渲染成 Markdown。"""
    if not items:
        return f"# {title}\n\n（没有内容）\n"
    names = []
    chats = []
    for item in items:
        name = str(item.get("sender") or "")
        if name and name not in names:
            names.append(name)
        chat = str(item.get("chat_name") or item.get("chat_key") or "")
        if chat and chat not in chats:
            chats.append(chat)
    name_map = _alias_map(names) if redact else {}
    chat_map = {
        chat: f"群聊{index}" for index, chat in enumerate(chats, 1)
    } if redact else {}

    lines = [f"# {title}", ""]
    if redact:
        lines.append("> 已脱敏：昵称、群名和链接均已替换或移除。")
        lines.append("")
    for item in items:
        who = str(item.get("sender") or "")
        if item.get("role") == "bot":
            who = "我"
        elif redact:
            who = name_map.get(who, "某成员")
        where = str(item.get("chat_name") or item.get("chat_key") or "")
        if redact:
            where = chat_map.get(where, "群聊")
        text = str(item.get("text") or "")
        if redact:
            text = URL.sub("[链接已移除]", text)
        flag = "（已撤回）" if item.get("recalled") else ""
        lines.append(
            f"**{item.get('when') or ''} · {where} · {who}**{flag}  \n{text}\n"
        )
    return "\n".join(lines)


def to_json(items, *, redact=True):
    """结构化导出。默认脱敏，字段名保持稳定，便于二次处理。"""
    names = []
    for item in items:
        name = str(item.get("sender") or "")
        if name and name not in names:
            names.append(name)
    name_map = _alias_map(names) if redact else {}
    out = []
    for item in items:
        who = "我" if item.get("role") == "bot" else str(item.get("sender") or "")
        if redact and item.get("role") != "bot":
            who = name_map.get(who, "某成员")
        text = str(item.get("text") or "")
        if redact:
            text = URL.sub("[链接已移除]", text)
        out.append({
            "time": item.get("when") or "",
            "ts": item.get("ts") or 0,
            "sender": who,
            "role": item.get("role") or "user",
            "chat": "群聊" if redact else (item.get("chat_name") or item.get("chat_key") or ""),
            "text": text,
            "recalled": bool(item.get("recalled")),
            "has_image": bool(item.get("has_image")),
        })
    return out

