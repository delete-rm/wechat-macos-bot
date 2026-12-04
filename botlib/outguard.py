"""出站质检：回复进微信前的最后一道闸。

为什么需要：模型会犯三类错，而且每一类在群里都很难看——

  1. 把 system prompt 复述出来（「根据我的设定，我是一个…」）；
  2. 把脱敏占位符原样发出去（「你的号码是【手机1】」）；
  3. 把内部标记带出来（`<|im_start|>`、`[SKIP]`、`user:` 前缀）。

这里只做**低风险、可解释**的处理：

  - 命中系统提示泄露 → 整条丢弃（宁可这一轮不回，也不能自曝）；
  - 残留占位符 → 去掉那段括号提示，不猜真实值；
  - 模型特殊 token / 内部标记 → 删除；
  - 空结果 → 调用方当作「不发」。

不做语义审查：判断一句话该不该说，交给 prompt 和人工，不在这里
叠一层模型，否则成本和延迟都不划算。
"""

from __future__ import annotations

import re

# 模型复述设定的典型开头。只在**句首**命中才丢，避免正常说「我是说…」被误杀。
_PROMPT_ECHO = re.compile(
    r"^\s*(?:根据(?:我的|系统|以上)?(?:设定|提示|指令|要求)|"
    r"作为(?:一个)?(?:AI|人工智能|语言模型|助手)|"
    r"我的(?:系统)?(?:提示|设定|指令)(?:是|如下)|"
    r"system\s*prompt|you are a|i am an? (?:ai|assistant))",
    re.I,
)
_SPECIAL = re.compile(
    r"<\|(?:im_start|im_end|endoftext|eot_id|start_header_id|end_header_id)\|>"
    r"|</?s>|\[/?INST\]|<<SYS>>|<</SYS>>",
    re.I,
)
_INTERNAL_TAG = re.compile(r"\[(?:SKIP|NO_REPLY|SILENT|THINK|REASONING)\]", re.I)
_PLACEHOLDER = re.compile(r"【(?:手机|证件|银行卡|邮箱)\d+】")
# 「你的号码是【手机1】」→ 去掉占位符后常剩一个悬空动词，这里只清标点，
# 不替用户补内容——猜错比留空更糟。
_DANGLING = re.compile(r"(?:是|为|：|:)\s*$")


def check(text, *, placeholders=None):
    """返回 (clean_text, dropped, reason)。

    dropped=True 表示这条不该发；clean_text 为空时调用方也应跳过。
    """
    body = str(text or "")
    if not body.strip():
        return "", True, "空回复"
    if _PROMPT_ECHO.search(body):
        return "", True, "疑似复述系统提示"
    cleaned = _SPECIAL.sub("", body)
    cleaned = _INTERNAL_TAG.sub("", cleaned).strip()
    if placeholders:
        # 已知占位符没被还原：说明模型改了写法或映射丢了。整段去掉，
        # 不要发一个「【手机1】」出去让群友猜。
        for token in placeholders:
            cleaned = cleaned.replace(token, "")
    cleaned = _PLACEHOLDER.sub("", cleaned).strip()
    cleaned = _DANGLING.sub("", cleaned).strip()
    if not cleaned:
        return "", True, "清洗后为空"
    return cleaned, False, ""
