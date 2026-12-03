"""群内黑话词典：从群友自己的解释里学「X 就是 Y」。

每个群都有一批外人听不懂的词：项目代号、内部缩写、只有老成员才懂的梗。
模型的知识截止在训练那天，联网搜索也搜不到你们群里的叫法。

这里的做法很朴素，但别的 bot 做不到：

  1. 监听「X 就是 Y」「X 指的是 Y」「X 是 Y 的缩写」「X 全称是 Y」这类句子；
  2. 把 X 记成词条，Y 记成解释，按会话分开存；
  3. 有人问「X 是什么」时，先用本地词典答，命中就不花 token、也不联网；
  4. 人工可以在 GUI 里改、删，避免学错。

刻意保守：

  - X 必须是 2-16 个字、不含标点，且不能是「这/那/它/我」这类代词；
  - Y 至少 2 个字，避免把「就是好」这种废话记成解释；
  - 同一个词被不同人解释成不同意思时，保留最后一次，并在词条里记来源。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

MAX_ITEMS = 500
MAX_BODY = 200

# 「A 就是 B」「A 指的是 B」「A 是 B 的缩写」「A 全称是 B」「A 简称 B」
_DEFINE = re.compile(
    r"^\s*@?\S{0,20}?\s*"
    r"(?P<term>[\u4e00-\u9fffA-Za-z0-9][\u4e00-\u9fffA-Za-z0-9 _-]{1,15}?)"
    r"\s*(?:就是|指的是|是指|意思是|全称是|全称叫|简称|缩写为|缩写是|叫做|叫)\s*"
    r"(?P<body>.{2,120})$"
)
# 「ASAP 是 as soon as possible 的缩写」——真正的解释在「是」和「的缩写」之间。
_ABBR = re.compile(
    r"^\s*@?\S{0,20}?\s*"
    r"(?P<term>[\u4e00-\u9fffA-Za-z0-9][\u4e00-\u9fffA-Za-z0-9 _-]{1,15}?)"
    r"\s*是\s*(?P<body>.{2,100}?)\s*的?(?:缩写|简称|全称)\s*$"
)
_ASK = re.compile(
    r"(?P<term>[\u4e00-\u9fffA-Za-z0-9][\u4e00-\u9fffA-Za-z0-9_-]{1,15}?)"
    r"\s*(?:是什么|是啥|啥意思|什么意思|怎么念|啥梗|是什么梗|指什么)"
)
_PRONOUNS = {
    "这个", "那个", "这", "那", "它", "他", "她", "我", "你", "您", "我们",
    "你们", "他们", "什么", "啥", "这玩意", "那玩意", "这样", "那样",
}
# 「就是不行 / 就是对的 / 就是好」是在表态，不是在解释词。解释里必须
# 至少有名词性内容（英文、数字，或两个汉字以上的实体），不能是纯判断词。
_OPINION = re.compile(
    r"^(?:不行|不对|对的|错的|好的|可以|不行了|很好|不好|真的|假的|这样|那样|"
    r"算了|随便|没事|一样|不同|重要|麻烦|简单|复杂|难|好|差|对|错)$"
)
# 这些词本身不是黑话，是「在描述这词叫什么」，记下来没有检索价值。
_GENERIC = {
    "代号", "名字", "名称", "意思", "含义", "缩写", "全称", "叫法", "说法",
    "组的代号", "组的名字", "项目代号", "这个东西", "那个东西",
}
_AT = re.compile(r"@\S+\s*")


def _clean(text):
    return _AT.sub("", str(text or "")).strip()


def parse_definition(text):
    """从一句原话里抽 (词, 解释)。不像定义句就返回 None。"""
    body = _clean(text)
    if not body or len(body) > 160:
        return None
    # 允许句首带「其实 / 就是 / 那个 / 对了」之类的口语前缀。
    body = re.sub(r"^(?:其实|对了|顺便说|补充一下|准确说)[，,：:\s]*", "", body)
    # 「是…的缩写」优先匹配，否则会被通用规则把「…的缩写」也当成解释。
    match = _ABBR.match(body) or _DEFINE.match(body)
    if not match:
        return None
    term = match.group("term").strip(" ，,。.：:、")
    term = re.sub(r"^(?:我们|你们|他们|咱们)的?", "", term).strip()
    if term.endswith("的") or term.endswith("了") or term.startswith("的"):
        return None
    if term in _GENERIC or term.endswith("的代号") or term.endswith("的名字"):
        return None
    meaning = match.group("body").strip(" ，,。.；;")
    if not term or term in _PRONOUNS:
        return None
    if len(term) < 2 or len(term) > 16:
        return None
    if len(meaning) < 2:
        return None
    if _OPINION.match(meaning):
        return None
    if re.search(r"[，,。.？?！!]{2,}", term):
        return None
    return term, meaning[:MAX_BODY]


def parse_question(text):
    """从「X 是什么」里抽 X。"""
    body = _clean(text)
    if not body or len(body) > 60:
        return ""
    match = _ASK.search(body)
    if not match:
        return ""
    term = match.group("term").strip(" ，,。.：:、")
    if term in _PRONOUNS or len(term) < 2:
        return ""
    return term[:16]


class SlangBook:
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
            term = str(item.get("term") or "").strip()[:16]
            body = str(item.get("body") or "").strip()
            if not term or not body:
                continue
            out.append({
                "id": str(item.get("id") or "")[:16],
                "term": term,
                "body": body[:MAX_BODY],
                "chat_key": str(item.get("chat_key") or "")[:200],
                "by": str(item.get("by") or "")[:40],
                "updated_at": float(item.get("updated_at") or 0),
            })
        return out[:MAX_ITEMS]

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"items": self.items[:MAX_ITEMS]}, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def learn(self, term, body, *, chat_key="", by="", now=None):
        term = str(term or "").strip()[:16]
        body = str(body or "").strip()[:MAX_BODY]
        if len(term) < 2 or len(body) < 2:
            return None
        now = time.time() if now is None else float(now)
        with self.lock:
            for item in self.items:
                if item["term"] == term and item["chat_key"] == str(chat_key or "")[:200]:
                    # 同样的解释不重复写盘；换了说法才更新。
                    if item["body"] == body:
                        return item
                    item.update({"body": body, "by": str(by or "")[:40], "updated_at": now})
                    self._save()
                    return item
            item = {
                "id": os.urandom(4).hex(),
                "term": term,
                "body": body,
                "chat_key": str(chat_key or "")[:200],
                "by": str(by or "")[:40],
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
                if item["id"] != key and item["term"] != key
            ]
            if len(self.items) == before:
                return False
            self._save()
            return True

    def list(self, chat_key=""):
        with self.lock:
            if not chat_key:
                return list(self.items)
            return [
                item for item in self.items
                if item["chat_key"] in ("", chat_key)
            ]

    def find(self, term, chat_key=""):
        term = str(term or "").strip()
        if not term:
            return None
        # 精确优先；其次允许「XX 梗」「XX缩写」这种带后缀的问法。
        for item in self.list(chat_key):
            if item["term"] == term:
                return item
        for item in self.list(chat_key):
            if term.startswith(item["term"]) or item["term"] in term:
                return item
        return None


def render(item, term=""):
    if not item:
        return ""
    lines = [f"「{item['term']}」={item['body']}"]
    if item.get("by"):
        lines.append(f"（{item['by']} 在群里说过）")
    return "\n".join(lines)
