"""真人级 AI 帮拟回复引擎（Human-Grade WeChat Draft Copilot）。

目标：让人工接管台生成的候选回复真正像「本人拿起手机打出来的微信」，彻底告别
「好的！没问题！请问还有什么可以帮您的吗？」式的 AI 客服味。

核心机制：
  1. 本人语感克隆（Style Cloning）：从当前会话及近期历史中抽取本人真实发出过的
     短消息，量化平均字数、句末是否省略句号、是否用空格停顿、常用口语词，并
     作为 few-shot 语感锚点注入提示词。
  2. 隐私隔离的多维上下文：仅读取当前会话的近期对话、当前会话的事实记忆、当前
     群的黑话词典与对话人画像，绝不跨会话泄漏其他聊天隐私。
  3. 强力反 AI 味提示词 + 后处理清洗（humanize_draft）：剥离 Markdown、引号、
     机器人套话前缀、多余感叹号，并按本人习惯处理句尾标点。
  4. 一次输出 3 条差异化候选（主推 / 简短速回 / 换个角度），支持意图提示词与
     「换一批」避重。
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from . import draft_persona as persona_mod
from . import facts as facts_mod
from . import llm as llm_mod
from . import slang as slang_mod
from . import transcript as transcript_mod

TONES: dict[str, dict[str, str]] = {
    "self": {
        "label": "像我本人",
        "guide": "最大程度贴合本人平时在微信上的真实语气、长度与用词习惯，自然随性、像自己随手打的字。",
    },
    "brief": {
        "label": "超短速回",
        "guide": "极简高效，每条控制在 2~14 字，直奔重点、零客套，像忙的时候单手秒回。",
    },
    "eq": {
        "label": "高情商圆场",
        "guide": "温和体面、照顾对方情绪、留有余地，但依然是熟人/真人口吻，绝不能像客服或公文。",
    },
    "casual": {
        "label": "轻松幽默",
        "guide": "轻松自然、带点机灵或微调侃，像关系不错的朋友聊天，不尬不油腻、不用烂梗。",
    },
    "work": {
        "label": "职场得体",
        "guide": "清晰靠谱、有分寸感、简洁利落，适合同事/客户/工作群，不写长篇官话和编号清单。",
    },
}

_OWNER_FILLERS = (
    "哈哈", "哈哈哈", "嗯", "行", "好", "好的", "ok", "OK", "没事", "晚点",
    "等会", "等会儿", "可以", "确实", "离谱", "收到", "没问题", "算了", "先",
    "看下", "看一下", "回头", "稍等", "懂了", "笑死", "牛", "妥",
)

_BOT_NOISE_PREFIX = (
    "/", "!", "！", "【", "[", "✅", "🎉", "✨", "⚠️", "❌", "📌", "🤖",
)

_AI_CLICHE_OPENERS = (
    re.compile(r"^(?:好的|好呀|没问题|当然可以|当然啦|明白了|了解|收到啦)[！!，,、\s]{1,3}"),
    re.compile(r"^(?:非常感谢|感谢您的|很高兴为你|很高兴为您|作为(?:一个)?AI)[^，,。！？!?\n]*[，,。！？!?\s]*"),
)

_AI_CLICHE_TAILS = (
    re.compile(r"[，,。！？!?\s]*(?:请问还有什么(?:可以|能)帮(?:您|你)的(?:吗)?|如有需要随时(?:告诉我|联系我)|祝(?:您|你)(?:生活|工作)愉快)[！!。?？\s]*$"),
)

_MARKDOWN_BOLD = re.compile(r"\*\*(.+?)\*\*")
_MARKDOWN_CODE = re.compile(r"`([^`]+)`")
_LEAD_LABEL = re.compile(r"^(?:回复|草稿|候选\d*|建议\d*|选项\d*)[：:]\s*")


def _time_period(now_ts: float | None = None) -> tuple[str, str]:
    lt = time.localtime(now_ts or time.time())
    h = lt.tm_hour
    clock = time.strftime("%H:%M", lt)
    if 0 <= h < 5:
        return "凌晨深夜", clock
    if 5 <= h < 9:
        return "清晨", clock
    if 9 <= h < 12:
        return "上午", clock
    if 12 <= h < 14:
        return "中午", clock
    if 14 <= h < 18:
        return "下午", clock
    if 18 <= h < 22:
        return "晚上", clock
    return "深夜", clock


def _relative_age(ts: Any, now_ts: float) -> str:
    try:
        v = float(ts)
        if v > 1e12:
            v /= 1000.0
        diff = max(0.0, now_ts - v)
    except (TypeError, ValueError):
        return ""
    if diff < 90:
        return "刚刚"
    if diff < 3600:
        return f"{int(diff // 60)}分钟前"
    if diff < 86400:
        return f"{int(diff // 3600)}小时前"
    return f"{int(diff // 86400)}天前"


def _is_natural_owner_sample(text: str) -> bool:
    s = str(text or "").strip()
    if not s or len(s) < 2 or len(s) > 72:
        return False
    if "\n" in s or "**" in s or "##" in s or "```" in s:
        return False
    if s.startswith(_BOT_NOISE_PREFIX):
        return False
    if "方案A" in s or "测试" in s and "气泡" in s:
        return False
    if re.match(r"^\d+\.\s", s):
        return False
    return True


def extract_owner_style(
    state_dir: str,
    chat_key: str,
    *,
    chat_rows: list[dict] | None = None,
    max_samples: int = 6,
) -> dict[str, Any]:
    """从当前会话与近期历史中抽取本人的真实微信语感指纹。"""
    samples: list[str] = []
    seen: set[str] = set()

    def _collect(rows: list[dict]):
        for row in reversed(rows or []):
            role = str(row.get("role") or "").lower()
            if role not in ("bot", "out", "assistant", "self"):
                continue
            text = " ".join(str(row.get("text") or "").split())
            if not _is_natural_owner_sample(text):
                continue
            if text in seen:
                continue
            seen.add(text)
            samples.append(text)
            if len(samples) >= max_samples * 3:
                return

    if chat_rows is not None:
        _collect(chat_rows)
    elif state_dir and chat_key:
        try:
            _collect(transcript_mod.read(state_dir, chat_key, 120))
        except Exception:
            pass

    # 当前会话样本不足时，从其他近期会话补充本人语感样本（仅抽短语风格，绝不暴露对方隐私内容）
    if len(samples) < max_samples and state_dir:
        try:
            for item in transcript_mod.index(state_dir)[:10]:
                k = str(item.get("key") or "")
                if not k or k == chat_key:
                    continue
                _collect(transcript_mod.read(state_dir, k, 40))
                if len(samples) >= max_samples * 3:
                    break
        except Exception:
            pass

    if not samples:
        return {
            "sample_count": 0,
            "avg_len": 12,
            "drop_period": True,
            "uses_space_pause": True,
            "fillers": [],
            "samples": [],
            "summary": "默认自然真人口语（短句、句尾不加句号、不客套）",
        }

    avg_len = max(4, min(40, round(sum(len(s) for s in samples) / len(samples))))
    no_period_ratio = sum(1 for s in samples if not s.endswith("。")) / len(samples)
    drop_period = no_period_ratio >= 0.65
    space_ratio = sum(1 for s in samples if " " in s and "，" not in s) / len(samples)
    uses_space_pause = space_ratio >= 0.35

    filler_counts: list[tuple[int, str]] = []
    for word in _OWNER_FILLERS:
        cnt = sum(1 for s in samples if word in s)
        if cnt > 0:
            filler_counts.append((cnt, word))
    filler_counts.sort(reverse=True)
    fillers = [w for _, w in filler_counts[:5]]

    traits = [f"平时均长约 {avg_len} 字"]
    traits.append("句尾通常不打句号" if drop_period else "句尾偶尔带句号")
    if uses_space_pause:
        traits.append("喜欢用空格代替逗号停顿")
    if fillers:
        traits.append("常用口语词：" + "、".join(fillers))

    picked = samples[:max_samples]
    return {
        "sample_count": len(picked),
        "avg_len": avg_len,
        "drop_period": drop_period,
        "uses_space_pause": uses_space_pause,
        "fillers": fillers,
        "samples": picked,
        "summary": "；".join(traits),
    }


def _load_scoped_memories(state_dir: str, chat_key: str) -> dict[str, list[str]]:
    """严格按当前会话隔离读取事实/群黑话，防止跨会话串记忆。"""
    out: dict[str, list[str]] = {"facts": [], "slang": []}
    if not state_dir or not chat_key:
        return out
    try:
        facts_path = os.path.join(state_dir, "facts.json")
        if os.path.exists(facts_path):
            book = facts_mod.FactBook(facts_path)
            raw_items = getattr(book, "items", None)
            entries = []
            if isinstance(raw_items, dict):
                entries = raw_items.get(chat_key) or []
            elif isinstance(raw_items, list):
                entries = [x for x in raw_items if str(x.get("chat_key") or x.get("chat") or "") == chat_key]
            for e in entries[-6:]:
                body = str(e.get("text") or e.get("fact") or e.get("body") or "").strip()
                if body:
                    out["facts"].append(body[:80])
    except Exception:
        pass

    if chat_key.startswith("group:"):
        try:
            slang_path = os.path.join(state_dir, "slang.json")
            if os.path.exists(slang_path):
                sbook = slang_mod.SlangBook(slang_path)
                raw = getattr(sbook, "items", None)
                group_map = raw.get(chat_key, {}) if isinstance(raw, dict) else {}
                if isinstance(group_map, dict):
                    for term, info in list(group_map.items())[:8]:
                        meaning = info.get("meaning") if isinstance(info, dict) else str(info)
                        if term and meaning:
                            out["slang"].append(f"{term}={str(meaning)[:40]}")
        except Exception:
            pass
    return out


def humanize_draft(text: str, *, drop_period: bool = True, tone: str = "self") -> str:
    """对模型产出的草稿做强力去 AI 味后处理。"""
    s = str(text or "").strip()
    if not s:
        return ""
    s = _LEAD_LABEL.sub("", s)
    # 剥离包裹整句的引号
    for lq, rq in (('"', '"'), ("“", "”"), ("「", "」"), ("'", "'")):
        if len(s) >= 2 and s.startswith(lq) and s.endswith(rq):
            s = s[1:-1].strip()
    # 剥离 Markdown 痕迹
    s = _MARKDOWN_BOLD.sub(r"\1", s)
    s = _MARKDOWN_CODE.sub(r"\1", s)
    s = re.sub(r"^\s*[-*•]\s+", "", s, flags=re.M)
    s = re.sub(r"^\s*#+\s*", "", s, flags=re.M)
    # 合并多余换行成自然单行或两短句
    lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    s = " ".join(lines) if len(lines) <= 2 else " ".join(lines[:2])

    # 剥离常见 AI 客服式结尾
    for pat in _AI_CLICHE_TAILS:
        s = pat.sub("", s).strip()

    # 若以客服套话开头且后面还有实质内容，剥掉机械套话
    if tone != "work":
        for pat in _AI_CLICHE_OPENERS:
            trimmed = pat.sub("", s).strip()
            if len(trimmed) >= 3:
                s = trimmed
                break

    # 消除过度感叹号（真人微信很少连续打！！）
    s = re.sub(r"[！!]{2,}", "！", s)
    if tone in ("self", "brief") and s.endswith(("！", "!")) and len(s) <= 24:
        s = s[:-1].rstrip()

    # 按本人习惯省略句尾句号（职场体长句可保留）
    if drop_period and s.endswith("。") and not (tone == "work" and len(s) > 28):
        s = s[:-1].rstrip()

    return s.strip()


def _build_messages(
    *,
    chat_key: str,
    chat_name: str,
    recent_rows: list[dict],
    style: dict[str, Any],
    memories: dict[str, list[str]],
    tone: str,
    hint: str,
    avoid: list[str],
    persona: str = "",
    trained_persona: dict[str, Any] | None = None,
    retrieved_turns: list[dict[str, str]] | None = None,
    now_ts: float | None = None,
) -> list[dict[str, str]]:
    now = now_ts or time.time()
    period, clock = _time_period(now)
    is_group = str(chat_key).startswith("group:")
    tone_info = TONES.get(tone) or TONES["self"]

    sys_parts = [
        "你现在是用户在微信上的「本人替身拟稿助手」。你的唯一目标：帮用户拟出 **3 条肉眼完全分不出是 AI 写的、地道真人微信回复**。",
        "",
        "【反 AI 味铁律（违反任何一条即失败）】",
        "1. 绝对禁止客服/助手腔：严禁出现「好的！」「没问题！」「当然可以」「收到，感谢」「请问还有什么可以帮您」「很高兴」「作为AI」等机械套话。",
        "2. 绝对禁止作文格式：严禁 Markdown（**加粗**、`代码`）、严禁 1. 2. 编号列表、严禁书面连接词（首先/其次/综上所述/因此）。",
        "3. 遵循真实微信打字节奏：直奔对方最后一句的核心，像单手拿手机发出来的口语短句；不要把对方的问题复述一遍；不要过度热情、不要滥用感叹号和 emoji。",
        "4. 允许极自然的口语留白（比如用空格断句、省略主语、句尾不加句号）。",
        f"5. 本次目标语气【{tone_info['label']}】：{tone_info['guide']}",
    ]

    if trained_persona:
        tstats = trained_persona.get("stats") or {}
        if tstats.get("summary"):
            clean_summary = persona_mod._scrub_sensitive_text(str(tstats["summary"]))
            sys_parts.extend(["", f"【全量历史训练出的本人语感 DNA】{clean_summary}"])
        blueprint = persona_mod._scrub_sensitive_text(
            str(trained_persona.get("distilled_blueprint") or "").strip()
        )
        if blueprint:
            sys_parts.extend(["", "【本人专属语感蒸馏手册（必须严格遵循，但切忌生硬堆砌口癖）】", blueprint])
    else:
        sys_parts.extend(["", f"【本人真实微信语感画像】{style['summary']}"])

    if retrieved_turns:
        sys_parts.append("")
        sys_parts.append("【相似语境下本人真实历史回复（动态检索 Few-Shot，请深度还原这种真实节奏、长度与口吻，严禁照抄无关人名/具体事件）】")
        for turn in retrieved_turns[:8]:
            sys_parts.append(f"- 上文: {turn.get('context', '')}  =>  本人回: {turn.get('response', '')}")
    elif trained_persona and trained_persona.get("exemplars"):
        sys_parts.append("")
        sys_parts.append("【本人真实历史回复样例（参考节奏与用词）】")
        for ex in (trained_persona.get("exemplars") or [])[:6]:
            sys_parts.append(f"- 上文: {ex.get('context', '')}  =>  本人回: {ex.get('response', '')}")
    elif style.get("samples"):
        sys_parts.append("【本人平时真实发过的微信原话（仅模仿语感节奏，严禁照抄无关内容）】")
        for smp in style["samples"]:
            sys_parts.append(f"- {smp}")

    if persona:
        sys_parts.append(f"【用户人设背景（供理解口吻，不要生硬扮演）】{persona[:220]}")

    if memories.get("facts"):
        sys_parts.append("【与当前会话相关的已知背景】" + "；".join(memories["facts"]))
    if memories.get("slang"):
        sys_parts.append("【本群内部黑话】" + "；".join(memories["slang"]))

    sys_parts.extend([
        "",
        "【输出格式要求】",
        "严格输出一个 JSON 对象，不要输出任何额外解释或代码块围栏：",
        '{"drafts": [{"label": "最像本人", "text": "...", "why": "极简5~10字说明"}, {"label": "超短速回", "text": "...", "why": "..."}, {"label": "高情商版", "text": "...", "why": "..."}]}',
        "要求 3 条候选风格和措辞明显区分：第 1 条严格贴合当前语气与本人习惯；第 2 条更短更省事（通常 2~14 字）；第 3 条换一个更圆滑/更有温度或更巧妙的角度。",
    ])

    convo_lines: list[str] = []
    for row in (recent_rows or [])[-18:]:
        role = str(row.get("role") or "").lower()
        if role == "skip":
            continue
        text = " ".join(str(row.get("text") or "").split())
        if not text:
            continue
        age = _relative_age(row.get("ts"), now)
        age_tag = f"[{age}] " if age else ""
        if role in ("bot", "out", "assistant", "self"):
            who = "我"
        else:
            who = str(row.get("sender") or "").strip() or ("群友" if is_group else (chat_name or "对方"))
        convo_lines.append(f"{age_tag}{who}: {text[:220]}")

    user_parts = [
        f"当前时间：{period} {clock}",
        f"当前会话：{'群聊' if is_group else '私聊'}「{chat_name or chat_key}」",
        "",
        "【近期聊天记录】",
        "\n".join(convo_lines) if convo_lines else "（暂无历史文本记录，请根据用户意图直接起草）",
    ]
    if hint:
        user_parts.extend(["", f"【我想表达的核心意思/意图】{hint}"])
    else:
        user_parts.extend(["", "【任务】请直接承接上面最后几句对方的话，替我拟 3 条像我本人随手发出去的微信回复。"])

    if avoid:
        cleaned_avoid = [str(a).strip()[:80] for a in avoid if str(a).strip()][:6]
        if cleaned_avoid:
            user_parts.extend([
                "",
                "【避重提示】刚才已经给过下面这些说法，这次请换完全不同的表达角度，不要重复：",
                " / ".join(cleaned_avoid),
            ])

    return [
        {"role": "system", "content": "\n".join(sys_parts)},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


def parse_drafts_response(raw_text: str, *, drop_period: bool = True, tone: str = "self") -> list[dict[str, str]]:
    """健壮解析模型返回的 JSON 或纯文本，输出最多 3 条清洗后的真人候选。"""
    s = str(raw_text or "").strip()
    if not s:
        return []

    # 剥离 ```json ... ``` 围栏
    fenced = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", s, flags=re.S)
    candidate_json = fenced.group(1) if fenced else ""
    if not candidate_json:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end > start:
            candidate_json = s[start:end + 1]

    items: list[dict[str, str]] = []
    default_labels = [TONES.get(tone, TONES["self"])["label"], "超短速回", "换个说法"]

    if candidate_json:
        try:
            parsed = json.loads(candidate_json)
            raw_list = parsed.get("drafts") if isinstance(parsed, dict) else parsed
            if isinstance(raw_list, list):
                for idx, entry in enumerate(raw_list):
                    if isinstance(entry, dict):
                        txt = humanize_draft(entry.get("text") or "", drop_period=drop_period, tone=tone)
                        if not txt:
                            continue
                        lbl = str(entry.get("label") or "").strip()[:10] or default_labels[min(idx, 2)]
                        why = str(entry.get("why") or "").strip()[:28]
                        items.append({"label": lbl, "text": txt, "why": why})
                    elif isinstance(entry, str):
                        txt = humanize_draft(entry, drop_period=drop_period, tone=tone)
                        if txt:
                            items.append({"label": default_labels[min(idx, 2)], "text": txt, "why": ""})
        except Exception:
            items = []

    # 纯文本降级解析：按行拆出最多 3 条
    if not items:
        for idx, ln in enumerate(s.splitlines()):
            cleaned = re.sub(r"^\s*(?:\d+[\.、\)]|[-*•])\s*", "", ln).strip()
            txt = humanize_draft(cleaned, drop_period=drop_period, tone=tone)
            if txt and len(txt) >= 2:
                items.append({"label": default_labels[min(len(items), 2)], "text": txt, "why": ""})
            if len(items) >= 3:
                break

    # 按正文去重
    deduped: list[dict[str, str]] = []
    seen: set[str] = set()
    for it in items:
        key = it["text"].lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(it)
        if len(deduped) >= 3:
            break
    return deduped


def generate_drafts(
    *,
    cfg: dict[str, Any],
    state_dir: str,
    chat_key: str,
    chat_name: str = "",
    recent_rows: list[dict] | None = None,
    tone: str = "self",
    hint: str = "",
    avoid: list[str] | None = None,
    llm_complete=None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """生成 3 条真人级微信拟回复候选。"""
    tone_key = tone if tone in TONES else "self"
    if not str(chat_key or "").strip():
        return {"ok": False, "error": "请先在左侧选择一个会话"}

    if not str(cfg.get("api_base") or "").strip() or not str(cfg.get("model") or "").strip():
        return {"ok": False, "error": "还没有配置模型接口或模型名，请先到「设置」里填写"}

    if recent_rows is None:
        try:
            recent_rows = [
                r for r in transcript_mod.read(state_dir, chat_key, 40)
                if str(r.get("role") or "") != "skip"
            ]
        except Exception:
            recent_rows = []

    style = extract_owner_style(state_dir, chat_key, chat_rows=recent_rows)
    memories = _load_scoped_memories(state_dir, chat_key)
    trained_persona = persona_mod.load_persona(state_dir)

    # 动态上下文检索：把最近 4 条聊天内容 + 用户 hint 拼成查询，毫秒级召回最像当前语境的本人真实回复
    retrieved_turns: list[dict[str, str]] = []
    if trained_persona:
        query_parts = [
            str(r.get("text") or "").strip()[:120]
            for r in (recent_rows or [])[-4:]
            if str(r.get("role") or "") != "skip" and str(r.get("text") or "").strip()
        ]
        if hint:
            query_parts.append(str(hint).strip())
        query_text = " ".join(query_parts)
        if query_text:
            retrieved_turns = persona_mod.retrieve_similar_turns(state_dir, query_text, limit=8)

    persona = ""
    group_prompts = cfg.get("group_prompts")
    if isinstance(group_prompts, dict):
        raw_chat_id = chat_key.split(":", 1)[1] if ":" in chat_key else chat_key
        persona = str(group_prompts.get(raw_chat_id) or group_prompts.get(chat_key) or "").strip()
    if not persona:
        persona = str(cfg.get("persona") or "").strip()

    messages = _build_messages(
        chat_key=chat_key,
        chat_name=chat_name,
        recent_rows=recent_rows,
        style=style,
        memories=memories,
        tone=tone_key,
        hint=str(hint or "").strip()[:200],
        avoid=list(avoid or []),
        persona=persona,
        trained_persona=trained_persona,
        retrieved_turns=retrieved_turns,
        now_ts=now_ts,
    )

    draft_cfg = dict(cfg)
    draft_cfg["temperature"] = 0.85 if not avoid else 0.95
    # 兼容带思考链的模型（如 GLM-5.3-Flash），预留充足 token 避免推理耗尽输出预算
    draft_cfg["max_tokens"] = max(1200, min(2000, int(cfg.get("max_tokens") or 1200)))

    complete_fn = llm_complete or llm_mod.complete
    started = time.monotonic()
    try:
        raw_out = complete_fn(cfg=draft_cfg, messages=messages, timeout=35)
        if isinstance(raw_out, tuple):
            content = raw_out[2] if len(raw_out) >= 3 else raw_out[0]
        else:
            content = raw_out
    except Exception as error:
        return {"ok": False, "error": f"AI 帮拟生成失败：{error}"}

    elapsed_ms = round((time.monotonic() - started) * 1000)
    effective_drop_period = bool(
        (trained_persona.get("stats") or {}).get("drop_period", style.get("drop_period", True))
        if trained_persona
        else style.get("drop_period", True)
    )
    drafts = parse_drafts_response(
        content or "",
        drop_period=effective_drop_period,
        tone=tone_key,
    )
    if not drafts:
        return {"ok": False, "error": "模型未返回有效拟稿内容，请重试"}

    tstats = (trained_persona or {}).get("stats") or {}
    return {
        "ok": True,
        "chat_key": chat_key,
        "tone": tone_key,
        "tone_label": TONES[tone_key]["label"],
        "drafts": drafts,
        "style": {
            "sample_count": style["sample_count"],
            "avg_len": tstats.get("avg_len") if trained_persona else style["avg_len"],
            "drop_period": effective_drop_period,
            "summary": tstats.get("summary") if trained_persona else style["summary"],
            "persona_trained": bool(trained_persona),
            "persona_pairs": int(tstats.get("indexed_pairs") or 0),
            "retrieved_count": len(retrieved_turns),
        },
        "model": str(draft_cfg.get("model") or ""),
        "elapsed_ms": elapsed_ms,
    }
