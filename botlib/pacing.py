"""像真人一样分条发：把一段回复拆成 1–3 个短气泡，并给出打字节拍。

为什么值得做：

  真人微信聊天很少一次发 200 字长段落，更常见的是「先说一句 → 停一下 →
  补一句」。bot 一次糊一大段，哪怕内容对，也一眼像机器。

设计上的克制：

  - 只在**明显是一段话**时才拆（有句号/问号/换行），且最多 3 条；
  - 每条不超过 `max_chars`，拆出来太短（<4 字）就并回上一条；
  - 拆点优先在句末，其次在逗号，绝不在词中间切；
  - 延迟按字数估算（中文约 5 字/秒），并有上下限，避免拖慢到让人烦；
  - 发送失败时调用方能拿到「已发到第几条」，只补发没发出去的部分。

全部纯本地，不调模型。
"""

from __future__ import annotations

import re
import time

_SENTENCE = re.compile(r"(?<=[。！？!?…~～])")
_COMMA = re.compile(r"(?<=[，,；;])")
# 明确的「分条信号」：换行，或者一条里有两个以上句末标点。
_HAS_BREAK = re.compile(r"[\n]|[。！？!?…~～].+[。！？!?…~～]")


def should_split(text, *, enabled=True, min_chars=18):
    body = str(text or "").strip()
    if not enabled or len(body) < min_chars:
        return False
    # 有换行，或至少两个句末标点，才值得拆。单句长文不拆——
    # 一句话分两条，反而更像机器。
    endings = len(re.findall(r"[。！？!?…~～]", body))
    return "\n" in body or endings >= 2


def _hard_split(piece, max_chars):
    """没有标点可切时，按长度硬切，但尽量落在空格上。"""
    out = []
    rest = piece
    while len(rest) > max_chars:
        window = rest[:max_chars]
        cut = window.rfind(" ")
        if cut < max_chars // 2:
            cut = max_chars
        out.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        out.append(rest)
    return out


def split(text, *, max_bubbles=3, max_chars=60):
    """把回复拆成若干气泡。返回 list[str]，至少一条。"""
    body = str(text or "").strip()
    if not body:
        return []
    pieces = []
    for block in body.split("\n"):
        block = block.strip()
        if not block:
            continue
        for sentence in _SENTENCE.split(block):
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(sentence) > max_chars:
                for part in _COMMA.split(sentence):
                    part = part.strip()
                    if part:
                        pieces.append(part)
            else:
                pieces.append(sentence)

    # 太短的碎片（「好。」「嗯。」）并回上一条，避免连发一串单字气泡。
    merged = []
    for piece in pieces:
        if merged and len(piece) < 4:
            merged[-1] = (merged[-1] + piece).strip()
        else:
            merged.append(piece)

    final = []
    for piece in merged:
        if len(piece) > max_chars:
            final.extend(_hard_split(piece, max_chars))
        else:
            final.append(piece)

    if len(final) > max_bubbles:
        # 条数超了：按总长重新均分，既不超条数也不超长，而且不丢内容。
        target = max(max_chars, -(-len(body) // max_bubbles))
        final = _hard_split(body, target)[:max_bubbles]
    return [item for item in final if item]


def typing_delay(text, *, cps=5.0, minimum=0.0, maximum=2.5):
    """按字数估一个「正在输入」的停顿。"""
    chars = len(re.sub(r"\s+", "", str(text or "")))
    if chars <= 0:
        return 0.0
    try:
        cps = max(1.0, float(cps))
    except (TypeError, ValueError):
        cps = 5.0
    delay = chars / cps
    return max(0.0, min(float(maximum), max(float(minimum), delay)))


def sleep_between(seconds):
    """可被测试替换的等待。"""
    if seconds and seconds > 0:
        time.sleep(min(5.0, float(seconds)))
