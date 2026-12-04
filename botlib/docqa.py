"""文档内容的本地问答：不调模型，直接从刚发的那份文件里挑行回答。

为什么单独做一层：

  群里最高频的文件问题不是「帮我总结这份 80 页的标书」，而是
  「合同金额多少」「这个表里 A-100 单价几块」「单号发我」。
  这类问题答案就在正文里，让模型答要多花一次调用，还可能把 12800
  看成 1280。本地挑行既省钱又能把原文摊出来让人核对。

边界：

  - 只处理这一轮或最近一条文档，不去翻几个月前的文件；
  - 只回答「正文里真的出现」的行，找不到就说没看到，绝不推算；
  - 「总结/提炼/写个摘要」这类需要理解的问题一律放过，交给模型。
"""

from __future__ import annotations

import re

_ASK = re.compile(
    r"(?:文件|文档|表格|表里|合同|报价|清单|PDF|pdf|Excel|excel|Word|word|PPT|ppt)"
    r".{0,12}(?:多少|几|什么|写|显示|是啥|是谁|哪天|什么时候|单号|金额|总价|单价|数量|"
    r"电话|地址|负责人|日期)|"
    r"(?:金额|总价|单价|数量|单号|订单号|负责人|电话|地址|日期|截止)"
    r".{0,8}(?:多少|几|是什么|是啥|写|显示|发我|念一下|看一下)"
)

_NEEDS_MODEL = re.compile(
    r"总结|概述|提炼|摘要|润色|翻译|写一份|起草|改写|评价|分析一下|有什么问题|建议"
)

FIELDS = {
    "money": re.compile(r"金额|总价|合计|应付|实付|单价|价格|报价|¥|￥|元"),
    "count": re.compile(r"数量|件数|个数|库存"),
    "order": re.compile(r"单号|订单|合同号|编号|流水号|运单"),
    "owner": re.compile(r"负责人|联系人|经办|甲方|乙方|签署"),
    "phone": re.compile(r"电话|手机|联系方式"),
    "address": re.compile(r"地址|收货|寄到|发到"),
    "date": re.compile(r"日期|时间|截止|哪天|什么时候|工期"),
}

_FIELD_WORDS = {
    "money": "金额", "count": "数量", "order": "单号", "owner": "负责人",
    "phone": "电话", "address": "地址", "date": "日期",
}
_NUM = re.compile(r"\d[\d,.\-/：:]*\d|\d")


def wants_doc_answer(text):
    body = str(text or "").strip()
    if not body or len(body) > 60:
        return False
    if _NEEDS_MODEL.search(body):
        return False
    return bool(_ASK.search(body))


def field_of(text):
    body = str(text or "")
    for key, pattern in FIELDS.items():
        if pattern.search(body):
            return key
    return ""


def _terms(question):
    stop = {
        "文件", "文档", "表格", "表里", "刚才", "这个", "那个", "里面", "什么",
        "多少", "一下", "发我", "看看", "显示", "写的", "是多少",
    }
    found = re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9][A-Za-z0-9_-]{2,}", str(question or ""))
    out = []
    for token in found:
        # 中文问句常常没有空格，「单价多少」得再切成二元词，否则整串永远匹配不上。
        pieces = [token] if not re.search(r"[\u4e00-\u9fff]", token) else [
            token[index:index + 2] for index in range(max(1, len(token) - 1))
        ]
        for piece in pieces:
            if piece in stop or piece in out:
                continue
            out.append(piece)
    return out


def best_lines(text, question="", limit=6):
    """从文档正文里挑和问题最相关的几行，保留原文。"""
    rows = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if not rows:
        return []
    field = field_of(question)
    terms = _terms(question)
    pattern = FIELDS.get(field) if field else None

    def score(line):
        value = 0
        if terms and any(term in line for term in terms):
            value += 3
        if pattern is not None and pattern.search(line):
            value += 2
        if _NUM.search(line):
            value += 1
        return value

    ranked = [(score(line), index, line) for index, line in enumerate(rows)]
    # 问的是某个字段时，只在这个字段命中的行里挑，避免把标题行带出来；
    # 纯表头（型号 | 单价 | 数量）没有数字，单独排除。
    if pattern is not None:
        pool = [
            item for item in ranked
            if pattern.search(item[2])
            and not _HEADER_ONLY(line=item[2])
            # 标题里也可能有「报价」两个字。要求它同时带查询词或数字，
            # 否则「[工作表 报价]」会被当成金额答案。
            and (item[0] >= 4 or (terms and any(term in item[2] for term in terms)))
        ]
        if pool:
            pool.sort(key=lambda item: (-item[0], item[1]))
            return [item[2] for item in pool[:limit]]
    good = [
        item for item in ranked
        if item[0] >= 3 and not _HEADER_ONLY(line=item[2])
    ]
    good.sort(key=lambda item: (-item[0], item[1]))
    if good:
        return [item[2] for item in good[:limit]]
    with_number = [line for line in rows if _NUM.search(line) and len(line) < 200]
    return (with_number or rows)[:limit]


def _HEADER_ONLY(line=""):
    """表头行：只有字段名、没有值。用竖线或制表符分隔且每格都是短词。"""
    body = str(line or "").strip()
    if not body or _NUM.search(body):
        return False
    cells = [cell.strip() for cell in re.split(r"[|\t,，]", body) if cell.strip()]
    return len(cells) >= 2 and all(len(cell) <= 8 for cell in cells)


def render(lines, name="", question="", elapsed_note=""):
    if not lines:
        return ""
    field = field_of(question)
    label = _FIELD_WORDS.get(field, "相关内容")
    source = name or "文件"
    body = "\n".join(f"- {line}" for line in lines)
    note = "（以下是从文件正文里原样挑出的行，建议再核对一遍。）"
    if elapsed_note:
        note = f"（{elapsed_note}）"
    return f"从「{source}」里找到的{label}：\n{body}\n{note}"


def latest_doc(messages):
    """这一轮消息里最后一份带正文的文档。返回 (name, text) 或 None。"""
    found = None
    for msg in messages or []:
        for entry in msg.get("media") or []:
            if str(entry.get("kind") or "") != "file":
                continue
            text = str(entry.get("doc_text") or "").strip()
            if text:
                found = (str(entry.get("name") or "文件"), text)
    return found
