"""长期记忆：一个 MEMORY.md，最新在上，超量折进长期摘要。

设计上刻意不调用模型——每段对话结束都额外跑一次摘要既慢又费钱，而明细本来就
在日志里。这里只保留"感觉"：聊了多少、谁在、说了什么、我说了什么。
"""

from __future__ import annotations

import os
import re
import time

HEADER = "# 记忆\n\n> 每段对话结束后自动追加。最新在上。\n"
DIGEST_HEADER = "## 长期摘要"

_ENTRY_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\n(.*?)(?=^## |\Z)", re.M | re.S)


def stamp(epoch=None):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))


class MemoryStore:
    def __init__(self, path, max_entries=40, digest_chars=1200):
        self.path = path
        self.max_entries = int(max_entries)
        self.digest_chars = int(digest_chars)

    def ensure(self):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(HEADER)

    def read(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                return handle.read()
        except OSError:
            return HEADER

    def parse(self):
        text = self.read()
        digest = ""
        match = re.search(r"## 长期摘要\n(.*?)(?=\n## |\Z)", text, re.S)
        if match:
            digest = match.group(1).strip()
        entries = []
        for item in _ENTRY_RE.finditer(text):
            body = item.group(2).strip()
            if body:
                entries.append({"stamp": item.group(1), "body": body})
        return digest, entries

    def append(self, summary, when=None):
        body = str(summary or "").strip()
        if not body:
            return False
        self.ensure()
        digest, entries = self.parse()
        entries.insert(0, {"stamp": stamp(when), "body": body})
        if len(entries) > self.max_entries:
            overflow = entries[self.max_entries:]
            entries = entries[: self.max_entries]
            folded = "\n".join(
                f"- {e['stamp']}: {' '.join(e['body'].split())[:120]}" for e in overflow
            )
            digest = "\n".join(part for part in (folded, digest) if part)
            if len(digest) > self.digest_chars:
                digest = digest[-self.digest_chars:]
        self._write(digest, entries)
        return True

    def _write(self, digest, entries):
        chunks = [HEADER]
        if digest:
            chunks.append(f"{DIGEST_HEADER}\n{digest}\n")
        for entry in entries:
            chunks.append(f"## {entry['stamp']}\n{entry['body']}\n")
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write("\n".join(chunks))
        os.replace(tmp, self.path)

    def clear(self):
        """清空全部记忆，只留文件头。"""
        self.ensure()
        self._write("", [])

    def context_for_prompt(self, entries=3, max_chars=1200):
        digest, items = self.parse()
        recent = items[: max(0, int(entries))]
        parts = []
        if digest:
            parts.append(f"长期记忆：\n{digest}")
        if recent:
            parts.append("最近聊过：\n" + "\n".join(f"- {e['stamp']}: {e['body']}" for e in recent))
        text = "\n\n".join(parts)
        if max_chars and len(text) > max_chars:
            text = text[:max_chars] + "…"
        return text
