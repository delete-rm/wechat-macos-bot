"""发往第三方模型前的本地脱敏。

为什么产品级 bot 需要它：

  聊天里最常见的敏感信息不是密码，而是手机号、身份证、银行卡、邮箱、
  快递单号。用户随口一句「我手机 138xxxx 你记一下」就会原样进入第三方
  网关，日志、上游缓存里都留一份。

做法刻意保持简单、可预测：

  1. 用固定格式的占位符替换敏感串：`【手机1】`、`【证件1】`……
  2. 模型回复里如果原样带回占位符，再换回真实值；没带回就不管。
  3. 只处理**明确符合格式**的串，宁漏勿误。昵称、普通数字、日期不动。
  4. 号码本身不进日志；占位符映射只存在于这一次调用的内存里。

局限要写清楚：这是降低暴露面，不是加密。模型如果主动转述号码语义
（「尾号 3721」），本地无法还原，也没必要拦。
"""

from __future__ import annotations

import re
import threading

_LOCK = threading.RLock()

# 身份证：18 位，末位可能是 X。必须带出生年份 19/20 开头，避免订单号误伤。
_ID_CARD = re.compile(r"(?<![0-9A-Za-z])([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])"
                      r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?![0-9A-Za-z])")
# 银行卡：16–19 位连续数字，且不以 0 开头。用 Luhn 再确认一次，误伤大幅下降。
_BANK = re.compile(r"(?<!\d)(\d{16,19})(?!\d)")
# 手机号：中国大陆 1[3-9] 开头 11 位；允许中间有空格或短横线。
_PHONE = re.compile(r"(?<!\d)(1[3-9]\d)[\s-]?(\d{4})[\s-]?(\d{4})(?!\d)")
_EMAIL = re.compile(r"(?<![\w.+-])([\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{2,24}){1,3})(?![\w.-])")
_SECRET = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]{0,4000}?-----END [A-Z ]*PRIVATE KEY-----)"
)

_BANK_HINT = re.compile(r"(银行卡|卡号|账号|储蓄卡|信用卡|收款|打款|转账)")


def _luhn(number):
    total = 0
    for index, char in enumerate(reversed(number)):
        digit = ord(char) - 48
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def mask(text, *, chat_key=""):
    """返回 (脱敏文本, mapping)。mapping 形如 {"【手机1】": "13812345678"}。

    chat_key 只用于避免同一会话里不同轮次复用同一个编号造成歧义；
    实际映射每次调用独立，不落盘。
    """
    body = str(text or "")
    if not body:
        return "", {}
    mapping = {}
    counters = {"phone": 0, "id": 0, "bank": 0, "email": 0, "secret": 0}

    def token(kind, label):
        counters[kind] += 1
        return f"【{label}{counters[kind]}】"

    def replace(match, kind, label, normalizer=None):
        raw = match.group(0)
        value = normalizer(raw) if normalizer else raw
        for placeholder, saved in mapping.items():
            if saved == value:
                return placeholder
        placeholder = token(kind, label)
        mapping[placeholder] = value
        return placeholder

    # 顺序很重要：先在原文上找出证件，换成占位符；否则身份证的 18 位会被
    # 银行卡规则当成 16–19 位数字先吞掉，导致剩下的两位留在正文里。
    body = _SECRET.sub(lambda m: replace(m, "secret", "密钥"), body)
    body = _ID_CARD.sub(lambda m: replace(m, "id", "证件"), body)

    def bank_repl(match):
        number = match.group(1)
        if not _luhn(number):
            return match.group(0)
        # 没有银行卡语境时，Luhn 也会命中少量订单号；要求附近有提示词，
        # 或者长度正好是 19（银行卡常见），才替换。
        start, end = match.span()
        around = body[max(0, start - 12): min(len(body), end + 12)]
        if len(number) >= 19 or _BANK_HINT.search(around):
            return replace(match, "bank", "银行卡")
        return match.group(0)

    body = _BANK.sub(bank_repl, body)
    body = _PHONE.sub(
        lambda m: replace(m, "phone", "手机",
                          lambda raw: re.sub(r"[\s-]", "", raw)),
        body,
    )
    body = _EMAIL.sub(lambda m: replace(m, "email", "邮箱"), body)
    return body, mapping


def restore(text, mapping):
    """把模型回复里的占位符换回真实值。密钥占位符永不还原，防止外泄。"""
    if not text or not mapping:
        return text
    out = str(text)
    # 长的先替换，避免「【手机1】」被「【手机10】」的前缀误伤。
    for placeholder in sorted(mapping, key=len, reverse=True):
        if placeholder.startswith("【密钥"):
            continue
        out = out.replace(placeholder, mapping[placeholder])
    return out


def masked_count(mapping):
    return len(mapping or {})
