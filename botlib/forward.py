"""微信合并转发聊天记录解析（appmsg type=19 / <recorditem>）。

微信把“合并转发的聊天记录”封在一条 appmsg（type=19）里：
外层是 <title>群聊的聊天记录</title> 和 <recorditem>...</recorditem>，
<recorditem> 内部往往做了 HTML 转义（&lt;recordinfo&gt;...&lt;/recordinfo&gt;），
里面是一串 <dataitem datatype="..."> 节点，分别记录每条消息的发送者、时间与正文。

只做纯本地 XML 解析，不联网、不落盘媒体，并限制最大条数与嵌套层数防止异常 XML 炸内存。
"""

from __future__ import annotations

import html
import re

_RECORDITEM = re.compile(r"<recorditem>(.*?)</recorditem>", re.S | re.I)
_TYPE_TAG = re.compile(r"<type>\s*(\d+)\s*</type>", re.I)
_DATAITEM = re.compile(r"<dataitem\b([^>]*)>(.*?)</dataitem>", re.S | re.I)
_ATTR = re.compile(r'([A-Za-z_][\w:.-]*)\s*=\s*"([^"]*)"')

_DATATYPE_LABEL = {
    "1": "text",
    "2": "image",
    "3": "voice",
    "4": "video",
    "5": "link",
    "6": "location",
    "8": "file",
    "17": "forward",
    "19": "miniprogram",
}

_KIND_PLACEHOLDER = {
    "image": "[图片]",
    "voice": "[语音]",
    "video": "[视频]",
    "location": "[位置]",
    "miniprogram": "[小程序]",
}

MAX_ITEMS = 60
MAX_DEPTH = 2


def _tag(xml, name):
    match = re.search(rf"<{name}>(.*?)</{name}>", str(xml or ""), re.S | re.I)
    if not match:
        return ""
    body = re.sub(r"^\s*<!\[CDATA\[|\]\]>\s*$", "", match.group(1).strip())
    return html.unescape(body).strip()


def is_forward_xml(raw_message):
    """快速判断一条 raw_message 是否是微信合并转发聊天记录。"""
    raw = str(raw_message or "")
    if "<recorditem" in raw or "&lt;recordinfo" in raw or "<recordinfo" in raw:
        return True
    if "<appmsg" in raw:
        m = _TYPE_TAG.search(raw)
        if m and m.group(1) == "19":
            return True
    return False


def _parse_dataitems(record_xml, *, depth=0, max_items=MAX_ITEMS):
    items = []
    for match in _DATAITEM.finditer(record_xml):
        if len(items) >= max_items:
            break
        attrs = {k.lower(): html.unescape(v) for k, v in _ATTR.findall(match.group(1))}
        body = match.group(2)
        dtype = attrs.get("datatype") or _tag(body, "datatype") or "1"
        kind = _DATATYPE_LABEL.get(dtype, "other")
        sender = _tag(body, "sourcename") or _tag(body, "srcname") or "群友"
        when = _tag(body, "sourcetime") or _tag(body, "srctime") or ""
        desc = _tag(body, "datadesc")
        title = _tag(body, "datatitle")
        link = _tag(body, "link") or _tag(body, "url")

        if kind == "forward" and depth < MAX_DEPTH:
            nested = _tag(body, "recordxml") or body
            sub = _parse_dataitems(html.unescape(nested), depth=depth + 1, max_items=10)
            sub_preview = " / ".join(
                f"{x['sender']}:{x['text'][:30]}" for x in sub[:3]
            )
            text = f"[嵌套转发: {title or '聊天记录'}] {sub_preview}".strip()
        elif kind == "text":
            text = desc or title
        elif kind == "link":
            text = f"[链接] {title or desc} {link}".strip()
        elif kind == "file":
            text = f"[文件] {title or desc}".strip()
        else:
            label = _KIND_PLACEHOLDER.get(kind, "[消息]")
            extra = title or desc
            text = f"{label} {extra}".strip() if extra and extra != label else label

        text = re.sub(r"\s+", " ", str(text or "")).strip()
        if not text:
            continue
        items.append({
            "sender": sender[:24],
            "time": when[:24],
            "kind": kind,
            "text": text[:300],
        })
    return items


def parse(raw_message, *, max_items=MAX_ITEMS):
    """解析合并转发 XML → {title, desc, items, total}；不是合并转发返回 None。"""
    raw = str(raw_message or "")
    if not is_forward_xml(raw):
        return None
    title = _tag(raw, "title") or "聊天记录"
    desc = _tag(raw, "des")
    inner = ""
    rec_match = _RECORDITEM.search(raw)
    if rec_match:
        inner = re.sub(r"^\s*<!\[CDATA\[|\]\]>\s*$", "", rec_match.group(1).strip())
        # 微信常把 <recordinfo> 做一次甚至两次 HTML 转义。
        for _ in range(2):
            if "<dataitem" in inner:
                break
            inner = html.unescape(inner)
    elif "<dataitem" in raw:
        inner = raw
    elif "&lt;dataitem" in raw:
        inner = html.unescape(raw)

    items = _parse_dataitems(inner, max_items=max_items) if inner else []
    if not items and desc:
        # 某些客户端/精简 XML 只带 <des> 里的逐行预览，做温和兜底。
        for line in desc.splitlines():
            line = line.strip()
            if not line:
                continue
            if ":" in line or "：" in line:
                sep = "：" if "：" in line and (":" not in line or line.index("：") < line.index(":")) else ":"
                who, _, body = line.partition(sep)
                if who.strip() and body.strip():
                    items.append({
                        "sender": who.strip()[:24],
                        "time": "",
                        "kind": "text",
                        "text": body.strip()[:300],
                    })
                    continue
            items.append({"sender": "记录", "time": "", "kind": "text", "text": line[:300]})
            if len(items) >= max_items:
                break

    if not items:
        return None
    return {
        "title": title[:80],
        "desc": desc[:400],
        "items": items,
        "total": len(items),
    }


def short_label(record):
    """给消息正文用的简短占位符。"""
    if not record:
        return ""
    title = record.get("title") or "聊天记录"
    total = int(record.get("total") or len(record.get("items") or []))
    return f"[合并转发: {title} ({total}条)]"


def render_for_prompt(record, *, max_items=30, max_chars=2200):
    """渲染为给模型阅读的紧凑对话块（受字符预算保护）。"""
    if not record:
        return ""
    items = record.get("items") or []
    if not items:
        return ""
    title = record.get("title") or "聊天记录"
    lines = [f"# 合并转发：{title}（共 {len(items)} 条）"]
    used = len(lines[0])
    for item in items[:max_items]:
        when = f"({item['time']}) " if item.get("time") else ""
        line = f"- {when}{item.get('sender', '群友')}：{item.get('text', '')}"
        if used + len(line) + 1 > max_chars:
            lines.append("…（其余记录已截断）")
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)
