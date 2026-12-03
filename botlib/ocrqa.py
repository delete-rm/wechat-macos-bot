"""图片内容问答：图里的金额、单号、地址、报错，直接按 OCR 回答。

群里最常见的图片问题不是「这是什么」，而是：

  「这张截图里金额多少」
  「单号发我一下」
  「报错写的什么」

模型看图能答，但每次传图都贵、而且小字容易看错。这里先跑本地 OCR，
把命中的那几行原样带出来；只有 OCR 完全没有可用文字时，才交给模型看图。

设计原则：

  - 只回答图里**真的出现**的内容，找不到就说没看到，不猜；
  - 带出原文行，方便对方核对，也避免 OCR 错字被当成事实；
  - 全程本机，不上传图片。
"""

from __future__ import annotations

import os
import re

_ASK = re.compile(
    r"(?:图|截图|照片|图片|这张|刚才那张).{0,10}"
    r"(?:写|说|显示|多少|什么|几|单号|金额|价格|地址|电话|名字|时间|日期|报错|内容)|"
    r"(?:金额|价格|单号|订单号|快递|地址|电话|报错|验证码|卡号).{0,6}"
    r"(?:多少|是什么|是啥|写|显示|发我|看一下|念一下)"
)

# 不同问法关注不同字段；命中后优先返回包含这些词的行。
FIELDS = {
    "money": re.compile(r"金额|价格|多少钱|总价|合计|应付|实付|¥|￥|元"),
    "order": re.compile(r"单号|订单|快递|运单|编号|流水号"),
    "address": re.compile(r"地址|收货|寄到|发到"),
    "phone": re.compile(r"电话|手机|联系方式"),
    "error": re.compile(r"报错|错误|异常|失败|error|failed", re.I),
    "date": re.compile(r"时间|日期|几点|哪天"),
}
_NUM = re.compile(r"\d[\d,.\-/：:]*\d|\d")


def wants_ocr(text):
    body = str(text or "").strip()
    return bool(body) and len(body) <= 60 and bool(_ASK.search(body))


def field_of(text):
    body = str(text or "")
    for name, pattern in FIELDS.items():
        if pattern.search(body):
            return name
    return ""


def best_lines(ocr_text, question="", limit=6):
    """从 OCR 结果里挑最相关的行。

    先按问句里的字段挑，再按是否有数字/关键词排序；始终保留原始顺序，
    这样「金额在第二行、单号在第四行」读起来不会乱。
    """
    rows = [
        line.strip() for line in str(ocr_text or "").splitlines()
        if line.strip()
    ]
    if not rows:
        return []
    field = field_of(question)
    if field:
        pattern = FIELDS[field]
        hit = [line for line in rows if pattern.search(line)]
        if hit:
            return hit[:limit]
    # 问句里带了具体词（「张三的电话」）时，按词重叠挑。
    terms = [
        token for token in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9]{3,}", question)
        if token not in ("截图", "图片", "照片", "刚才", "这张", "里面", "什么", "多少")
    ]
    if terms:
        hit = [
            line for line in rows
            if any(term in line for term in terms)
        ]
        if hit:
            return hit[:limit]
    with_number = [line for line in rows if _NUM.search(line)]
    return (with_number or rows)[:limit]


def render(lines, question="", source=""):
    if not lines:
        return ""
    head = "图里能看到："
    if source:
        head = f"{source}里能看到："
    body = "\n".join(f"- {line}" for line in lines)
    return f"{head}\n{body}\n（按图片文字识别，数字和编号建议再核对一遍。）"


def ocr_latest_image(brain, vision, chat_key, question="", limit=6):
    """取本会话最近一张图，OCR 后挑相关行。返回 (text, error)。"""
    item = brain.find_image(chat_key, "")
    if not item:
        return "", "这个会话里还没有存过图片"
    path = item.get("path") or ""
    if not path or not os.path.isfile(path):
        return "", "图片文件已被清理"
    text, error = vision.ocr_text(path)
    if error:
        return "", error
    lines = best_lines(text, question, limit)
    if not lines:
        return "", "图里没识别出文字"
    return render(lines, question), ""
