"""群内待办分派：从「@小王 明天把报价发我」里抽出责任人。

followup 只记「有事、哪天、什么动作」，但不知道**该谁做**——它默认
说话的对方负责。群里 @ 了具体某人时，责任人是那个人，不是提问者。

这个模块只做一件事：从一条带 @ 的消息里判断责任人，并把责任人字段补进
followup 的条目。判断不出来就返回空，退回原来的逻辑，不猜。

规则（按可信度从高到低）：

  1. 「请/麻烦/让/叫 + 名字 + 动作」→ 被请的人负责；
  2. 句首 @ 的人 + 动作 → 被 @ 的人负责；
  3. 句中出现「你」且没有 @ → 当前对话对象负责。
"""

from __future__ import annotations

import re

AT = re.compile(r"@([^\s@,，:：]{1,24})")
REQUEST = re.compile(r"(?:请|麻烦|让|叫|帮)\s*([^\s，,。！!？?]{1,12})")
ACTION = re.compile(
    r"(发|给|交|提交|确认|回复|回|联系|报价|安排|处理|改|做|写|准备|带|拿|"
    r"对接|跟进|催|订|买|寄)"
)


def assignee(text, mentions=(), speaker="", bot_name="", bot_wxid=""):
    """返回 (责任人, 依据)。责任人为空表示无法判断。

    mentions 是这条消息里被 @ 的显示名列表（按出现顺序），由调用方从事件里取；
    没有的话会退化成从正文里解析 @。
    """
    body = str(text or "").strip()
    if not body:
        return "", ""
    names = [str(name).strip() for name in (mentions or []) if str(name).strip()]
    if not names:
        names = [name.strip() for name in AT.findall(body)]
    # 排除 bot 自己：@ 机器人是在让它回答，不是给它派活。
    names = [
        name for name in names
        if name and name not in (bot_name, bot_wxid) and not name.startswith("微信")
    ]
    if not names:
        return "", ""
    if not ACTION.search(body):
        return "", ""
    # 「请小王明天发我」：明确点名的优先级最高。
    for match in REQUEST.finditer(body):
        target = match.group(1)
        for name in names:
            if target in name or name in target:
                return name, "明确请求"
    # 句首 @：微信里最常见的形式。
    head = body.lstrip()
    if head.startswith("@"):
        for name in names:
            if head[1:].startswith(name):
                return name, "句首 @"
    # 其他位置 @ 且带动作：仍认，但依据弱一档。
    return names[0], "@ 提及"


def describe(parsed, assignee_name=""):
    """把待办变成一句人话，供提醒时用。"""
    topic = str((parsed or {}).get("topic") or "")
    return f"{assignee_name}：{topic}" if assignee_name else topic
