"""纠错即自进化（Self-Healing Correction Learner）。

当用户指出 bot 刚认错了表情包（例如「这是笔不是烟，这只猫在画画」「不是烟，是画笔」
「你认错了，这是皮卡丘」），或主动纠正个人事实时（「我搬到深圳了，不住上海了」
「其实我不吃辣」），本模块负责：

  1. 精准识别自然中文纠错句式，过滤日常闲聊反问（「这不是很好吗」「不是吧」）；
  2. 追踪各会话最近 180 秒内出现过的表情包，把纠错直接落盘为 verified=True 权威描述；
  3. 识别显式个人事实更新/纠正，复用 botlib.facts.extract 提取结构化更新。

全部逻辑在本地完成，零网络请求、零额外模型调用。
"""

from __future__ import annotations

import re
import threading
import time

from . import facts as facts_mod

DEFAULT_STICKER_TTL = 180.0
_MAX_CORRECTION_LEN = 200
_MAX_TRACKER_KEYS = 512

_AT_PREFIX = re.compile(r"^(?:@\S+\s+)+")
_TRAILING_QUESTION = re.compile(r"[？?]$|(?:吗|嘛)[！!。]?$")
_RHETORICAL_NOT = re.compile(
    r"^(?:(?:这|那)?不是\s*(?:很|挺|蛮|太|特别|非常|真|超|刚好|正好|一样|差不多|废话|明显|正常|应该)|"
    r"难道不是|岂不是|是不是)"
)
_CASUAL_NOT_ONLY = re.compile(r"^不是(?:吧|啊|呀|哦|嘛|呢|哈|噢|喂)[！!。~～\s]*$")

# 显式纠错开头：你认错了 / 你看错了 / 错了 / 不对 / 不是的 / 纠正一下
_MISTAKE_PREFIX = re.compile(
    r"^(?:(?:你|它|bot|机器人)?(?:认错|看错|猜错|搞错|弄错|说错|理解错|判断错|识别错|记错|答错|写错|错)了?|"
    r"不对|不太对|不对吧|不是的|不是那样|纠正一?下|更正一?下)\s*[，,：:！!。\s]*"
)

# 句式 1：「这是笔不是烟」「那是狗不是猫」「人家拿的是画笔，不是烟」
_RIGHT_NOT_WRONG = re.compile(
    r"(?:(?:这|那|它|他|她|人家|图里|图上|上面|手里|手上|嘴里|其实|明明)?(?:个|只|张|把|支|根)?(?:拿的|叼的|画的|做的|发的|写的)?)"
    r"是\s*([^，。！？,!.?；;\s]{1,24}?)\s*[，,、\s]*(?<!是)不是\s*([^，。！？,!.?；;\s]{1,24})"
)

# 句式 2：「不是烟，是画笔」「这不是烟，是笔」「不是猫而是狗」「不是烟是画笔」
_NOT_WRONG_IS_RIGHT = re.compile(
    r"(?<!是)不是\s*([^，。！？,!.?；;\s]{1,24}?)\s*"
    r"(?:[，,；;\s]+(?:而|这|那|它|他|她|人家|其实|明明)?|而)?是\s*"
    r"([^，。！？,!.?；;\s]{1,30})"
)

# 句式 3（仅在存在显式纠错开头时启用）：「你认错了，这是皮卡丘」「错了，是画笔」「看错了，人家在画画」
_PREFIX_RIGHT_IS = re.compile(
    r"^(?:(?:这|那|它|他|她|人家|图里|图上|上面|手里|手上)?(?:个|只|张)?(?:其实|本来|明明|应该|就)?)?"
    r"是\s*([^，。！？,!.?；;]{1,40})"
)
_PREFIX_RIGHT_ACT = re.compile(
    r"^(?:(?:这|那|它|他|她|人家|猫|狗|小猫|小狗)[^\s，。！？,!.?；;]{0,6}?在\s*[^，。！？,!.?；;]{1,30})"
)

_PARTICLE_TAIL = re.compile(r"[啊呀啦哦喔哈呢吧嘛哇哟~～]+$")
_PUNCT_STRIP = " ，。！？,!.?、；;：:\"'“”‘’()（）[]【】"

_TRIVIAL_TOKENS = {
    "", "这", "那", "它", "他", "她", "你", "我",
    "吧", "吗", "呢", "啊", "呀", "的", "了", "啦", "哦",
    "好", "很好", "挺好", "不错", "行", "可以", "对", "不对",
    "真的", "假的", "这样", "那样", "什么", "怎么", "意思",
}

# 个人事实显式纠错/更新信号
_FACT_CUE_PREFIX = re.compile(
    r"^(?:其实|说实话|对了|顺便说一?下|另外|补充一?下|更新一?下|纠正一?下|更正一?下|改一?下|"
    r"(?:你)?(?:记错|搞错|弄错|认错|写错|错)了?|不对|不是的|不是)\s*[，,：:！!。\s]*"
)
_FACT_UPDATE_SIGNAL = re.compile(
    r"(?:其实|纠正|更正|记错|搞错|弄错|不对|搬到|搬去|搬到了|搬家到|换到|跳槽到|"
    r"改行|不住|不在|不做|不吃|不再|现在|目前|已经|刚搬|刚换)"
)
_FACT_OLD_VALUE = re.compile(
    r"(?:不住|不在|不做|不是|离开|搬离)\s*([^\s，。！？,!.?]{1,16}?)(?:了|工作|上班|实习)?(?:$|[，。！？,!.?])"
)


def _clean_term(value: str) -> str:
    term = str(value or "").strip(_PUNCT_STRIP)
    if len(term) > 1:
        term = _PARTICLE_TAIL.sub("", term).strip(_PUNCT_STRIP)
    return term


def _extract_extra_clauses(full: str, *, match_span: tuple[int, int], prefix_end: int) -> str:
    """提取纠错句之后附带的补充描述（如「这是笔不是烟，这只猫在画画」里的「这只猫在画画」）。"""
    tail = full[match_span[1]:].strip(_PUNCT_STRIP)
    if not tail:
        return ""
    clauses = [
        c.strip(_PUNCT_STRIP)
        for c in re.split(r"[，,。！!;；]+", tail)
        if c.strip(_PUNCT_STRIP)
    ]
    kept = []
    for clause in clauses:
        if len(clause) < 2:
            continue
        if _MISTAKE_PREFIX.fullmatch(clause):
            continue
        kept.append(clause)
    return "，".join(kept)[:60]


def parse_correction(text: str) -> dict | None:
    """识别自然中文纠错表达，返回 {"wrong": ..., "right": ..., "full": ...}，否则返回 None。

    覆盖常见纠错句式：
      - 「这是笔不是烟，这只猫在画画」
      - 「不是烟，是画笔」
      - 「你认错了，这是皮卡丘」
      - 「你看错了，那是狗不是猫」
      - 「错了，是画笔」
    同时避免把日常反问/感叹（「这不是很好吗」「不是吧」「是不是猫」）误判为纠错。
    """
    raw = str(text or "").strip()
    if not raw or len(raw) > _MAX_CORRECTION_LEN:
        return None
    body = _AT_PREFIX.sub("", raw).strip()
    if not body:
        return None

    # 过滤问句、反问与口头禅
    if _TRAILING_QUESTION.search(body):
        return None
    if _CASUAL_NOT_ONLY.match(body):
        return None
    if _RHETORICAL_NOT.search(body):
        return None

    prefix_match = _MISTAKE_PREFIX.match(body)
    has_prefix = bool(prefix_match)
    prefix_end = prefix_match.end() if prefix_match else 0
    rest = body[prefix_end:].strip()

    wrong = ""
    right = ""
    match_span = (0, 0)

    # 1) 优先匹配「这是 X 不是 Y」（例如「这是笔不是烟，这只猫在画画」「你看错了，那是狗不是猫」）
    search_target = rest if has_prefix and rest else body
    base_offset = prefix_end if (has_prefix and rest) else 0

    m = _RIGHT_NOT_WRONG.search(search_target)
    if m:
        right = _clean_term(m.group(1))
        wrong = _clean_term(m.group(2))
        match_span = (base_offset + m.start(), base_offset + m.end())
    else:
        # 2) 匹配「不是 X，[而/这/那]是 Y」（例如「不是烟，是画笔」「这不是猫，是狗」）
        m = _NOT_WRONG_IS_RIGHT.search(search_target)
        if m:
            wrong = _clean_term(m.group(1))
            right = _clean_term(m.group(2))
            match_span = (base_offset + m.start(), base_offset + m.end())
        elif has_prefix and rest:
            # 3) 有明确纠错引导词（「你认错了，这是皮卡丘」「错了，是画笔」「看错了，猫在画画」）
            m = _PREFIX_RIGHT_IS.search(rest)
            if m:
                right = _clean_term(m.group(1))
                match_span = (prefix_end + m.start(), prefix_end + m.end())
            else:
                m_act = _PREFIX_RIGHT_ACT.search(rest)
                if m_act:
                    right = _clean_term(m_act.group(0))
                    match_span = (prefix_end + m_act.start(), prefix_end + m_act.end())

    if not right or right in _TRIVIAL_TOKENS:
        return None
    if wrong and wrong in _TRIVIAL_TOKENS:
        wrong = ""
    if wrong and wrong == right:
        return None

    extra = _extract_extra_clauses(body, match_span=match_span, prefix_end=prefix_end)
    result = {
        "wrong": wrong,
        "right": right,
        "full": body,
    }
    if extra:
        result["extra"] = extra
    return result


class RecentStickerTracker:
    """线程安全的内存表情包追踪器：按 window_key 记录最近见过的表情包（默认 TTL 180s）。"""

    def __init__(self, ttl_seconds: float = DEFAULT_STICKER_TTL, clock=None):
        self.ttl_seconds = max(1.0, float(ttl_seconds or DEFAULT_STICKER_TTL))
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._recent: dict[str, dict] = {}

    def record(
        self,
        window_key: str,
        key: str,
        description: str = "",
        path: str = "",
        ts: float | None = None,
    ) -> dict | None:
        wkey = str(window_key or "").strip()
        skey = str(key or "").strip()
        if not wkey or not skey:
            return None
        now = float(self._clock() if ts is None else ts)
        entry = {
            "key": skey,
            "description": str(description or "").strip()[:120],
            "path": str(path or ""),
            "ts": now,
        }
        with self._lock:
            self._recent[wkey] = entry
            if len(self._recent) > _MAX_TRACKER_KEYS:
                self._prune_locked(now)
            return dict(entry)

    def get(self, window_key: str, now: float | None = None) -> dict | None:
        wkey = str(window_key or "").strip()
        if not wkey:
            return None
        current = float(self._clock() if now is None else now)
        with self._lock:
            entry = self._recent.get(wkey)
            if not entry:
                return None
            if current - float(entry.get("ts") or 0) > self.ttl_seconds:
                self._recent.pop(wkey, None)
                return None
            return dict(entry)

    def clear(self, window_key: str = "") -> None:
        with self._lock:
            if window_key:
                self._recent.pop(str(window_key).strip(), None)
            else:
                self._recent.clear()

    def _prune_locked(self, now: float) -> None:
        stale = [
            k for k, v in self._recent.items()
            if now - float(v.get("ts") or 0) > self.ttl_seconds
        ]
        for k in stale:
            self._recent.pop(k, None)
        if len(self._recent) > _MAX_TRACKER_KEYS:
            ordered = sorted(self._recent.items(), key=lambda kv: kv[1].get("ts") or 0)
            for k, _ in ordered[: len(self._recent) - _MAX_TRACKER_KEYS]:
                self._recent.pop(k, None)


def _build_corrected_description(old_desc: str, parsed: dict) -> str:
    """结合旧描述与纠错内容生成简洁、准确的权威表情描述。"""
    old = str(old_desc or "").strip()
    wrong = str(parsed.get("wrong") or "").strip()
    right = str(parsed.get("right") or "").strip()
    extra = str(parsed.get("extra") or "").strip()

    if extra:
        if wrong:
            desc = f"{extra}（是{right}，非{wrong}）"
        elif right in extra:
            desc = extra
        else:
            desc = f"{right}，{extra}"
    elif old and wrong and wrong in old:
        desc = old.replace(wrong, right)
    elif wrong:
        desc = f"{right}（非{wrong}）"
    else:
        desc = right
    return desc.strip()[:120]


def apply_sticker_correction(
    tracker: RecentStickerTracker | None,
    stickers_book,
    window_key: str,
    text: str,
    now: float | None = None,
) -> dict | None:
    """若该会话 180s 内出现过表情包且本条消息命中纠错，则写回 StickerBook (verified=True)。"""
    if tracker is None or stickers_book is None or not window_key:
        return None
    recent = tracker.get(window_key, now=now)
    if not recent:
        return None
    parsed = parse_correction(text)
    if not parsed:
        return None

    key = str(recent.get("key") or "").strip()
    if not key:
        return None

    existing = stickers_book.get(key) if hasattr(stickers_book, "get") else None
    old_desc = str(
        (existing.get("description") if isinstance(existing, dict) else "")
        or recent.get("description")
        or ""
    ).strip()
    corrected_desc = _build_corrected_description(old_desc, parsed)
    if not corrected_desc:
        return None

    if existing is None and recent.get("path") and hasattr(stickers_book, "put"):
        stickers_book.put(
            key,
            description=corrected_desc,
            path=str(recent.get("path") or ""),
            verified=True,
        )
    else:
        stickers_book.correct(key, corrected_desc)

    tracker.record(
        window_key,
        key=key,
        description=corrected_desc,
        path=str(recent.get("path") or ""),
        ts=recent.get("ts") if now is None else now,
    )
    return {
        "ok": True,
        "key": key,
        "old": old_desc,
        "new": corrected_desc,
    }


def extract_fact_correction(text: str) -> dict | None:
    """识别显式个人事实更新/纠错（如「我搬到深圳了，不住上海了」「其实我不吃辣」）。

    复用 botlib.facts.extract 完成第一人称主谓宾抽取，并返回可直接传给 FactBook.learn 的字典。
    """
    raw = str(text or "").strip()
    if not raw or len(raw) > 240:
        return None
    body = _AT_PREFIX.sub("", raw).strip()
    if not body or _TRAILING_QUESTION.search(body):
        return None

    has_prefix = bool(_FACT_CUE_PREFIX.match(body))
    has_signal = has_prefix or bool(_FACT_UPDATE_SIGNAL.search(body))
    if not has_signal:
        return None

    # 构造送给 facts.extract 的候选句：去掉「其实/不对/你记错了」等引导词
    candidates = []
    stripped = body
    for _ in range(2):
        nxt = _FACT_CUE_PREFIX.sub("", stripped).strip()
        if nxt == stripped:
            break
        stripped = nxt
    if stripped:
        candidates.append(stripped)
    if body not in candidates:
        candidates.append(body)
    for clause in re.split(r"[，,。！!;；]+", body):
        c = _FACT_CUE_PREFIX.sub("", clause.strip()).strip()
        if c and c not in candidates:
            candidates.append(c)

    extracted = None
    for cand in candidates:
        hit = facts_mod.extract(cand)
        if hit:
            extracted = hit
            break
    if not extracted:
        return None

    obj = str(extracted.get("object") or "").strip(_PUNCT_STRIP)
    if len(obj) > 1 and obj.endswith(("了", "啦", "哦", "呀", "啊")):
        obj = obj[:-1].strip(_PUNCT_STRIP)
    if not obj:
        return None

    previous = ""
    old_match = _FACT_OLD_VALUE.search(body)
    if old_match:
        prev_val = old_match.group(1).strip(_PUNCT_STRIP)
        if prev_val and prev_val != obj:
            previous = prev_val

    confidence = max(float(extracted.get("confidence") or 0.6), 0.85)
    return {
        "predicate": extracted["predicate"],
        "object": obj,
        "confidence": confidence,
        "is_correction": True,
        "previous": previous,
        "source": body,
    }
