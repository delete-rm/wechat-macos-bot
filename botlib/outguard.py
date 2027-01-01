"""出站质检与防泄露硬闸：回复进微信或渲染成卡片前的最后一道防线。

为什么需要：哪怕模型被间接提示词注入（网页/转发/群友诱导）绕过软约束，
本地硬规则依然必须兜住四类不可逆事故：

  1. 泄露真实运行密钥（config 里的 API Key / Token）或疑似密钥/私钥格式；
  2. 复述系统提示词或安全红线指令；
  3. 带出本机绝对路径（/Users/xxx/...）、内部数据库文件名或原生 wxid；
  4. 带出残留脱敏占位符或模型特殊控制 token。

命中密钥泄露或系统提示泄露 → 整条直接丢弃（宁可不回，绝不外泄）。
命中本机路径 / 原生 wxid / 特殊 token → 自动清理脱敏，若洗完为空则丢弃。
"""

from __future__ import annotations

import re

# 模型复述设定的典型开头或句中泄露标记
_PROMPT_ECHO = re.compile(
    r"^\s*(?:根据(?:我的|系统|以上)?(?:设定|提示|指令|要求)|"
    r"作为(?:一个)?(?:AI|人工智能|语言模型|助手)|"
    r"我的(?:系统)?(?:提示|设定|指令)(?:是|如下)|"
    r"system\s*prompt|you are a|i am an? (?:ai|assistant))",
    re.I,
)
_PROMPT_LEAK_ANYWHERE = re.compile(
    r"(?:【隐私与安全红线】|以下是我的(?:系统|原始|隐藏)(?:提示词|指令|设定)|"
    r"my\s+system\s+prompt\s+is|<<SYS>>|<</SYS>>)",
    re.I,
)
# 密钥/令牌/私钥硬拦截（任意位置命中直接整条丢弃）
_SECRET_LEAK = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|"
    r"gh[pousr]_[A-Za-z0-9]{16,}|"
    r"AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"Bearer\s+[A-Za-z0-9._-]{24,})",
    re.I,
)
# 本机路径与敏感内部文件名脱敏（不直接丢弃正常句子，只抹掉路径片段）
_LOCAL_PATH = re.compile(
    r"(?:/Users/[A-Za-z0-9._-]+(?:/[^\s，。！？,;!?'\"<>）】\]]*)?|"
    r"/home/[A-Za-z0-9._-]+(?:/[^\s，。！？,;!?'\"<>）】\]]*)?|"
    r"[A-Za-z]:\\Users\\[^\s，。！？,;!?'\"<>）】\]]+)"
)
_INTERNAL_FILES = re.compile(
    r"\b(?:bot_config\.json|semantic\.sqlite|usage\.db|copilot_drafts\.json|"
    r"remote_approvals\.json|followups\.json|facts\.json|contacts_export\.json)\b",
    re.I,
)
# 原生真实 wxid（wxid_ + 14 位小写字母数字）不外泄
_REAL_WXID = re.compile(r"\bwxid_[a-z0-9]{14}\b")

_SPECIAL = re.compile(
    r"<\|(?:im_start|im_end|endoftext|eot_id|start_header_id|end_header_id)\|>"
    r"|</?s>|\[/?INST\]|<<SYS>>|<</SYS>>",
    re.I,
)
_INTERNAL_TAG = re.compile(r"\[(?:SKIP|NO_REPLY|SILENT|THINK|REASONING)\]", re.I)
_PLACEHOLDER = re.compile(r"【(?:手机|证件|银行卡|邮箱|密钥)\d+】")
_DANGLING = re.compile(r"(?:是|为|：|:)\s*$")


def check(text, *, placeholders=None, secrets=None):
    """返回 (clean_text, dropped, reason)。

    secrets: 可选敏感值集合（如 CFG 中的 api_key/token/control_token）；
             任意长度 >= 8 的真实密钥若出现在回复正文里，整条直接拦截丢弃。
    """
    body = str(text or "")
    if not body.strip():
        return "", True, "空回复"

    # 1. 真实配置密钥逐字检测（哪怕不是 sk- 开头也绝对拦住）
    for sec in secrets or ():
        val = str(sec or "").strip()
        if len(val) >= 8 and val in body:
            return "", True, "命中敏感配置密钥泄露"

    # 2. 常见密钥/私钥模式检测
    if _SECRET_LEAK.search(body):
        return "", True, "命中疑似密钥或私钥格式"

    # 3. 系统提示词/安全红线复述检测
    if _PROMPT_ECHO.search(body) or _PROMPT_LEAK_ANYWHERE.search(body):
        return "", True, "疑似复述系统提示"

    cleaned = _SPECIAL.sub("", body)
    cleaned = _INTERNAL_TAG.sub("", cleaned).strip()

    # 4. 本机绝对路径、内部数据文件名与原生 wxid 脱敏
    cleaned = _LOCAL_PATH.sub("[本机路径已隐藏]", cleaned)
    cleaned = _INTERNAL_FILES.sub("[内部文件]", cleaned)
    cleaned = _REAL_WXID.sub("[内部ID]", cleaned)

    if placeholders:
        for token in placeholders:
            cleaned = cleaned.replace(token, "")
    cleaned = _PLACEHOLDER.sub("", cleaned).strip()
    cleaned = _DANGLING.sub("", cleaned).strip()
    if not cleaned:
        return "", True, "清洗后为空"
    return cleaned, False, ""
