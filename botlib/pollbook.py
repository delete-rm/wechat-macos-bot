"""Bot 自己发起的投票：发起、计票、截止、出结果。

和 `polls.py` 的区别：

  polls.py   从聊天记录里"事后还原"别人发起的投票，只读；
  pollbook   由 bot 亲自发起，需要记住选项、实时收票、按人覆盖、能截止。

微信没有开放投票接口，所以这里用最土但最可靠的办法：bot 发一条带编号的
消息，后续短回复按编号认票；同一个人改票只算最后一次；到点或说"截止"
就出结果。全部本地，不调模型、不联网。

只在群聊里工作。私聊发起投票没有意义，直接不接。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

MAX_OPTIONS = 10
MAX_AGE = 7 * 86400
MAX_TEXT = 40

_CREATE = re.compile(
    r"^\s*(?:请)?(?:发起|建|开|搞|来)(?:一个|个)?\s*(?:投票|表决|接龙)\s*[：:，,]?\s*(.+)$",
    re.S,
)
_CLOSE = re.compile(r"^\s*(?:结束|截止|停止|关闭)\s*(?:投票|表决|接龙)\s*[。.!！]?\s*$")
_RESULT = re.compile(r"(?:投票|表决|接龙).{0,6}(?:结果|统计|情况)|(?:结果|统计).{0,4}(?:投票|表决)")
_AT = re.compile(r"@\S+\s*")
_LABELS = "123456789" + chr(0x2460)  # ① 作为第 10 个标记，避免出现「10.」歧义


def _clean(text):
    return _AT.sub("", str(text or "")).strip()


def parse_create(text):
    """解析「发起投票 周五 / 周六 / 周日」。返回 (问题, [选项]) 或 None。"""
    body = _clean(text)
    match = _CREATE.match(body)
    if not match:
        return None
    payload = match.group(1).strip()
    if not payload:
        return None
    # 先按明显的分隔符切；「A 还是 B」也算选项分隔。
    parts = re.split(r"\s*(?:/|｜|\||、|，|,|；|;|\n)\s*", payload)
    if len(parts) < 2:
        parts = re.split(r"\s*(?:还是|或者|或是)\s*", payload)
    parts = [part.strip(" \t。.!！?？") for part in parts if part and part.strip()]
    if len(parts) < 2:
        return None
    question = ""
    options = list(parts)
    # 第一段是问句时把它当问题，剩下的才是选项。
    # 「周六去爬山 / 周五去唱歌」没有问句，就整句当选项、问题用默认。
    if re.search(
        r"(?:吗|呢|哪个|哪一个|是否|要不要|去不去|行不行|好不好|是不是|选哪个)"
        r"[？?]?$",
        parts[0],
    ):
        question = parts[0]
        options = parts[1:]
    if len(options) < 2:
        return None
    options = options[:MAX_OPTIONS]
    labels = list(_LABELS[: len(options)])
    return {
        "question": (question or "选哪个？")[:80],
        "options": [
            {"label": label, "text": text[:MAX_TEXT]}
            for label, text in zip(labels, options)
        ],
    }


def is_close(text):
    return bool(_CLOSE.match(_clean(text)))


def is_result_ask(text):
    body = _clean(text)
    return bool(body) and len(body) <= 40 and bool(_RESULT.search(body))


def vote_of(text, poll):
    """把一条回复归到某个选项；归不上返回 ""。"""
    body = _clean(text)
    if not body or len(body) > 30:
        return ""
    lowered = body.upper()
    labels = {opt["label"] for opt in poll["options"]}
    # 第 10 个选项用 ①，直接回这个符号也要认。
    if lowered.strip() in labels:
        return lowered.strip()
    match = re.match(r"^\s*\+?\s*([1-9１-９])(?:\s|$|[.、)）])", lowered)
    if match:
        label = match.group(1).translate(str.maketrans("１２３４５６７８９", "123456789"))
        return label if label in labels else ""
    for option in poll["options"]:
        if option["text"] and option["text"] in body:
            return option["label"]
    if len(lowered) <= 3 and lowered[:1] in labels:
        return lowered[:1]
    return ""


class PollBook:
    """每个群最多一个进行中的投票。过期或截止后保留最后一次结果。"""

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

    def _prune(self):
        now = time.time()
        chats = self.data.setdefault("chats", {})
        for key in list(chats):
            poll = chats[key]
            if not isinstance(poll, dict):
                chats.pop(key, None)
                continue
            if now - float(poll.get("created") or 0) > MAX_AGE:
                chats.pop(key, None)

    def start(self, chat_key, question, options, *, creator=""):
        if not chat_key or len(options or []) < 2:
            return None
        with self.lock:
            self._prune()
            poll = {
                "id": os.urandom(4).hex(),
                "question": str(question or "")[:80],
                "options": list(options)[:MAX_OPTIONS],
                "votes": {},
                "creator": str(creator or "")[:40],
                "created": time.time(),
                "closed": False,
            }
            self.data.setdefault("chats", {})[str(chat_key)[:200]] = poll
            self._save()
            return poll

    def active(self, chat_key):
        with self.lock:
            self._prune()
            poll = self.data.get("chats", {}).get(str(chat_key))
            if not poll or poll.get("closed"):
                return None
            return poll

    def latest(self, chat_key):
        with self.lock:
            return self.data.get("chats", {}).get(str(chat_key))

    def vote(self, chat_key, sender, text):
        """记一票。返回 (poll, changed)；没有进行中的投票返回 (None, False)。"""
        with self.lock:
            poll = self.active(chat_key)
            if not poll or not sender:
                return None, False
            label = vote_of(text, poll)
            if not label:
                return poll, False
            votes = poll.setdefault("votes", {})
            if votes.get(sender) == label:
                return poll, False
            votes[sender] = label
            self._save()
            return poll, True

    def close(self, chat_key):
        with self.lock:
            poll = self.active(chat_key)
            if not poll:
                return None
            poll["closed"] = True
            poll["closed_at"] = time.time()
            self._save()
            return poll


def render_prompt(poll):
    if not poll:
        return ""
    lines = [f"📊 投票：{poll['question']}", ""]
    for option in poll["options"]:
        lines.append(f"{option['label']}. {option['text']}")
    lines.append("")
    lines.append("回复编号就行，改主意直接回新编号；发起人发「截止」出结果。")
    return "\n".join(lines)


def render_result(poll, limit_people=10):
    if not poll:
        return "这个群还没有进行中的投票。"
    votes = poll.get("votes") or {}
    lines = [f"📊 {poll['question']}"]
    total = len(votes)
    lines.append(f"共 {total} 人投票。" + ("" if poll.get("closed") else "（还在进行中）"))
    buckets = []
    for option in poll["options"]:
        people = sorted(who for who, label in votes.items() if label == option["label"])
        buckets.append((option, people))
    buckets.sort(key=lambda pair: len(pair[1]), reverse=True)
    for option, people in buckets:
        head = f"- {option['label']}. {option['text']}：{len(people)} 票"
        if people:
            shown = "、".join(people[:limit_people])
            if len(people) > limit_people:
                shown += f" 等 {len(people)} 人"
            head += f"（{shown}）"
        lines.append(head)
    if total:
        winner, people = buckets[0]
        if people and len(people) > len(buckets[1][1] if len(buckets) > 1 else []):
            lines.append(f"\n目前领先：{winner['text']}")
        elif people:
            lines.append(f"\n目前平票：{buckets[0][0]['text']} / {buckets[1][0]['text']}")
    return "\n".join(lines)
