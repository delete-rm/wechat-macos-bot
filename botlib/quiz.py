"""群规考试：把群公告/知识库变成几道选择题，新人答完给分。

群里新人反复问同样的问题，是因为规则太长没人看。这里把知识库条目
（或最新公告）自动变成 3~4 道题：每题给一个正确项和两个干扰项，干扰项
从其它条目借来，避免答案一眼就能猜。

只做本地拼题和判分，不调模型。答完可以看错题对应哪条规则。
"""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time

MAX_QUESTIONS = 5
MAX_AGE = 2 * 86400

_CREATE = re.compile(
    r"^\s*(?:来|出|开始|搞)?(?:个|一场|一个)?\s*"
    r"(?:群规|规则|新人)?\s*(?:考试|测试|小测|quiz)\s*[。.!！]?\s*$"
)
_ANSWER = re.compile(r"^\s*(\d{1,2})\s*[.、)）:：]?\s*([A-Ca-c])\s*$")


def parse_create(text):
    return bool(_CREATE.match(str(text or "").strip()))


def parse_answer(text):
    match = _ANSWER.match(str(text or ""))
    if not match:
        return None
    return int(match.group(1)), match.group(2).upper()


def build(rows, *, limit=MAX_QUESTIONS, seed=None):
    """rows 是 [(标题, 内容)]，返回题目列表。条目不足 2 条时返回空。"""
    pool = [
        (str(title or "").strip(), str(body or "").strip())
        for title, body in rows or []
        if str(body or "").strip()
    ]
    if len(pool) < 2:
        return []
    rng = random.Random(seed) if seed is not None else random.Random()
    picked = pool[:]
    rng.shuffle(picked)
    picked = picked[: max(1, int(limit or MAX_QUESTIONS))]
    questions = []
    for index, (title, body) in enumerate(picked):
        # 正确答案取本条正文；干扰项从其它条目借，避免「最长的是答案」。
        others = [other[1] for other in pool if other[1] != body]
        if len(others) < 2:
            continue
        wrong = rng.sample(others, 2)
        choices = [
            {"key": "A", "text": body[:80], "right": True},
            {"key": "B", "text": wrong[0][:80], "right": False},
            {"key": "C", "text": wrong[1][:80], "right": False},
        ]
        rng.shuffle(choices)
        for pos, choice in enumerate(choices):
            choice["key"] = "ABC"[pos]
        questions.append({
            "no": index + 1,
            "title": title or f"第 {index + 1} 条",
            "choices": choices,
        })
    return questions


def render(questions):
    if not questions:
        return "知识库里还没有足够的条目，先让群主发一条群公告或说「记住 规则：…」。"
    lines = ["📝 群规小测（每题回「题号+选项」，例如 1A）", ""]
    for item in questions:
        lines.append(f"{item['no']}. {item['title']}")
        for choice in item["choices"]:
            lines.append(f"   {choice['key']}. {choice['text']}")
        lines.append("")
    return "\n".join(lines).strip()


def grade(questions, answers):
    """answers: {题号: 'A'}。返回 (正确数, 总题数, 错题列表)。"""
    right = 0
    wrong = []
    for item in questions:
        picked = answers.get(item["no"])
        correct = next((c for c in item["choices"] if c["right"]), None)
        if not correct:
            continue
        if picked == correct["key"]:
            right += 1
        else:
            wrong.append({
                "no": item["no"],
                "title": item["title"],
                "picked": picked or "",
                "correct": correct["key"],
                "text": correct["text"],
            })
    return right, len(questions), wrong


def render_result(right, total, wrong):
    lines = [f"📝 得分：{right}/{total}"]
    if not wrong:
        lines.append("全对，群规已经拿捏了。")
        return "\n".join(lines)
    lines.append("")
    lines.append("错题：")
    for item in wrong:
        lines.append(
            f"- 第 {item['no']} 题（{item['title']}）：你选 {item['picked'] or '未答'}，"
            f"正确 {item['correct']}。{item['text']}"
        )
    return "\n".join(lines)


class QuizBook:
    """每个群一份进行中的考试；答完或过期后清掉。"""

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
            item = chats[key]
            if not isinstance(item, dict) or now - float(item.get("created") or 0) > MAX_AGE:
                chats.pop(key, None)

    def start(self, chat_key, questions):
        with self.lock:
            self._prune()
            quiz = {
                "id": os.urandom(4).hex(),
                "questions": questions,
                "answers": {},
                "created": time.time(),
            }
            self.data.setdefault("chats", {})[str(chat_key)[:200]] = quiz
            self._save()
            return quiz

    def active(self, chat_key):
        with self.lock:
            self._prune()
            return self.data.get("chats", {}).get(str(chat_key))

    def answer(self, chat_key, who, no, choice):
        with self.lock:
            quiz = self.active(chat_key)
            if not quiz or not who:
                return None, False
            answers = quiz.setdefault("answers", {}).setdefault(str(who), {})
            if answers.get(str(no)) == str(choice):
                return quiz, False
            answers[str(no)] = str(choice)
            self._save()
            return quiz, True

    def finish(self, chat_key):
        with self.lock:
            quiz = self.active(chat_key)
            if not quiz:
                return None
            self.data.setdefault("chats", {}).pop(str(chat_key), None)
            self._save()
            return quiz
