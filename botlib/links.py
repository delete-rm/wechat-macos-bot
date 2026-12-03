"""链接仓库：把群里发过的链接去重，标出谁在哪些群发过。

微信里同一个链接经常被转来转去，想找回时又只能翻聊天记录。
这里只做本地索引：

  - 从原话里提取 http/https 链接；
  - 去掉末尾标点和常见跟踪参数（utm_*）后去重；
  - 记录首次/最近出现时间、发送者集合、会话集合。

不联网抓标题：抓取会带来隐私和稳定性问题，而且很多链接需要登录。
需要看内容时，界面直接点开原文。
"""

from __future__ import annotations

import re
import time
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

URL = re.compile(r"https?://[^\s<>\"'）)\]】，。；;]+", re.I)
TRACKING = re.compile(r"^(utm_|spm|from|share_|scene|click_id|fbclid|gclid)", re.I)


def normalize(url):
    """去掉末尾标点和跟踪参数，保留可点击的原始形态。"""
    body = str(url or "").strip().rstrip(".,;:!?)]}，。；：！？）】")
    try:
        parsed = urlparse(body)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    query = [
        (key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not TRACKING.match(key)
    ]
    return urlunparse((
        parsed.scheme, parsed.netloc.lower(), parsed.path,
        "", urlencode(query), "",
    ))


def collect(store, *, days=30, chat_key="", limit=100, now=None):
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days or 30)) * 86400
    rows = store.events_since(since, chat_key=chat_key, limit=20000, max_chars=600)
    index = {}
    for item in rows:
        text = str(item.get("text") or "")
        if "http" not in text.lower():
            continue
        for raw in URL.findall(text):
            url = normalize(raw)
            if not url:
                continue
            entry = index.setdefault(url, {
                "url": url,
                "domain": urlparse(url).netloc,
                "count": 0,
                "senders": set(),
                "chats": set(),
                "first_ts": float(item.get("ts") or 0),
                "last_ts": float(item.get("ts") or 0),
                "sample": text[:120],
            })
            entry["count"] += 1
            sender = str(item.get("sender") or "某人")
            entry["senders"].add(sender)
            entry["chats"].add(str(item.get("chat_name") or item.get("chat_key") or ""))
            entry["first_ts"] = min(entry["first_ts"], float(item.get("ts") or 0))
            entry["last_ts"] = max(entry["last_ts"], float(item.get("ts") or 0))
    result = []
    for entry in index.values():
        result.append({
            "url": entry["url"],
            "domain": entry["domain"],
            "count": entry["count"],
            "senders": sorted(entry["senders"]),
            "chats": sorted(chat for chat in entry["chats"] if chat),
            "first": time.strftime("%m-%d", time.localtime(entry["first_ts"])),
            "last": time.strftime("%m-%d %H:%M", time.localtime(entry["last_ts"])),
            "last_ts": entry["last_ts"],
            "sample": entry["sample"],
        })
    result.sort(key=lambda row: row["last_ts"], reverse=True)
    return result[: max(1, int(limit or 100))]

