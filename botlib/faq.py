"""重复问题库：群里同一个问题被问过几次之后，下次直接给出以前的答案。

为什么值得做：

  新人群里 80% 的问题是重复的（怎么进群、报价多少、几点开会）。
  这些答案早就有人说过，但沉在聊天记录里，每次都要再问一遍。

这里的做法完全本地、可解释：

  1. 找问句（问号、吗/呢、怎么/多少/能不能 等）；
  2. 找它之后 15 分钟内、**另一个人**给出的非问句回答；
  3. 同一个问题按词归一，累计被几个不同的人问过；
  4. 达到门槛（默认 3 次）才进入「可自动回答」。

两个安全阀：

  - 默认关闭，开了也只在这个群里答过的问题上生效；
  - 有人说「答错了」，就把这个问题拉黑，之后不再自动答。

不调模型：答案就是当时那个人说的原话，改写成「之前有人问过」。
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter

from . import insight

MAX_ANSWER_CHARS = 160
MAX_QUESTION_CHARS = 120
QUESTION_SAMPLE = 80
ANSWER_WINDOW = 15 * 60
MIN_ASKS = 3

_QUESTION = re.compile(
    r"[?？]\s*$|(?:吗|呢|么)\s*[?？]?\s*$|"
    r"(怎么|怎样|如何|多少|几点|在哪|哪里|能不能|可不可以|有没有|是不是|要不要|"
    r"谁(?:能|会|知道)|求问|请问|问一下)"
)
_NOISE = re.compile(
    r"^\[(?:图片|语音|表情|视频|文件|链接)|^https?://|^(?:哈|呵|嘿|嗯|哦|啊)+$"
)
_STRIP = re.compile(r"[\s，,。.！!？?、；;：:~～…]+")
_AT = re.compile(r"@\S+\s*")

# 「可以，我来改」「好，我去问一下」这类是**个人承诺**，不是可复用的答案。
# 拿它当常见问题答案会让 bot 替别人答应事情，属于最危险的一类错误。
_COMMITMENT = re.compile(
    r"^(?:好|行|可以|没问题|OK|ok)?[，,、\s]*"
    r"我(?:来|去|先|再|马上|这就|回头|晚点|下午|明天)?"
    r"(?:改|发|看|问|处理|安排|弄|写|做|跟|确认|试试|查|对接|拉|建|定|约)"
)
# 句子中间的第一人称计划也算承诺：「方案我下午改」「我回头发你」。
# 这类话复述出去等于 bot 替别人答应了事情。
_PERSONAL_PLAN = re.compile(
    r"我(?:今天|明天|后天|上午|下午|晚上|马上|回头|晚点|稍后|这就|先|再)?"
    r"(?:改|发|看|问|处理|安排|弄|写|做|跟|确认|查|对接|拉|建|定|约|来|去)"
)
# 纯应答没有信息量，重复它等于刷屏。
_ACK = re.compile(r"^(?:好的?|行|可以|收到|嗯+|哦+|OK|ok|辛苦了?|谢谢)[。.!！~～]*$")
# 短答案只有带具体信息（时间/价格/地点/数字）才值得复用，例如「九点」。
_CONCRETE = re.compile(r"\d|[一二三四五六七八九十百千万两]|点|号|楼|元|块|折|天|周|月")


def is_question(text):
    body = _AT.sub("", str(text or "")).strip()
    if not body or len(body) > MAX_QUESTION_CHARS or _NOISE.match(body):
        return False
    return bool(_QUESTION.search(body))


def normalize(text):
    """按实词归一，让「几点开会？」和「几点开会呀」算同一个问题。"""
    body = _AT.sub("", str(text or "")).strip()
    # 「呀/啊/呢/吧」这类语气词会把二元词切出「会呀」这种新碎片，
    # 同一句问题就被算成两次。先剥掉句尾语气词再分词。
    body = re.sub(r"[呀啊呢吧嘛哈哟哦]+[?？!！。.]*\s*$", "", body)
    words = sorted(insight._tokens(body))
    return "|".join(words[:24])


def _clean(text):
    return _AT.sub("", str(text or "")).strip()[:MAX_ANSWER_CHARS]


def _answer_after(rows, index, asker):
    stamp = float(rows[index].get("ts") or 0)
    for later in rows[index + 1:]:
        if float(later.get("ts") or 0) - stamp > ANSWER_WINDOW:
            break
        who = str(later.get("sender") or "")
        text = _clean(later.get("text"))
        if not who or who == asker or not text:
            continue
        if _NOISE.match(text) or is_question(text):
            continue
        if _ACK.match(text) or _COMMITMENT.match(text) or _PERSONAL_PLAN.search(text):
            continue
        # 太短的「嗯」「好」没信息；但「九点」「3 楼」是真答案。
        if len(text) < 4 and not _CONCRETE.search(text):
            continue
        return text
    return ""


def collect(store, *, chat_key="", days=180, min_asks=MIN_ASKS, now=None):
    """扫档案，返回候选问题。

    每项：{key, question, answer, asks, askers, ready, alternatives}
    """
    now = time.time() if now is None else float(now)
    since = now - max(1, int(days or 180)) * 86400
    rows = store.events_since(since, chat_key=chat_key, limit=30000, max_chars=400)
    rows = sorted(
        (row for row in rows if row.get("role") != "bot"),
        key=lambda row: float(row.get("ts") or 0),
    )
    groups = {}
    for index, item in enumerate(rows):
        text = _clean(item.get("text"))
        if not is_question(text):
            continue
        key = normalize(text)
        if not key:
            continue
        asker = str(item.get("sender") or "某人")
        entry = groups.setdefault(key, {
            "key": key,
            "question": text[:QUESTION_SAMPLE],
            "asks": 0,
            "askers": set(),
            "answers": Counter(),
            "last_ts": 0.0,
        })
        entry["asks"] += 1
        entry["askers"].add(asker)
        entry["last_ts"] = max(entry["last_ts"], float(item.get("ts") or 0))
        answer = _answer_after(rows, index, asker)
        if answer:
            entry["answers"][answer] += 1

    result = []
    for entry in groups.values():
        answer = ""
        alternatives = []
        if entry["answers"]:
            ranked = entry["answers"].most_common(3)
            answer = ranked[0][0]
            alternatives = [text for text, _count in ranked[1:]]
        result.append({
            "key": entry["key"],
            "question": entry["question"],
            "answer": answer,
            "asks": entry["asks"],
            "askers": len(entry["askers"]),
            "last": time.strftime("%m-%d %H:%M", time.localtime(entry["last_ts"])),
            "last_ts": entry["last_ts"],
            "ready": bool(answer) and entry["asks"] >= max(1, int(min_asks or MIN_ASKS)),
            "alternatives": alternatives,
        })
    result.sort(key=lambda item: (item["asks"], item["last_ts"]), reverse=True)
    return result


def find(store, question, *, chat_key="", days=180, min_asks=MIN_ASKS, now=None):
    """按一条新问题找已就绪的条目；找不到返回 None。"""
    key = normalize(question)
    if not key:
        return None
    for item in collect(
        store, chat_key=chat_key, days=days, min_asks=min_asks, now=now
    ):
        if item["key"] == key:
            return item if item["ready"] else None
    return None


def render(item):
    """自动回答的措辞：明确说这是以前的答案，不冒充当下判断。"""
    if not item:
        return ""
    answer = str(item.get("answer") or "").strip()
    if not answer:
        return ""
    return f"之前有人问过「{item['question']}」，当时的回答是：{answer}"


class FAQState:
    """人工干预：拉黑、置顶答案、自动回答冷却。"""

    def __init__(self, path):
        self.path = str(path)
        self.data = self._load()
        self.lock = __import__("threading").RLock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                raise ValueError
        except (OSError, ValueError):
            data = {}
        return {
            "blocked": [str(key) for key in data.get("blocked") or []],
            "pinned": {
                str(key): str(value)[:MAX_ANSWER_CHARS]
                for key, value in (data.get("pinned") or {}).items()
            },
            "asked": {
                str(key): float(value)
                for key, value in (data.get("asked") or {}).items()
            },
            # 上一次自动回答的是哪个问题。「刚才答错了」要能指回它，
            # 否则只能靠猜，容易把无关问题拉黑。
            # 按会话记「上一次自动答的是哪题」：A 群说「答错了」不该
            # 把 B 群刚答过的问题拉黑。
            "last": {
                str(chat): {
                    "key": str(value.get("key") or ""),
                    "ts": float(value.get("ts") or 0),
                }
                for chat, value in (data.get("last") or {}).items()
                if isinstance(value, dict)
            },
        }

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
        temp = self.path + ".tmp"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, indent=2)
            os.replace(temp, self.path)
        except OSError:
            pass

    def blocked(self, key):
        with self.lock:
            return str(key) in self.data["blocked"]

    def block(self, key):
        with self.lock:
            key = str(key)
            if key not in self.data["blocked"]:
                self.data["blocked"].append(key)
                self._save()
            return True

    def unblock(self, key):
        with self.lock:
            key = str(key)
            if key in self.data["blocked"]:
                self.data["blocked"].remove(key)
                self._save()
            return True

    def pin(self, key, answer):
        with self.lock:
            key = str(key)
            answer = str(answer or "").strip()[:MAX_ANSWER_CHARS]
            if answer:
                self.data["pinned"][key] = answer
            else:
                self.data["pinned"].pop(key, None)
            self._save()
            return True

    def pinned(self, key):
        with self.lock:
            return self.data["pinned"].get(str(key), "")

    def may_answer(self, key, cooldown_hours=12, now=None):
        """同一问题在冷却期内只自动答一次，避免变成复读机。"""
        now = time.time() if now is None else float(now)
        with self.lock:
            last = float(self.data["asked"].get(str(key)) or 0)
            return now - last >= max(1, float(cooldown_hours or 12)) * 3600

    def mark_asked(self, key, now=None, chat_key=""):
        now = time.time() if now is None else float(now)
        with self.lock:
            self.data["asked"][str(key)] = now
            self.data["last"][str(chat_key or "")] = {
                "key": str(key),
                "ts": now,
            }
            # 只留最近 50 个会话，避免记录无限长。
            recent = sorted(
                self.data["last"].items(),
                key=lambda pair: float(pair[1].get("ts") or 0),
            )
            self.data["last"] = dict(recent[-50:])
            # 只留最近 500 条，防止文件无限长。
            items = sorted(self.data["asked"].items(), key=lambda pair: pair[1])
            self.data["asked"] = dict(items[-500:])
            self._save()

    def last_answered(self, max_age_seconds=600, now=None, chat_key=""):
        """最近一次自动回答的问题，只在短时间内有效。"""
        now = time.time() if now is None else float(now)
        with self.lock:
            entry = self.data["last"].get(str(chat_key or "")) or {}
            key = str(entry.get("key") or "")
            stamp = float(entry.get("ts") or 0)
            if not key or now - stamp > max(60, float(max_age_seconds or 600)):
                return ""
            return key

    def view(self):
        with self.lock:
            return {
                "blocked": list(self.data["blocked"]),
                "pinned": dict(self.data["pinned"]),
            }
