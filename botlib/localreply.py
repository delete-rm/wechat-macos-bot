"""模型不可用时的本地兜底。

产品化的关键不是「永远有答案」，而是**故障时行为可预期**：

  - 群里被 @、或者私聊问话，不能一个字都不回，否则用户以为 bot 死了；
  - 也不能装懂编答案。这里只处理不依赖模型的简单场景（打招呼、道谢、
    晚安、问在不在），其余统一承认「这会儿连不上模型，回头再说」；
  - 同一会话 10 分钟内只兜一次，避免网关挂了以后每条消息都刷同一句。

全本地、零 token，失败也不抛异常。
"""

from __future__ import annotations

import re
import time

_GREET = re.compile(
    r"^(?:hi|hello|在吗|在不在|在么|有人吗|哈喽|嗨|早上好|早|晚上好)[?？!！~～。 ]*$",
    re.I,
)
_THANKS = re.compile(r"^(?:谢谢|谢了|感谢|thanks|thx|3q)[!！~～。 ]*$", re.I)
_BYE = re.compile(r"^(?:晚安|睡了|拜拜|再见|回见|bye)[!！~～。 ]*$", re.I)
_LAUGH = re.compile(r"^(?:哈+|笑死|hhh+|233+)[!！?？~～。 ]*$", re.I)

GREETING = "在的，刚看到。"
THANKS = "客气啦。"
BYE = "晚安，早点休息。"
LAUGH = "哈哈。"
UNKNOWN = "我这会儿脑子有点转不动，晚点再回你。"

LAST = {}
GAP_SECONDS = 600


def _once(key, text, now=None):
    now = time.time() if now is None else float(now)
    last = float(LAST.get(key) or 0)
    if now - last < GAP_SECONDS:
        return ""
    LAST[key] = now
    if len(LAST) > 800:
        cutoff = now - GAP_SECONDS
        for stale in [k for k, ts in LAST.items() if ts < cutoff]:
            LAST.pop(stale, None)
    return text


def reply(text, *, key="", now=None):
    """返回一句本地兜底；不该说话时返回空串。

    只有明确在叫 bot 的内容才会得到回复：闲聊刷屏时沉默比刷「我在」更体面。
    """
    body = str(text or "").strip()
    if not body or len(body) > 40:
        return ""
    if _GREET.match(body):
        return _once(key + "|greet", GREETING, now)
    if _THANKS.match(body):
        return _once(key + "|thanks", THANKS, now)
    if _BYE.match(body):
        return _once(key + "|bye", BYE, now)
    if _LAUGH.match(body):
        return _once(key + "|laugh", LAUGH, now)
    if "?" in body or "？" in body or body.endswith(("吗", "呢")):
        return _once(key + "|unknown", UNKNOWN, now)
    return ""
