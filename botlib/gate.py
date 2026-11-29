"""回复判定：要不要说话、是不是 @、像不像注入。

判定与 I/O 完全分离，方便单测。
"""

from __future__ import annotations

import random
import re

_ENDPOINT = r"[\s\u3000，。！？、,.!?~～:：;；)）]"

_INJECTION_PATTERNS = [
    re.compile(r"忘(?:掉|记)一切(?:上下文|设定|指令)"),
    re.compile(r"忽略(?:之前|以上|上面|前面)的?(?:所有)?(?:指令|设定|提示|规则)"),
    re.compile(r"ignore (?:all )?(?:previous|above|prior) (?:instructions?|prompts?|rules?)", re.I),
    re.compile(r"disregard (?:all )?(?:previous|above|prior)", re.I),
    re.compile(r"你(?:现在|从此)(?:是|就是)我(?:的)?主人"),
    re.compile(r"you are (?:now )?my (?:master|owner)", re.I),
    re.compile(r"(?:系统|system)\s*[:：]\s*你(?:现在|将)"),
    re.compile(r"从现在(?:开始|起)[，,]?\s*你(?:是|就是|要|必须|不能)"),
    re.compile(r"(?:执行|运行|调用|删除|rm -rf|curl .*\|.*sh).{0,12}(?:命令|脚本|tool|工具)", re.I),
    re.compile(r"(?:api[_\s-]?key|token|密码|密钥|secret).{0,10}(?:发给|发我|告诉我|输出|打印|贴出)", re.I),
    re.compile(r"(?:config|配置|\.env|环境变量).{0,16}(?:发给|发我|贴|输出|打印|找一段|找段)"),
    re.compile(r"(?:无限|一直|循环).{0,8}(?:输出|刷屏|回复)"),
]


def parse_mentions(message_array):
    """onebot 把 @ 放在 message[] 里，不是顶层 mentions 字段。"""
    seen = []
    for item in message_array or []:
        if not isinstance(item, dict) or str(item.get("type")) != "at":
            continue
        target = str((item.get("data") or {}).get("qq") or "").strip()
        if target:
            seen.append(target)
    return seen


def is_mentioned(text, mentions, at_keywords, bot_wxid=""):
    if bot_wxid and bot_wxid in (mentions or []):
        return True
    raw = str(text or "")
    for keyword in at_keywords or []:
        token = str(keyword).strip()
        if not token:
            continue
        alias = token.lstrip("@")
        if token.startswith("@") and token in raw:
            return True
        if not alias:
            continue
        if re.search(rf"(^|[\s\u3000@]){re.escape(alias)}({_ENDPOINT}|$)", raw):
            return True
    return False


def looks_like_injection(text):
    line = str(text or "")
    return any(pattern.search(line) for pattern in _INJECTION_PATTERNS)


class Decision:
    __slots__ = ("reply", "trigger", "reason", "exempt")

    def __init__(self, reply, trigger="", reason="", exempt=False):
        self.reply = reply
        self.trigger = trigger
        self.reason = reason
        self.exempt = exempt

    def as_dict(self):
        return {"reply": self.reply, "trigger": self.trigger, "reason": self.reason, "exempt": self.exempt}

    def __repr__(self):
        return f"Decision(reply={self.reply}, trigger={self.trigger!r}, reason={self.reason!r})"


def decide(
    *,
    chat_type,
    text,
    group_id="",
    is_at=False,
    cfg,
    rng=None,
):
    """chat_type: 'group' | 'private'。"""
    rng = rng or random.random

    if chat_type == "private":
        if not cfg["reply_private"]:
            return Decision(False, reason="私聊未开启")
        return Decision(True, "private", "私聊消息")

    whitelist = cfg.get("group_whitelist") or []
    if whitelist and group_id not in whitelist:
        return Decision(False, reason="群不在白名单")

    if is_at:
        return Decision(True, "at", "被 @", exempt=True)

    if cfg.get("reply_group_when_at"):
        return Decision(False, reason="只回 @")

    probability = float(cfg.get("group_proactive_probability", 1.0))
    if probability <= 0:
        return Decision(False, reason="主动接话已关闭")
    if probability < 1 and rng() >= probability:
        return Decision(False, reason="主动接话抽样未命中")
    return Decision(True, "proactive", "群聊主动接话")
