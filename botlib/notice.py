"""群公告版本追踪：公告改了哪一句，直接告诉你。

群公告最容易出事的地方不是没人看，而是**改过之后大家看的还是旧版**。
群里常见的「这周改时间了」「报名截止提前了」往往只在一大段公告里换了
一行，靠人眼比对几乎不可能。

这里在本地做三件事：

  1. 识别像公告的消息（足够长，且带「公告/通知/规则/须知/安排」或多行）；
  2. 按会话保存版本，内容完全相同的重复转发不重复存；
  3. 有人问「公告改了什么」时，用行级 diff 给出新增和删除的句子。

全部本地、不调模型。只在群聊里工作，且只读消息正文，不保存任何附件。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import threading
import time

MAX_VERSIONS = 30
MAX_CHARS = 4000
MIN_CHARS = 40

# 只有在句首出现才说明这是公告；「我通知他」「安排一下」是普通聊天。
_LEADING = re.compile(
    r"^\s*(?:【[^】]{1,8}】)?\s*"
    r"(公告|通知|须知|群规|群公告|重要通知|重要|提醒|注意)"
)
# 「【重要】…」「【公告】…」这类前缀本身就是强信号。
_BRACKET = re.compile(r"^\s*【([^】]{1,8})】")
# 出现在句中也算，但要求整条够长，避免把随口一句「今天有什么安排」存成公告。
_KEYWORDS = re.compile(
    r"(公告|通知|须知|群规|规则|安排|日程|报名|截止|更新|调整|重要|请注意)"
)


def looks_like_notice(text):
    body = str(text or "").strip()
    if not body:
        return False
    lines = [line for line in body.splitlines() if line.strip()]
    if len(lines) >= 3 and len(body) >= MIN_CHARS:
        return True
    if _LEADING.search(body) and len(body) >= 10:
        return True
    match = _BRACKET.match(body)
    if match and re.search(r"(公告|通知|重要|须知|提醒|注意)", match.group(1)):
        return len(body) >= 10
    return bool(_KEYWORDS.search(body)) and len(body) >= 40


def _normalize(text):
    body = str(text or "").replace("\r\n", "\n").strip()
    return re.sub(r"[ \t]+", " ", body)


def _digest(text):
    return hashlib.sha1(_normalize(text).encode("utf-8")).hexdigest()


class NoticeBook:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("chats"), dict):
                return data
        except (OSError, ValueError):
            pass
        return {"chats": {}}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def add(self, chat_key, text, *, sender="", ts=None):
        body = _normalize(text)[:MAX_CHARS]
        if not chat_key or not body:
            return None
        key = str(chat_key)[:200]
        digest = _digest(body)
        ts = time.time() if ts is None else float(ts)
        with self.lock:
            versions = self.data.setdefault("chats", {}).setdefault(key, [])
            if versions and versions[-1].get("digest") == digest:
                return None
            item = {
                "digest": digest,
                "text": body,
                "sender": str(sender or "")[:40],
                "ts": ts,
            }
            versions.append(item)
            del versions[:-MAX_VERSIONS]
            self._save()
            return item

    def versions(self, chat_key, limit=MAX_VERSIONS):
        with self.lock:
            rows = list(self.data.get("chats", {}).get(str(chat_key), []))
        return rows[-max(1, int(limit or MAX_VERSIONS)):][::-1]

    def latest(self, chat_key):
        rows = self.versions(chat_key, 1)
        return rows[0] if rows else None

    def diff(self, chat_key):
        rows = self.versions(chat_key, 2)
        if len(rows) < 2:
            return None
        old, new = rows[1], rows[0]
        added = []
        removed = []
        matcher = difflib.SequenceMatcher(
            None,
            [l.strip() for l in old["text"].splitlines() if l.strip()],
            [l.strip() for l in new["text"].splitlines() if l.strip()],
        )
        for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
            new_lines = [
                l.strip() for l in new["text"].splitlines() if l.strip()
            ][j1:j2]
            if tag in ("replace", "insert"):
                added.extend(new_lines)
            if tag in ("replace", "delete"):
                old_lines = [
                    l.strip() for l in old["text"].splitlines() if l.strip()
                ]
                removed.extend(old_lines[_i1:_i2])
        return {"old": old, "new": new, "added": added, "removed": removed}


def render_latest(book, chat_key, limit=12):
    item = book.latest(chat_key)
    if not item:
        return ""
    when = time.strftime("%m-%d %H:%M", time.localtime(item["ts"]))
    lines = [f"📢 最新公告（{when}，{item['sender'] or '某人'}）", ""]
    body = [line for line in item["text"].splitlines() if line.strip()]
    lines.extend(body[:limit])
    if len(body) > limit:
        lines.append(f"…还有 {len(body) - limit} 行")
    return "\n".join(lines)


def render_diff(book, chat_key, limit=8):
    data = book.diff(chat_key)
    if not data:
        return "这个群还没有两次公告记录，暂时没法对比。"
    when = time.strftime("%m-%d %H:%M", time.localtime(data["new"]["ts"]))
    lines = [f"📢 公告变化（最新一版 {when}）", ""]
    if data["added"]:
        lines.append("新增：")
        lines.extend(f"+ {row[:120]}" for row in data["added"][:limit])
    if data["removed"]:
        lines.append("")
        lines.append("删掉：")
        lines.extend(f"- {row[:120]}" for row in data["removed"][:limit])
    if not data["added"] and not data["removed"]:
        lines.append("内容有调整，但没有整行的新增或删除（可能是改了措辞）。")
    return "\n".join(lines)
