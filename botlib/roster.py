"""群内接龙：报名、带人、取消，最后导出名单。

微信群里「接龙」的原始玩法就是一串编号消息：

  1. 小明
  2. 小红 +1
  3. 老王

消息一多，发起人要往上翻着数，还容易漏掉「+1」。这里把它做成一个本地
状态机：bot 发一条带头部的接龙消息，之后按编号收人；「取消」能退出；
「名单」输出当前所有人和总人数（含带的人）。

只认当前群，不改别人的消息，不调模型、不联网。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

MAX_AGE = 3 * 86400
MAX_PEOPLE = 200
MAX_NAME = 24

_CREATE = re.compile(
    r"^\s*(?:请)?(?:发起|开|建|搞|来)(?:一个|个)?\s*(?:接龙|报名)\s*[：:，,]?\s*(.*)$",
    re.S,
)
_LIST = re.compile(r"^\s*(?:接龙)?(?:名单|列表|现在有谁|都有谁|几个人|多少人)\s*[？?]?\s*$")
_CANCEL = re.compile(r"^\s*(?:取消|退出|不去了?|去掉我)\s*(?:接龙|报名)?\s*[。.!！]?\s*$")
_AT = re.compile(r"@\S+\s*")
_ENTRY = re.compile(r"^\s*(\d{1,3})\s*[.、)）．:：]?\s*(.+?)\s*$")
_PLUS = re.compile(r"[+＋]\s*(\d{1,2})")


def _clean(text):
    return _AT.sub("", str(text or "")).strip()


def parse_create(text):
    """「发起接龙 周六爬山」→ (标题, 备注) 或 None。"""
    match = _CREATE.match(_clean(text))
    if not match:
        return None
    title = match.group(1).strip(" ：:，,。.")
    if not title:
        title = "接龙"
    return title[:60]


def is_list_ask(text):
    return bool(_LIST.match(_clean(text)))


def is_cancel(text):
    return bool(_CANCEL.match(_clean(text)))


def parse_entry(text):
    """解析一条接龙回复，返回 (名字, 带人数)。认「3. 小明 +1」和裸「小明 +1」。"""
    body = _clean(text)
    if not body or len(body) > 60:
        return None
    if body.startswith("["):
        return None
    extra = 0
    match = _PLUS.search(body)
    if match:
        extra = min(9, int(match.group(1)))
        body = (body[:match.start()] + body[match.end():]).strip()
    entry = _ENTRY.match(body)
    name = entry.group(2).strip() if entry else body.strip()
    name = name.strip(" ，,。.、;；")
    if not name or len(name) < 1:
        return None
    # 纯数字/纯符号不当名字
    if re.fullmatch(r"[\d\s.、)）:：+-]+", name):
        return None
    # 「收到」「好的」这类回应不算报名
    if re.fullmatch(r"(?:收到|好的?|嗯+|哦+|在|来了?|OK|ok)", name):
        return None
    return name[:MAX_NAME], extra


class RosterBook:
    """每个群最多一个进行中的接龙。"""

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
            roster = chats[key]
            if not isinstance(roster, dict):
                chats.pop(key, None)
            elif now - float(roster.get("created") or 0) > MAX_AGE:
                chats.pop(key, None)

    def start(self, chat_key, title, *, creator=""):
        with self.lock:
            self._prune()
            roster = {
                "id": os.urandom(4).hex(),
                "title": str(title or "接龙")[:60],
                "creator": str(creator or "")[:40],
                "created": time.time(),
                "people": [],
            }
            self.data.setdefault("chats", {})[str(chat_key)[:200]] = roster
            self._save()
            return roster

    def active(self, chat_key):
        with self.lock:
            self._prune()
            return self.data.get("chats", {}).get(str(chat_key))

    def join(self, chat_key, who, text):
        """返回 (roster, added, extra)。同一个人重复发只更新，不重复占位。"""
        with self.lock:
            roster = self.active(chat_key)
            if not roster:
                return None, False, 0
            parsed = parse_entry(text)
            if not parsed:
                return roster, False, 0
            name, extra = parsed
            people = roster.setdefault("people", [])
            for item in people:
                if item["who"] == who:
                    item["name"] = name
                    item["extra"] = extra
                    item["at"] = time.time()
                    self._save()
                    return roster, False, extra
            if len(people) >= MAX_PEOPLE:
                return roster, False, 0
            people.append({
                "who": str(who or "")[:60],
                "name": name,
                "extra": extra,
                "at": time.time(),
            })
            self._save()
            return roster, True, extra

    def leave(self, chat_key, who):
        with self.lock:
            roster = self.active(chat_key)
            if not roster:
                return None, False
            people = roster.setdefault("people", [])
            before = len(people)
            roster["people"] = [item for item in people if item["who"] != who]
            if len(roster["people"]) != before:
                self._save()
                return roster, True
            return roster, False


def render_prompt(roster):
    if not roster:
        return ""
    lines = [f"📋 接龙：{roster['title']}", ""]
    people = roster.get("people") or []
    if not people:
        lines.append("（还没有人报名）")
    for index, item in enumerate(people, 1):
        tail = f" +{item['extra']}" if item.get("extra") else ""
        lines.append(f"{index}. {item['name']}{tail}")
    lines.append("")
    lines.append("回复「你的名字 +1」报名，说「取消」退出，说「名单」看当前名单。")
    return "\n".join(lines)


def render_list(roster):
    if not roster:
        return "这个群现在没有进行中的接龙。"
    people = roster.get("people") or []
    total = sum(1 + int(item.get("extra") or 0) for item in people)
    lines = [f"📋 {roster['title']}：{len(people)} 人报名，共 {total} 人"]
    for index, item in enumerate(people, 1):
        tail = f" +{item['extra']}" if item.get("extra") else ""
        lines.append(f"{index}. {item['name']}{tail}")
    if not people:
        lines.append("（还没有人报名）")
    return "\n".join(lines)
