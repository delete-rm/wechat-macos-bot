"""未完成话题跟进：把「下周三搬家」「明天发你报价」记下来，到点问一句。

为什么这件事值得单独做：

  现有记忆是「发生过什么」的压缩摘要，是一团感觉。承诺是**结构化的事实**：
  谁、对谁、什么时候、答应做什么。它们会过期、会兑现、会被忘掉，正需要
  一个带状态的清单，而不是一段会被截断的散文。

约束（都是为了避免变成骚扰）：

  1. 只在高置信时记录。宁可漏记，也不要每到整点就问「你昨天说要喝水」。
  2. 每个话题只跟进一次。问过就标记，不反复追问。
  3. 深夜不发，默认给 2 天宽容期，过期太久就当没这回事。
  4. 不追问已经有人在聊的话题：如果会话最近有消息，说明人家自己接上了。

状态存 <state_dir>/followups.json。只存时间、主题和原话，不复制整段聊天。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid

MAX_ITEMS = 200
MAX_TOPIC_CHARS = 60
# 到期后多久之内还值得问。超过就算了——隔三天再问「搬家搬完了吗」很怪。
DEFAULT_GRACE_DAYS = 2
# 深夜不主动开口。
QUIET_FROM, QUIET_TO = 0, 8

# 明确的时间承诺。宁窄勿宽：只认能落到具体日期的时间，不认「以后」「改天」
# 「有空」——那些无法触发。
_REL_DAY = re.compile(r"(今天|明天|后天|大后天)")
_WEEKDAY = re.compile(r"(下|这|本)?(?:周|星期|礼拜)([一二三四五六日天1-7])")
_DATE = re.compile(r"(\d{1,2})\s*(?:月|/)\s*(\d{1,2})\s*(?:日|号)?")

# 承诺/待办的动作词。必须和「我/你/咱们」一起出现，否则「这个方案明天上线」
# 这种第三方陈述会被误记成待办。
_PROMISE_VERB = re.compile(
    r"(搬家|搬去|发你|发我|给你|发给我|给你发|联系|回复你|回你|答复|确认|报价|"
    r"面试|体检|考试|交材料|提交|签合同|签约|出差|回老家|做手术|复诊|"
    r"提货|取货|还钱|转账|寄|送货|上门|开会|汇报|答辩|结果出来|"
    r"资料|合同|发票)"
)
_PROMISE_OWNER = re.compile(r"(咱们|我们|咱|我|你)")
# 「已经搬完了」这种过去式不该再跟进。
_DONE = re.compile(r"(已经|刚刚|刚|早就)(搬|发|弄|做|交|签|联系|回|确认|到|结束|完)")

DEFAULT_HOUR = 10


def _topic(text):
    body = re.sub(r"\s+", " ", str(text or "")).strip()
    # 去掉 @ 和引用前缀，留下的才是真正的「事」。
    body = re.sub(r"@\S+\s*", "", body)
    return body[:MAX_TOPIC_CHARS]


def _resolve_day(text, now):
    """把「明天/下周三/3月5日」解析成当天 0 点的时间戳。解析不出返回 0。"""
    local = time.localtime(now)
    today = time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
    ))
    relative = {"今天": 0, "明天": 1, "后天": 2, "大后天": 3}
    hit = _REL_DAY.search(text)
    if hit:
        return today + relative[hit.group(1)] * 86400
    hit = _WEEKDAY.search(text)
    if hit:
        names = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
                 "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6}
        wanted = names.get(hit.group(2))
        if wanted is None:
            return 0
        prefix = (hit.group(1) or "").strip()
        delta = (wanted - local.tm_wday) % 7
        if prefix == "下":
            # 「下周三」在周日说，指的是 10 天后，不是 3 天后。
            delta = delta or 7
        elif prefix in ("这", "本"):
            pass
        else:
            delta = delta or 7
        return today + delta * 86400
    hit = _DATE.search(text)
    if hit:
        month, day = int(hit.group(1)), int(hit.group(2))
        try:
            target = time.mktime((local.tm_year, month, day, 0, 0, 0, 0, 0, -1))
        except (ValueError, OverflowError):
            return 0
        # 已经过去的日期多半指明年（「12月28日」在 1 月说）。
        if target < today - 86400:
            try:
                target = time.mktime((local.tm_year + 1, month, day, 0, 0, 0, 0, 0, -1))
            except (ValueError, OverflowError):
                return 0
        return target
    return 0


def parse(text, now=None):
    """从一句原话里抽出一条待办。抽不出返回 None。

    owner 用「我」还是「你」很关键：
      「我明天发你」= 对方要做的，到期该问对方进度；
      「你明天发我」= 我答应的，到期该主动交代。
    """
    raw = str(text or "").strip()
    if not raw:
        return None
    if _DONE.search(raw):
        return None
    verb = _PROMISE_VERB.search(raw)
    if not verb:
        return None
    # 只认**动作词之前**的人称。「明天发你」里的「你」是宾语，不是主语；
    # 按整句找会把它误判成「对方答应的事」，到期就去催错人。
    owner = None
    for candidate in _PROMISE_OWNER.finditer(raw[: verb.start()]):
        owner = candidate
    owner_name = owner.group(1) if owner else "我"
    day = _resolve_day(raw, now if now is not None else time.time())
    if not day:
        return None
    return {
        "day": day,
        "topic": _topic(raw),
        "verb": verb.group(1),
        "owner": owner_name,
        # 同一句话反复出现时不重复建条。用原话归一化做键，够稳也够简单。
        "key": re.sub(r"\s+", "", raw)[:80],
    }


def _day_key(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class FollowUpBook:
    """待办清单。文件小，直接整份读写；和 night/care 用同一套风格。"""

    def __init__(self, path, clock=None):
        self.path = path
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._cache = None
        self._mtime = 0.0

    def _load(self):
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            return {"items": []}
        if self._cache is not None and mtime == self._mtime:
            return self._cache
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {"items": []}
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return {"items": []}
        self._cache = data
        self._mtime = mtime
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
        self._cache = data
        self._mtime = os.path.getmtime(self.path)

    def add(self, chat_key, sender, parsed, chat_type="", chat_name="", assignee=""):
        if not parsed:
            return None
        with self._lock:
            data = self._load()
            items = data.setdefault("items", [])
            for item in items:
                if item.get("key") == parsed["key"] and item.get("chat_key") == chat_key:
                    return None
            now = self._clock()
            entry = {
                "id": uuid.uuid4().hex[:12],
                "chat_key": chat_key,
                "chat_type": chat_type,
                "chat_name": chat_name,
                "sender": sender,
                "owner": parsed["owner"],
                "verb": parsed["verb"],
                "topic": parsed["topic"],
                "key": parsed["key"],
                "day": parsed["day"],
                "created_at": now,
                "status": "open",
                # 群里 @ 了具体某人时，责任人是那个人；留空表示沿用原来的
                # 「谁说的谁负责」逻辑。
                "assignee": str(assignee or "")[:40],
            }
            items.append(entry)
            if len(items) > MAX_ITEMS:
                # 先丢最老的已关闭项，再丢最老的未关闭项。
                items.sort(key=lambda i: (i.get("status") != "open", i.get("created_at") or 0))
                data["items"] = items[-MAX_ITEMS:]
            self._save(data)
            return entry

    def due(self, now=None, grace_days=DEFAULT_GRACE_DAYS):
        """到点且还在宽容期内、还没问过的条目。"""
        now = self._clock() if now is None else float(now)
        hour = time.localtime(now).tm_hour
        if QUIET_FROM <= hour < QUIET_TO:
            return []
        grace = float(grace_days or 0) * 86400
        with self._lock:
            data = self._load()
            ready = []
            changed = False
            for item in data.get("items") or []:
                if item.get("status") != "open":
                    continue
                # 当天早上 10 点之后再问：凌晨刚过 0 点就问「今天不是要搬家吗」
                # 太像打卡，不像人。
                at = float(item.get("day") or 0) + DEFAULT_HOUR * 3600
                if now < at:
                    continue
                # 刚说完就追问很怪：「我今天下午交材料」不该在 14:01 就收到
                # 「交了吗」。至少隔两小时，跨天的情况天然满足。
                if now - float(item.get("created_at") or 0) < 2 * 3600:
                    continue
                # grace 已经是秒；再乘一次 86400 会让宽限期变成几百年，
                # 过期待办永远不会被清掉。
                if grace and now - at > grace:
                    item["status"] = "expired"
                    changed = True
                    continue
                ready.append(dict(item))
            if changed:
                self._save(data)
        ready.sort(key=lambda item: item.get("day") or 0)
        return ready

    def mark(self, item_id, status="asked"):
        with self._lock:
            data = self._load()
            for item in data.get("items") or []:
                if item.get("id") == item_id:
                    item["status"] = status
                    item["asked_at"] = self._clock()
                    self._save(data)
                    return True
        return False

    def list(self, status="", limit=50):
        with self._lock:
            items = list(self._load().get("items") or [])
        if status:
            items = [item for item in items if item.get("status") == status]
        items.sort(key=lambda item: item.get("day") or 0)
        return items[: max(1, int(limit or 50))]

    def stats(self):
        with self._lock:
            items = list(self._load().get("items") or [])
        return {
            "total": len(items),
            "open": sum(1 for item in items if item.get("status") == "open"),
            "prompted": sum(1 for item in items if item.get("status") == "prompted"),
            "asked": sum(1 for item in items if item.get("status") == "asked"),
            "expired": sum(1 for item in items if item.get("status") == "expired"),
        }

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


def build_prompt(item):
    """到点跟进那一轮的指令。短、带上下文、不催命。"""
    assignee = str(item.get("assignee") or "").strip()
    if assignee:
        # 群里明确 @ 了某人：只问那个人，不要问整个群。
        stance = (
            f"这件事当时是交给「{assignee}」的。只问 {assignee} 的进展，"
            "不要@其他人，也不要替对方下结论。"
        )
    elif item.get("owner") in ("你", "我"):
        # 「你明天发我」= 我答应过，主动交代进度。
        stance = "这是你之前答应对方的事，主动说一下现在的进展，别让对方来催。"
    else:
        stance = "这是对方之前提过的事，随口关心一下进展，不要像催办。"
    return "\n".join([
        "前几天在聊天里提到过这件事：",
        f"- 时间：{_day_key(item.get('day') or 0)}",
        f"- 事情：{item.get('topic')}",
        stance,
        "只用一两句，自然接话，不要复述这条提示，也不要提「记录」「档案」。",
    ])


def day_label(ts):
    return _day_key(ts) if ts else ""
