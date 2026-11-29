"""23:30 的晚安：到点主动说一句，一天只说一次。

人设里写的是"这一条只在定时任务触发时生效，不是你自己到点就会说话"，
所以触发逻辑必须在这里，不能指望模型自己想起来。

三条刻意的约束：

  一天一次    按本地日期记账，重启、改配置都不会重复发。
  过时不补    只在目标时间后 grace 分钟内发。半夜两点开机还补一句"晚安"
              是错的——那会儿人要么睡了，要么在熬夜，都不需要这句。
  不重样      最近几晚说过的句子带进 prompt 当反面例子。不这么做，
              模型会连着几天都是"该睡了呀"。

状态存 <state_dir>/night.json，只记日期和说过的话，不含聊天内容。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

HHMM = re.compile(r"^\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*$")


def parse_hhmm(text, default=(23, 30)):
    """'23:30' → (23, 30)。写错了退回默认，不让一个错字把整条功能关掉。"""
    match = HHMM.match(str(text or ""))
    if not match:
        return default
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return default
    return hour, minute


def day_key(when=None):
    return time.strftime(
        "%Y-%m-%d", time.localtime(when if when is not None else time.time())
    )


def due_at(now, hhmm, grace_minutes=25):
    """现在该不该发。返回 (是否到点, 距目标多少分钟)。

    窗口算法：过目标时间 0~grace 分钟内算"到点"，超出就放弃今天。
    只比较当天的分钟数，所以目标 00:10 这种跨零点写法也不用特殊处理。
    """
    hour, minute = parse_hhmm(hhmm) if isinstance(hhmm, str) else hhmm
    local = time.localtime(now)
    target = hour * 60 + minute
    current = local.tm_hour * 60 + local.tm_min
    delta = current - target
    return 0 <= delta <= max(0, int(grace_minutes)), delta


def trim_sentence(text, limit=40):
    """压到 limit 字以内。优先在句读处截，实在没有才硬切。

    截断是兜底：prompt 里已经要求 40 字以内，但模型偶尔会超。
    硬切会切出半句话，所以在标点处断开更像人话。
    """
    body = str(text or "").strip()
    if len(body) <= limit:
        return body
    window = body[:limit]
    cut = max((window.rfind(ch) for ch in "。！？!?…~～"), default=-1)
    if cut >= limit // 2:
        return window[: cut + 1].strip()
    return window.strip()


def target_list(raw):
    """把配置里的目标拆成 [(会话 key, 发送目标, chat_type)]。

    配置写法很宽松，方便手填：
      12345678901@chatroom         → 群
      group:12345678901@chatroom   → 同上
      wxid_xxx / user:wxid_xxx     → 私聊
    其它写法丢弃并返回在 invalid 里，让界面/日志能提示，而不是静默不发。
    """
    good, invalid = [], []
    seen = set()
    for piece in re.split(r"[,，\s]+", str(raw or "")):
        text = piece.strip()
        if not text:
            continue
        if text.startswith("group:"):
            target = text.split(":", 1)[1].strip()
            kind = "group"
        elif text.startswith("user:"):
            target = text.split(":", 1)[1].strip()
            kind = "private"
        elif text.endswith("@chatroom"):
            target = text
            kind = "group"
        elif text.startswith("wxid_"):
            target = text
            kind = "private"
        else:
            invalid.append(text)
            continue
        if not target:
            invalid.append(text)
            continue
        key = f"group:{target}" if kind == "group" else f"user:{target}"
        if key in seen:
            continue
        seen.add(key)
        good.append((key, target, kind))
    return good, invalid


# 今晚还在低落的样子。只看最近一小段窗口，不翻历史——
# 白天被骂了、晚上已经缓过来，不该影响"要不要纠缠"的判断。
_SAD = (
    "难受", "崩溃", "想哭", "哭", "委屈", "撑不住", "失眠", "睡不着",
    "焦虑", "压力", "烦死", "难受死", "抑郁", "不想活", "分手", "吵架",
)


def still_low(window, seconds=3600, now=None):
    """这个窗口最近一小时里有没有人在难受。True 时晚安要写成"再陪你一会儿"。"""
    if window is None:
        return False
    now = now if now is not None else time.time()
    for line in reversed(window.lines or []):
        if now - line.get("ts", now) > seconds:
            break
        if line.get("role") != "user":
            continue
        text = str(line.get("text") or "")
        if any(word in text for word in _SAD):
            return True
    return False


def build_prompt(*, limit=40, recent=(), still_low_flag=False):
    """拼晚安那一轮的 user 内容。

    不把历史整段塞进去：这条要短，而且人设里已经写好了怎么说。
    只带"不重样"和"今晚有人难受"两个变量。
    """
    lines = [
        "现在是到点说晚安的时候。发一条，不要多于 %d 字。" % int(limit),
        "困一点、短一点、直接说，不要报时，不要解释为什么现在说。",
        "不要写成祝福语，不要说「好梦」「晚安啦」以外的套话堆砌。",
    ]
    if recent:
        lines.append(
            "最近几晚你已经说过这些，今晚必须换一种说法，别重复："
        )
        lines.extend(f"  · {text}" for text in recent)
    if still_low_flag:
        lines.append(
            "今晚有人还在难受。不要催他睡，先说一句你还撑着陪他，"
            "比如「那我再撑十分钟」「你说，我听着」这种。"
        )
    else:
        lines.append("没人应就别追第二条。这一条发完就安静。")
    return "\n".join(lines)


class NightBook:
    """每天一次 + 最近说过的话。线程安全，读写失败都不影响聊天。"""

    def __init__(self, state_dir, keep=7):
        self.path = os.path.join(state_dir, "night.json")
        self.keep = int(keep)
        self._lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        try:
            directory = os.path.dirname(self.path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1)
                handle.write("\n")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def last_date(self, key):
        entry = self._load().get(str(key or "")) or {}
        return str(entry.get("date") or "")

    def recent(self, key, limit=7):
        entry = self._load().get(str(key or "")) or {}
        texts = [str(x) for x in (entry.get("texts") or []) if str(x).strip()]
        return texts[-int(limit):]

    def mark(self, key, text, when=None):
        """记下今晚发过。只在发送成功后才调。"""
        key = str(key or "")
        if not key:
            return
        with self._lock:
            data = self._load()
            entry = data.get(key) or {}
            texts = [str(x) for x in (entry.get("texts") or []) if str(x).strip()]
            body = str(text or "").strip()
            if body:
                texts.append(body)
            data[key] = {
                "date": day_key(when),
                "texts": texts[-self.keep:],
                "updated": int(when if when is not None else time.time()),
            }
            self._save(data)

    def status(self):
        data = self._load()
        return {
            key: {
                "date": value.get("date") or "",
                "recent": (value.get("texts") or [])[-3:],
                "updated": value.get("updated"),
            }
            for key, value in data.items()
        }
