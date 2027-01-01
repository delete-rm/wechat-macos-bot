"""群知识库：把群规、报名方式、发版节奏这类固定答案记下来，谁问都能答。

和 FAQ 的区别：

  FAQ  从聊天记录里自动统计「重复问题 + 当时的答案」，可能不准；
  KB   人工/AI 明确记下的一条知识，带标题、正文、关键词，可编辑可删除。

用法（群里 @ bot）：

  记住：每周五下午发版
  记住 报名：找群主拿报名表
  群规是什么
  怎么报名

写入要求「记住 / 记一下 / 记下」，删除要求「忘掉 xxx」。
检索按关键词 + 问题词重叠打分，命中度不够就返回空，让正常对话接手。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

from . import insight

MAX_ITEMS = 500
MAX_BODY = 600
_AT = re.compile(r"@\S+\s*")

_REMEMBER = re.compile(
    r"^\s*(?:请)?(?:记住|记一下|记下|记录一下|存一下)\s*[：:，,]?\s*(.+)$", re.S
)
_FORGET = re.compile(r"^\s*(?:忘掉|忘记|删掉|删除)\s*[：:，,]?\s*(.+)$", re.S)
_ASK = re.compile(r"(什么|怎么|如何|多少|哪|吗|呢|？|\?)")


def _clean(text):
    return _AT.sub("", str(text or "")).strip()


def parse_learn(text):
    """把「记住 报名：找群主」解析成 {title, body}。"""
    body = _clean(text)
    match = _REMEMBER.match(body)
    if not match:
        return None
    payload = match.group(1).strip()
    if not payload:
        return None
    # 「标题：正文」用标题；没有冒号就用前 12 字当标题。
    parts = re.split(r"[：:]\s*", payload, maxsplit=1)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        title, content = parts[0].strip(), parts[1].strip()
    else:
        title, content = payload[:12], payload
    return {
        "title": title[:24],
        "body": content[:MAX_BODY],
    }


def parse_forget(text):
    match = _FORGET.match(_clean(text))
    return match.group(1).strip()[:40] if match else ""


def is_ask(text):
    body = _clean(text)
    return bool(body) and len(body) <= 60 and bool(_ASK.search(body))


# 群公告常见的项目符号：短横/圆点、1. 1、 1)，以及 ①②③ 这类圈号。
_BULLET = re.compile(
    r"^\s*(?:[-*•·]|\d+[.、)）]|[一二三四五六七八九十]+[、.）)]|[①-⑳])\s*"
)
# 单独一行的「公告」「群规」只是标题，不是知识条目。留着会变成一条
# 标题和正文都叫「公告」的空条目，检索时还会跟着命中。
_HEADING_ONLY = re.compile(
    r"^(?:群公告|公告|通知|重要通知|须知|群须知|群规|规则|提醒)$"
)


def parse_announcement(text):
    """把一整段群公告拆成 [(标题, 内容)]。

    支持的写法（可以混着用）：

      发版：每周五下午四点
      1. 报名：找群主拿报名表
      - 群规：禁止广告
      每周五下午四点发版        ← 没有冒号时整行当内容

    空行和只有标点的行跳过。一条公告里如果没有任何冒号，也至少产出一条，
    不会让用户粘了一大段却什么都没存上。
    """
    rows = []
    for raw in str(text or "").splitlines():
        line = _BULLET.sub("", str(raw or "").strip())
        line = line.strip(" \t：:，,。;；")
        if not line or len(line) < 2:
            continue
        if _HEADING_ONLY.match(line):
            continue
        parts = re.split(r"[：:]\s*", line, maxsplit=1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            title, body = parts[0].strip(), parts[1].strip()
        else:
            title, body = line[:12], line
        rows.append((title[:24], body[:MAX_BODY]))
    return rows


class KnowledgeBase:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.items = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            items = data.get("items") if isinstance(data, dict) else data
            if not isinstance(items, list):
                raise ValueError
        except (OSError, ValueError):
            items = []
        out = []
        for item in items:
            if not isinstance(item, dict):
                continue
            body = str(item.get("body") or "").strip()
            if not body:
                continue
            out.append({
                "id": str(item.get("id") or "")[:16],
                "title": str(item.get("title") or "")[:24],
                "body": body[:MAX_BODY],
                "chat_key": str(item.get("chat_key") or "")[:200],
                "updated_at": float(item.get("updated_at") or 0),
            })
        return out[:MAX_ITEMS]

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
        temp = self.path + ".tmp"
        payload = {"items": self.items[:MAX_ITEMS]}
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
            os.replace(temp, self.path)
        except OSError:
            pass

    def learn(self, title, body, chat_key=""):
        body = str(body or "").strip()[:MAX_BODY]
        if not body:
            return None
        title = str(title or body[:12]).strip()[:24]
        now = time.time()
        with self.lock:
            # 同标题覆盖：避免「群规」记十遍以后检索出一堆旧版。
            for item in self.items:
                if item["title"] == title and item["chat_key"] == str(chat_key or ""):
                    item.update({"body": body, "updated_at": now})
                    self._save()
                    return item
            item = {
                "id": os.urandom(4).hex(),
                "title": title,
                "body": body,
                "chat_key": str(chat_key or "")[:200],
                "updated_at": now,
            }
            self.items.insert(0, item)
            del self.items[MAX_ITEMS:]
            self._save()
            return item

    def forget(self, key):
        key = str(key or "").strip()
        if not key:
            return False
        with self.lock:
            before = len(self.items)
            self.items = [
                item for item in self.items
                if item["id"] != key and item["title"] != key
            ]
            if len(self.items) == before:
                return False
            self._save()
            return True

    def learn_many(self, rows, chat_key=""):
        """批量写入公告条目，返回 (新增或更新条数, 条目列表)。"""
        saved = []
        for title, body in rows or []:
            item = self.learn(title, body, chat_key=chat_key)
            if item:
                saved.append(item)
        return len(saved), saved

    def list(self, chat_key=""):
        with self.lock:
            if not chat_key:
                return list(self.items)
            return [
                item for item in self.items
                if not item["chat_key"] or item["chat_key"] == chat_key
            ]

    def search(self, query, chat_key="", limit=4):
        """词面重叠 + 离线语义向量混合检索知识库条目。"""
        from . import semantic as sem_mod

        body = _clean(query)
        if not body:
            return []
        tokens = set(insight._tokens(body))
        q_vec = sem_mod.embed_offline(body)
        scored = []
        for item in self.list(chat_key):
            full = f"{item['title']} {item['body']}"
            words = set(insight._tokens(full))
            lex = 0.0
            if tokens and words:
                overlap = len(tokens & words)
                if overlap:
                    lex = overlap / max(4, len(tokens))
            if item["title"] and item["title"] in body:
                lex += 0.5
            sim = sem_mod.cosine(q_vec, sem_mod.embed_offline(full))
            score = lex + (sim * 0.65)
            if lex >= 0.25 or sim >= 0.42:
                out = dict(item)
                out["score"] = round(score, 4)
                scored.append(out)
        scored.sort(key=lambda row: (row["score"], row.get("updated_at") or 0), reverse=True)
        return scored[: max(1, int(limit or 4))]

    def find(self, question, chat_key=""):
        """按词重叠找最匹配的一条；无字面重合时用离线语义兜底，分数太低返回 None。"""
        body = _clean(question)
        if not body:
            return None
        tokens = set(insight._tokens(body))
        best, best_score = None, 0.0
        for item in self.list(chat_key):
            words = set(insight._tokens(item["title"] + " " + item["body"]))
            if not tokens or not words:
                continue
            overlap = len(tokens & words)
            if not overlap:
                continue
            score = overlap / max(4, len(tokens))
            if item["title"] and item["title"] in body:
                score += 0.5
            if score > best_score:
                best, best_score = item, score
        if best and best_score >= 0.3:
            return best
        # 词面零命中时走语义概念向量兜底（例：「打车费怎么退」→「报销标准」）。
        sem_hits = self.search(body, chat_key=chat_key, limit=1)
        if sem_hits and sem_hits[0].get("score", 0) >= 0.30:
            return sem_hits[0]
        return None
