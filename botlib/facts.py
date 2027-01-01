"""结构化事实记忆：把「我住在杭州」「我养了只猫」变成可检索的条目。

为什么不用现有的「了解」和「记忆」：

  memory.py   按会话压缩的散文摘要，会被截断，也无法精确回答「他住哪」。
  profile.py  学的是这个人的处境和关注点，是感觉，不是事实。

事实是**主谓宾**，可以精确注入、可以人工纠正、可以过期。它只从第一人称
原话里抽取，宁缺毋滥——把「我同事住在杭州」记成「我住在杭州」比不记更糟。

存储：<state_dir>/facts.json
  {items: [{id, subject, predicate, object, chat_key, source, created_at,
            updated_at, hits}]}

subject 是人名（发送者），predicate 是归一化后的中文类别，object 是值。
同一个人同一类别只保留最新值，旧值不删除而是记在 history 里，方便回看
「他以前说过住上海」。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid

MAX_ITEMS = 2000
MAX_OBJECT = 40
MAX_HISTORY = 5

# 只认第一人称陈述。问句、假设、转述一律跳过。
_FIRST_PERSON = re.compile(r"^(我|本人|咱|咱们)")
_QUESTION = re.compile(r"[？?]|吗$|呢$|来着$|怎么|为什么|什么时候|在哪")

# (类别, 正则)。顺序有意义：「我有一只猫叫团子」要先于泛化的「我有」。
_PATTERNS = [
    ("居住地", re.compile(
        r"(?:我|本人)(?:家)?(?:现在|目前)?"
        r"(?:住在|家住|定居在|搬到|搬去|搬到了)\s*([^\s，。！？,!.?]{1,20})"
    )),
    ("工作", re.compile(r"(?:我|本人)(?:在|于)\s*([^\s，。！？,!.?]{1,20})\s*(?:工作|上班|实习)")),
    ("职业", re.compile(
        r"(?:我|本人)(?:是|做)\s*(?:一名|一个|个)?\s*"
        r"([^\s，。！？,!.?]{1,10}?(?:经理|工程师|老师|医生|律师|会计|设计师|程序员|运营|销售|学生))"
    )),
    ("宠物", re.compile(r"(?:我|本人)(?:养了|有一只|有个|养着)\s*(?:一只|一个|只)?\s*([^\s，。！？,!.?]{1,20})")),
    ("生日", re.compile(r"(?:我|本人)(?:的)?生日(?:是|在)\s*([^\s，。！？,!.?]{2,20})")),
    ("忌口", re.compile(r"(?:我|本人)(?:不吃|不能吃|忌口)\s*([^\s，。！？,!.?]{1,20})")),
    ("过敏", re.compile(r"(?:我|本人)(?:对)?\s*([^\s，。！？,!.?]{1,12})\s*过敏")),
    ("喜好", re.compile(r"(?:我|本人)(?:很|挺|特别)?(?:喜欢|爱|迷上了)\s*([^\s，。！？,!.?]{1,20})")),
    ("讨厌", re.compile(r"(?:我|本人)(?:很|挺|特别)?(?:讨厌|不喜欢|受不了)\s*([^\s，。！？,!.?]{1,20})")),
]

# 这些词太泛，抽出来没有信息量。
_BORING = {
    "你", "他", "她", "它", "这个", "那个", "什么", "怎么", "一下", "一点",
    "东西", "事情", "问题", "感觉", "时候", "地方", "人", "的", "了",
}


def extract(text, *, now=None):
    """从一句第一人称原话里抽事实。抽不出返回 None。

    返回 {predicate, object, confidence}。confidence 只是启发式：
    带「现在/目前」的居住地更可信；其余默认 0.6。
    """
    raw = str(text or "").strip()
    if not raw or len(raw) > 240:
        return None
    if not _FIRST_PERSON.search(raw):
        return None
    if _QUESTION.search(raw):
        return None
    for predicate, pattern in _PATTERNS:
        hit = pattern.search(raw)
        if not hit:
            continue
        value = hit.group(1).strip(" ，。！？,!.?、")
        value = re.sub(r"^(一个|一名|个|只|位)", "", value).strip()
        # 「猫叫团子」拆成「猫（团子）」，读起来更像一张卡，也不容易
        # 把名字当成品种。
        if predicate == "宠物" and "叫" in value:
            animal, _, name = value.partition("叫")
            if animal.strip() and name.strip():
                value = f"{animal.strip()}（{name.strip()}）"
        # 宾语里带疑问词，说明这句不是在陈述（「我喜欢什么来着」）。
        if not value or value in _BORING or len(value) > MAX_OBJECT:
            continue
        if re.search(r"(什么|哪|谁|几个|多少|怎样|如何)", value):
            continue
        confidence = 0.75 if predicate == "居住地" and "现在" in raw else 0.6
        return {"predicate": predicate, "object": value, "confidence": confidence}
    return None


class FactBook:
    """事实清单。整份读写，和 followup/watch 保持同一风格。"""

    def __init__(self, path, clock=None):
        self.path = path
        self._clock = clock or time.time
        self._lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {"items": []}
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return {"items": []}
        return data

    def _save(self, data):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, self.path)

    def learn(self, subject, chat_key, fact, source="", when=None):
        """记一条事实。同人同类更新为最新值，旧值进 history。"""
        subject = str(subject or "").strip()[:40]
        if not subject or not fact:
            return None
        now = float(when or self._clock())
        with self._lock:
            data = self._load()
            items = data.setdefault("items", [])
            existing = next(
                (item for item in items
                 if item.get("subject") == subject
                 and item.get("predicate") == fact["predicate"]
                 and item.get("chat_key") == str(chat_key or "")),
                None,
            )
            if existing:
                if existing.get("object") == fact["object"]:
                    existing["hits"] = int(existing.get("hits") or 0) + 1
                    existing["updated_at"] = now
                    self._save(data)
                    return existing
                history = existing.setdefault("history", [])
                history.append({
                    "object": existing.get("object"),
                    "at": existing.get("updated_at") or existing.get("created_at"),
                })
                existing["history"] = history[-MAX_HISTORY:]
                existing["object"] = fact["object"]
                existing["confidence"] = fact.get("confidence", 0.6)
                existing["source"] = str(source or "")[:200]
                existing["updated_at"] = now
                self._save(data)
                return existing
            entry = {
                "id": uuid.uuid4().hex[:10],
                "subject": subject,
                "predicate": fact["predicate"],
                "object": fact["object"],
                "confidence": fact.get("confidence", 0.6),
                "chat_key": str(chat_key or ""),
                "source": str(source or "")[:200],
                "created_at": now,
                "updated_at": now,
                "hits": 1,
                "history": [],
            }
            items.append(entry)
            if len(items) > MAX_ITEMS:
                items.sort(key=lambda row: row.get("updated_at") or 0)
                data["items"] = items[-MAX_ITEMS:]
            self._save(data)
            return entry

    def list(self, subject="", limit=200):
        with self._lock:
            items = list(self._load().get("items") or [])
        if subject:
            needle = str(subject).strip()
            items = [
                item for item in items
                if item.get("subject") == needle or needle in str(item.get("subject") or "")
            ]
        items.sort(key=lambda row: row.get("updated_at") or 0, reverse=True)
        return items[: max(1, int(limit or 200))]

    def forget(self, item_id):
        with self._lock:
            data = self._load()
            before = len(data.get("items") or [])
            data["items"] = [
                item for item in data.get("items") or [] if item.get("id") != item_id
            ]
            if len(data["items"]) == before:
                return False
            self._save(data)
            return True

    def clear(self):
        with self._lock:
            self._save({"items": []})
        return True

    def stats(self):
        with self._lock:
            items = list(self._load().get("items") or [])
        people = {item.get("subject") for item in items if item.get("subject")}
        return {"total": len(items), "people": len(people)}

    def render(self, subject, limit=3, include_history=True):
        """给模型注入用：一个人的几条确定事实，一行说完；更新过的事实附注旧值防冲突。"""
        rows = self.list(subject, limit=limit)
        if not rows:
            return ""
        parts = []
        for row in rows:
            item = f"{row.get('predicate')}：{row.get('object')}"
            hist = row.get("history") or []
            if include_history and hist:
                prev = str(hist[-1].get("object") or "").strip()
                if prev and prev != row.get("object"):
                    item += f"（曾：{prev}）"
            parts.append(item)
        return f"{subject}（" + "；".join(parts) + "）"

    def search(self, query, *, chat_key="", limit=5):
        """按词面 + 语义向量联合检索事实（用于回答“谁住杭州/谁不吃香菜”等跨人提问）。"""
        from . import semantic as sem_mod

        q = str(query or "").strip()
        if not q:
            return []
        q_vec = sem_mod.embed_offline(q)
        with self._lock:
            items = list(self._load().get("items") or [])
        if chat_key:
            items = [row for row in items if row.get("chat_key") in ("", str(chat_key))]
        scored = []
        for row in items:
            text = f"{row.get('subject', '')} {row.get('predicate', '')} {row.get('object', '')} {row.get('source', '')}"
            lex = 0.0
            for field in (row.get("subject", ""), row.get("predicate", ""), row.get("object", "")):
                if field and str(field) in q:
                    lex += 0.6
            sim = sem_mod.cosine(q_vec, sem_mod.embed_offline(text))
            score = lex + sim
            if score >= 0.25:
                out = dict(row)
                out["score"] = round(score, 4)
                scored.append(out)
        scored.sort(key=lambda r: (r["score"], r.get("updated_at") or 0), reverse=True)
        return scored[: max(1, int(limit or 5))]

    def render_many(self, subjects, limit_each=3):
        """多个人各一行。空输入返回空串，调用方不用判断。"""
        lines = []
        seen = set()
        for subject in subjects or []:
            name = str(subject or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            line = self.render(name, limit=limit_each)
            if line:
                lines.append(line)
        return "\n".join(lines)

