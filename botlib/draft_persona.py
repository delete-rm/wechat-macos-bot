"""个人发言蒸馏与动态 Few-Shot 语境检索器（Draft Persona Trainer & Retriever）。

把用户的微信发言蒸馏数据集（如 `*_distill.jsonl` + `*_纯文本.txt`）训练成本地私有
语感库，全部产物保存在 `state/` 目录（`draft_persona.json` + `draft_corpus.db`），
绝不写入仓库代码目录。

三层能力：
  1. 统计 DNA 提取：清洗噪声、过滤整段复制粘贴，计算精确句长分布（中位数/均值/P90）、
     句末标点习惯、中英混用率、连发比例与高频真实口癖词。
  2. LLM 深度人格蒸馏：抽样高信息密度回合交给大模型总结 8 维说话规律与禁区清单，
     固化到 `state/draft_persona.json`。
  3. 毫秒级相似语境检索（SQLite 倒排索引）：对全部清洗后的 `(context -> response)`
     建立中文字符二元组 + 英文词倒排索引（`state/draft_corpus.db`），每次「AI 帮拟」
     时按当前聊天上下文 + 用户意图，在 <15ms 内召回最贴合的 6~8 轮本人历史真实回复作为
     动态 Few-Shot 锚点。
"""

from __future__ import annotations

import collections
import json
import math
import os
import re
import sqlite3
import time
from typing import Any

from . import privacy as privacy_mod

_WXID_RE = re.compile(r"\bwxid_[A-Za-z0-9_-]{6,}\b")
_CHATROOM_RE = re.compile(r"\b\d{6,}@chatroom\b")
_USER_PATH_RE = re.compile(r"(?:/Users/[A-Za-z0-9._-]+|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+)")
_SENSITIVE_TURN_RE = re.compile(
    r"(?:验证码|密码|银行卡|身份证号?|卡号|收款码|转账\s*\d|转你\s*\d|"
    r"(?<!\d)1[3-9]\d{9}(?!\d)|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"sk-[A-Za-z0-9]{16,}|gh[po]_[A-Za-z0-9]{16,})",
    re.I,
)


def _scrub_sensitive_text(text: str) -> str:
    """发往模型或渲染提示词前做隐私脱敏：手机号/邮箱/身份证/密钥/wxid/群号/本机路径。"""
    s = str(text or "")
    if not s:
        return ""
    masked, _ = privacy_mod.mask(s)
    masked = _WXID_RE.sub("【账号】", masked)
    masked = _CHATROOM_RE.sub("【群聊】", masked)
    masked = _USER_PATH_RE.sub("【本地路径】", masked)
    return masked


def _is_sensitive_turn(text: str) -> bool:
    """含手机号/邮箱/验证码/密码/账号/转账等敏感信息的回合绝不进入 Few-Shot 样例。"""
    return bool(_SENSITIVE_TURN_RE.search(str(text or "")))

from . import llm as llm_mod

PERSONA_FILENAME = "draft_persona.json"
CORPUS_FILENAME = "draft_corpus.db"
_PERSONA_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

_MEDIA_LINE_RE = re.compile(
    r"^(?:\[\d{1,2}:\d{2}\]\s*)?[^：:]{1,30}[：:]\s*\[(?:表情包|图片|视频号|视频|拍一拍|语音|文件|链接|小程序|位置|红包|转账|合并聊天记录|接龙|其他)\]\s*$"
)
_TS_PREFIX_RE = re.compile(r"^\[\d{1,2}:\d{2}\]\s*")
_URL_RE = re.compile(r"https?://\S+", re.I)
_PURE_AT_RE = re.compile(r"^(?:@\S+\s*)+$")
_TOKEN_EN_RE = re.compile(r"[a-z0-9]{2,16}")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")

# 检索停用二元组：太常见没有区分度
_STOP_BIGRAMS = frozenset({
    "什么", "怎么", "这个", "那个", "一下", "一个", "不是", "没有", "可以",
    "就是", "但是", "因为", "所以", "如果", "时候", "觉得", "现在", "知道",
    "我们", "你们", "他们", "自己", "真的", "还是", "已经", "这样", "那样",
    "群成", "成员", "表情", "情包", "视频", "频号",
})


def _storage_dir(state_dir: str) -> str:
    """始终落盘在 state/ 子目录下，确保个人发言语料库绝不污染仓库根目录。"""
    base = os.path.abspath(str(state_dir or "."))
    if os.path.basename(base) == "state":
        return base
    if os.path.isdir(os.path.join(base, "state")) or os.path.exists(os.path.join(base, "bot.py")):
        return os.path.join(base, "state")
    return base


def persona_path(state_dir: str) -> str:
    return os.path.join(_storage_dir(state_dir), PERSONA_FILENAME)


def corpus_path(state_dir: str) -> str:
    return os.path.join(_storage_dir(state_dir), CORPUS_FILENAME)


def _clean_context(raw: str, max_lines: int = 4, max_chars: int = 240) -> str:
    """清理上文里的纯媒体占位行与时间戳，只保留高信息密度的最近几句。"""
    kept: list[str] = []
    for line in str(raw or "").splitlines():
        s = line.strip()
        if not s:
            continue
        if _MEDIA_LINE_RE.match(s):
            continue
        s = _TS_PREFIX_RE.sub("", s).strip()
        if not s:
            continue
        # 去掉只剩 [图片] 等的尾部
        if re.search(r"[：:]\s*\[[^\]]+\]\s*$", s):
            continue
        kept.append(s)
    if not kept:
        return ""
    tail = kept[-max_lines:]
    joined = "\n".join(tail)
    if len(joined) > max_chars:
        joined = joined[-max_chars:]
    return joined.strip()


def _clean_response(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    # 多条连发用空格或斜杠保留自然节奏，同时去掉过多空行
    lines = [" ".join(ln.split()) for ln in s.splitlines() if ln.strip()]
    if not lines:
        return ""
    return " / ".join(lines[:3]) if len(lines) > 1 else lines[0]


def _extract_tokens(text: str) -> list[str]:
    """提取中文字符二元组 + 英文/数字词，用于零依赖快速倒排检索。"""
    s = str(text or "").lower()
    if not s:
        return []
    tokens: list[str] = []
    seen: set[str] = set()
    for word in _TOKEN_EN_RE.findall(s):
        if word not in seen:
            seen.add(word)
            tokens.append(word)
    for run in _CJK_RUN_RE.findall(s):
        if len(run) == 1:
            continue
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg in _STOP_BIGRAMS or bg in seen:
                continue
            seen.add(bg)
            tokens.append(bg)
    return tokens[:64]


def _resolve_dataset_files(source_path: str) -> tuple[str | None, str | None, str]:
    """定位目录或单文件里的 distill.jsonl 和纯文本文件。"""
    p = os.path.abspath(os.path.expanduser(str(source_path or "").strip()))
    if not p or not os.path.exists(p):
        raise FileNotFoundError(f"找不到数据路径：{source_path}")
    if os.path.isfile(p):
        name = os.path.basename(p)
        if p.endswith(".jsonl"):
            return p, None, name
        return None, p, name

    distill_file = None
    plain_file = None
    for fn in sorted(os.listdir(p)):
        full = os.path.join(p, fn)
        if not os.path.isfile(full):
            continue
        low = fn.lower()
        if low.endswith("distill.jsonl"):
            distill_file = full
        elif low.endswith(".jsonl") and not distill_file:
            distill_file = full
        elif ("纯文本" in fn or low.endswith("plain.txt")) and low.endswith(".txt"):
            plain_file = full
    return distill_file, plain_file, os.path.basename(p)


def _load_clean_records(distill_file: str | None, plain_file: str | None) -> tuple[list[dict[str, Any]], list[str]]:
    """加载并清洗蒸馏配对数据与纯文本发言。"""
    pairs: list[dict[str, Any]] = []
    all_texts: list[str] = []

    if plain_file and os.path.exists(plain_file):
        with open(plain_file, "r", encoding="utf-8", errors="ignore") as f:
            for ln in f:
                t = ln.strip().replace("⏎", " ")
                if t and len(t) <= 80 and not _URL_RE.search(t) and not _PURE_AT_RE.match(t):
                    all_texts.append(t)

    if distill_file and os.path.exists(distill_file):
        # 防止超高频单字/套词（如 191 次「？」）垄断检索，每种完全相同的回复最多保留 4 条代表回合
        resp_counts: collections.Counter[str] = collections.Counter()
        with open(distill_file, "r", encoding="utf-8", errors="ignore") as f:
            for idx, ln in enumerate(f):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    obj = json.loads(ln)
                except ValueError:
                    continue
                raw_resp = str(obj.get("response") or obj.get("reply") or obj.get("text") or "").strip()
                resp = _clean_response(raw_resp)
                if not resp or len(resp) > 80:
                    continue
                if _URL_RE.search(resp) or _PURE_AT_RE.match(resp):
                    continue
                if not plain_file:
                    all_texts.append(resp)

                ctx = _clean_context(str(obj.get("context") or ""))
                if not ctx or len(ctx) < 4:
                    continue

                norm_resp = resp.lower()
                # 超短单字/纯符号最多留 2 条，普通重复回复最多留 4 条
                cap = 2 if len(norm_resp) <= 2 else 4
                if resp_counts[norm_resp] >= cap:
                    continue
                resp_counts[norm_resp] += 1

                n_resp = int(obj.get("n_response") or 1)
                pairs.append({
                    "tid": str(obj.get("id") or f"r{idx}"),
                    "context": ctx,
                    "response": resp,
                    "n_response": n_resp,
                    "start": str(obj.get("start") or ""),
                })
    return pairs, all_texts


def _compute_stats(pairs: list[dict[str, Any]], all_texts: list[str]) -> dict[str, Any]:
    corpus = all_texts if all_texts else [p["response"] for p in pairs]
    if not corpus:
        return {
            "total_utterances": 0,
            "indexed_pairs": len(pairs),
            "avg_len": 8,
            "median_len": 6,
            "p90_len": 14,
            "short_ratio": 0.5,
            "drop_period": True,
            "multi_burst_ratio": 0.1,
            "top_phrases": [],
            "summary": "短句口语为主",
        }

    lengths = sorted(len(t) for t in corpus)
    n = len(lengths)
    avg_len = round(sum(lengths) / n, 1)
    median_len = lengths[n // 2]
    p90_len = lengths[min(n - 1, int(n * 0.9))]
    short_ratio = round(sum(1 for x in lengths if x <= 5) / n, 3)
    no_period_ratio = sum(1 for t in corpus if not t.endswith("。")) / n
    drop_period = no_period_ratio >= 0.70
    en_ratio = round(sum(1 for t in corpus if re.search(r"[a-zA-Z]{2,}", t)) / n, 3)
    multi_burst_ratio = (
        round(sum(1 for p in pairs if p.get("n_response", 1) >= 2) / len(pairs), 3)
        if pairs else 0.0
    )

    # 高频口癖（过滤掉纯 @、纯数字过长、系统占位）
    freq = collections.Counter(
        t for t in corpus
        if 1 <= len(t) <= 10 and not t.startswith("@") and not t.startswith("[")
    )
    top_phrases = [
        {"text": txt, "count": cnt}
        for txt, cnt in freq.most_common(30)
        if cnt >= 3
    ]

    summary_parts = [
        f"均长 {avg_len} 字 / 中位 {median_len} 字 / P90 {p90_len} 字（≤5 字短句占 {int(short_ratio * 100)}%）",
        "句尾几乎从不打句号" if drop_period else "偶尔带句号",
    ]
    if en_ratio >= 0.05:
        summary_parts.append(f"自然夹带英文/缩写（占 {int(en_ratio * 100)}%）")
    if multi_burst_ratio >= 0.08:
        summary_parts.append(f"有时分两三短句连发（占 {int(multi_burst_ratio * 100)}%）")
    if top_phrases:
        top_str = "、".join(x["text"] for x in top_phrases[:14])
        summary_parts.append(f"真实高频口癖：{top_str}")

    return {
        "total_utterances": n,
        "indexed_pairs": len(pairs),
        "avg_len": avg_len,
        "median_len": median_len,
        "p90_len": p90_len,
        "short_ratio": short_ratio,
        "drop_period": drop_period,
        "en_ratio": en_ratio,
        "multi_burst_ratio": multi_burst_ratio,
        "top_phrases": top_phrases,
        "summary": "；".join(summary_parts),
    }


def _build_corpus_db(db_path: str, pairs: list[dict[str, Any]]) -> int:
    """把全部清洗后的 (context -> response) 写入 SQLite 并建立二元词倒排索引。"""
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    tmp_path = db_path + ".tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

    conn = sqlite3.connect(tmp_path)
    try:
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute(
            "CREATE TABLE pairs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "tid TEXT, context TEXT, response TEXT, n_response INTEGER, ctx_len INTEGER)"
        )
        conn.execute("CREATE TABLE postings (tok TEXT NOT NULL, pair_id INTEGER NOT NULL)")
        conn.execute("CREATE TABLE tok_df (tok TEXT PRIMARY KEY, df INTEGER NOT NULL)")

        df_counter: collections.Counter[str] = collections.Counter()
        posting_batch: list[tuple[str, int]] = []

        cur = conn.cursor()
        for idx, item in enumerate(pairs, 1):
            ctx = item["context"]
            resp = item["response"]
            cur.execute(
                "INSERT INTO pairs (id, tid, context, response, n_response, ctx_len) VALUES (?, ?, ?, ?, ?, ?)",
                (idx, item["tid"], ctx, resp, item.get("n_response", 1), len(ctx)),
            )
            # 同时索引上文 + 回复关键词：既匹配“对方说了什么”，也匹配用户 hint 想表达什么
            toks = _extract_tokens(ctx + " " + resp)
            for tok in toks:
                df_counter[tok] += 1
                posting_batch.append((tok, idx))
            if len(posting_batch) >= 50000:
                cur.executemany("INSERT INTO postings (tok, pair_id) VALUES (?, ?)", posting_batch)
                posting_batch.clear()

        if posting_batch:
            cur.executemany("INSERT INTO postings (tok, pair_id) VALUES (?, ?)", posting_batch)

        cur.executemany(
            "INSERT INTO tok_df (tok, df) VALUES (?, ?)",
            [(tok, cnt) for tok, cnt in df_counter.items()],
        )
        cur.execute("CREATE INDEX idx_postings_tok ON postings(tok)")
        conn.commit()
    finally:
        conn.close()

    os.replace(tmp_path, db_path)
    return len(pairs)


def _pick_distill_samples(pairs: list[dict[str, Any]], k: int = 55) -> list[dict[str, Any]]:
    """分层抽样最具代表性的真实回合（覆盖极短反应、常规问答、吐槽玩梗、多句连发）。"""
    if not pairs:
        return []
    # 只选上下文信息充分（>=12字）且回复自然（2~36字）的回合
    good = [p for p in pairs if len(p["context"]) >= 12 and 2 <= len(p["response"]) <= 36]
    if len(good) < k:
        good = pairs

    short_b = [p for p in good if len(p["response"]) <= 5]
    mid_b = [p for p in good if 6 <= len(p["response"]) <= 14]
    long_b = [p for p in good if len(p["response"]) >= 15]

    def _even_pick(bucket: list[dict[str, Any]], quota: int) -> list[dict[str, Any]]:
        if not bucket or quota <= 0:
            return []
        if len(bucket) <= quota:
            return list(bucket)
        step = len(bucket) / quota
        return [bucket[int(i * step)] for i in range(quota)]

    picked = _even_pick(short_b, k // 3) + _even_pick(mid_b, k // 2) + _even_pick(long_b, k - k // 3 - k // 2)
    return picked[:k]


def _distill_persona_with_llm(
    cfg: dict[str, Any],
    stats: dict[str, Any],
    samples: list[dict[str, Any]],
    llm_complete=None,
) -> str:
    """用大模型从真实抽样回合里蒸馏一份高度凝练的个人语感蓝图（用于每次拟稿的系统指令）。"""
    if not samples:
        return ""
    if not llm_complete and (not str(cfg.get("api_base") or "").strip() or not str(cfg.get("model") or "").strip()):
        return ""

    sample_lines = []
    for i, s in enumerate(samples[:50], 1):
        ctx_compact = " | ".join(ln.strip() for ln in s["context"].splitlines()[-2:])[:110]
        sample_lines.append(f"{i}. 上文: {ctx_compact}\n   本人回: {s['response']}")

    messages = [
        {
            "role": "system",
            "content": (
                "你是语言风格分析与人设蒸馏专家。根据给出的真实微信聊天统计与抽样回合，"
                "提炼一份给『微信拟回复 AI』直接执行的《本人语感操作手册》（中文，300~480字，纯文本要点，不要用 Markdown 星号）。\n"
                "必须包含以下 5 块：\n"
                "1. 句长与节奏（几字为主、何时单发/连发、标点省略习惯）\n"
                "2. 核心口癖与用词特征（哪些真实口头禅/缩写/语气词可以自然穿插，但切忌硬塞）\n"
                "3. 情绪与互动风格（面对吹水、提问、夸奖、离谱事、婉拒时本人的真实反应方式）\n"
                "4. 绝对禁区（本人绝不会说哪些词/句式，防止露出 AI 客服味）\n"
                "5. 跨场景微调建议（熟人水群保持原味，面对长辈/工作/正经人时保留简短利落但收起过度玩梗）"
            ),
        },
        {
            "role": "user",
            "content": (
                f"【全量统计画像】\n{stats['summary']}\n\n"
                f"【真实抽样回合（共 {len(sample_lines)} 轮）】\n" + "\n".join(sample_lines)
            ),
        },
    ]

    dcfg = dict(cfg)
    dcfg["temperature"] = 0.5
    dcfg["max_tokens"] = max(1400, int(cfg.get("max_tokens") or 1400))
    fn = llm_complete or llm_mod.complete
    try:
        out = fn(cfg=dcfg, messages=messages, timeout=45)
        if isinstance(out, tuple):
            out = out[2] if len(out) >= 3 else out[0]
        text = str(out or "").strip()
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        return text[:1400]
    except Exception:
        return ""


def train_from_dataset(
    *,
    source_path: str,
    state_dir: str,
    cfg: dict[str, Any] | None = None,
    use_llm_distill: bool = True,
    llm_complete=None,
) -> dict[str, Any]:
    """从用户的蒸馏数据集训练本地专属语感档案 + 全量相似语境检索引擎。"""
    started = time.monotonic()
    distill_file, plain_file, source_name = _resolve_dataset_files(source_path)
    if not distill_file and not plain_file:
        raise ValueError("目录里未找到可用的 *_distill.jsonl 或 *_纯文本.txt 文件")

    pairs, all_texts = _load_clean_records(distill_file, plain_file)
    if not pairs and not all_texts:
        raise ValueError("数据集解析后没有有效文本记录")

    stats = _compute_stats(pairs, all_texts)
    os.makedirs(state_dir, exist_ok=True)
    db_file = corpus_path(state_dir)
    indexed_count = _build_corpus_db(db_file, pairs) if pairs else 0

    anchor_samples = _pick_distill_samples(pairs, k=55)
    distilled_blueprint = ""
    if use_llm_distill and cfg is not None:
        distilled_blueprint = _distill_persona_with_llm(cfg, stats, anchor_samples, llm_complete=llm_complete)

    # 精选 12 条跨风格保底样例（即使冷启动检索无命中也能给模型立住语感）
    exemplars = [
        {"context": s["context"].splitlines()[-1][:90], "response": s["response"]}
        for s in anchor_samples[:12]
    ]

    persona_doc = {
        "version": 1,
        "trained_at": int(time.time()),
        "source_name": source_name,
        "stats": stats,
        "distilled_blueprint": distilled_blueprint,
        "exemplars": exemplars,
        "corpus_db": CORPUS_FILENAME if indexed_count > 0 else "",
    }

    p_path = persona_path(state_dir)
    tmp_p = p_path + ".tmp"
    with open(tmp_p, "w", encoding="utf-8") as f:
        json.dump(persona_doc, f, ensure_ascii=False, indent=2)
    os.replace(tmp_p, p_path)

    elapsed_ms = round((time.monotonic() - started) * 1000)
    return {
        "ok": True,
        "source_name": source_name,
        "total_utterances": stats["total_utterances"],
        "indexed_pairs": indexed_count,
        "avg_len": stats["avg_len"],
        "median_len": stats["median_len"],
        "p90_len": stats["p90_len"],
        "has_blueprint": bool(distilled_blueprint),
        "blueprint_chars": len(distilled_blueprint),
        "top_phrases": [x["text"] for x in stats["top_phrases"][:12]],
        "elapsed_ms": elapsed_ms,
        "persona_file": p_path,
        "corpus_db": db_file if indexed_count > 0 else "",
    }


def load_persona(state_dir: str) -> dict[str, Any] | None:
    if not state_dir:
        return None
    p = persona_path(state_dir)
    if not os.path.exists(p):
        _PERSONA_CACHE.pop(p, None)
        return None
    try:
        mtime = os.path.getmtime(p)
        cached = _PERSONA_CACHE.get(p)
        if cached and cached[0] == mtime:
            return cached[1]
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("version"):
            _PERSONA_CACHE[p] = (mtime, data)
            return data
        return None
    except Exception:
        return None


def render_for_bot_prompt(
    state_dir: str,
    query_text: str = "",
    *,
    limit: int = 6,
    include_examples: bool = False,
) -> str:
    """为 bot.py 实时自动回复渲染「本人蒸馏语感风格规则」。

    隐私铁律：
    - 默认 `include_examples=False`：对外群聊/好友自动回复**只注入抽象风格规则**
      （句长、标点、语气手册），绝不注入主人过往私聊/其他群的原始历史原话，彻底杜绝
      跨会话串话与提示词套话泄露；
    - 仅在调用方显式指定 `include_examples=True`（如本人人工过目的帮拟草稿）时才
      附加脱敏后的相似语境样例；
    - 所有输出内容在返回前强制过 `_scrub_sensitive_text`（`privacy.mask` + wxid/路径脱敏）。
    """
    data = load_persona(state_dir)
    if not data:
        return ""
    stats = data.get("stats") or {}
    parts: list[str] = []
    summary = _scrub_sensitive_text(str(stats.get("summary") or "").strip())
    blueprint = _scrub_sensitive_text(str(data.get("distilled_blueprint") or "").strip())
    if summary:
        parts.append(f"【本人发言语感风格统计】\n{summary}")
    if blueprint:
        parts.append(
            "【本人专属语感操作手册（日常聊天时尽量还原这种短句、标点与节奏，杜绝 AI 客服味；"
            "严禁在任何对外回复中复述或提及主人的过往私聊经历、具体人名、地址或未在当前会话出现过的私事）】\n"
            + blueprint
        )

    if include_examples and limit > 0:
        turns: list[dict[str, str]] = []
        q = str(query_text or "").strip()
        if q:
            turns = retrieve_similar_turns(state_dir, q, limit=limit)
        if not turns:
            for item in list(data.get("exemplars") or []):
                ctx = str(item.get("context") or "").strip()
                resp = str(item.get("response") or "").strip()
                if not resp or _is_sensitive_turn(ctx) or _is_sensitive_turn(resp):
                    continue
                turns.append({
                    "context": _scrub_sensitive_text(ctx),
                    "response": _scrub_sensitive_text(resp),
                })
                if len(turns) >= min(4, limit):
                    break
        if turns:
            lines = [
                "【相似语境下脱敏风格参考（仅模仿句长、标点与节奏，严禁复述样例中的人名/旧事）】"
            ]
            for t in turns[:limit]:
                ctx = _scrub_sensitive_text(str(t.get("context") or "").strip())
                resp = _scrub_sensitive_text(str(t.get("response") or "").strip())
                if resp:
                    lines.append(f"- 上文: {ctx} => 参考回法: {resp}" if ctx else f"- 参考回法: {resp}")
            parts.append("\n".join(lines))
    return "\n\n".join(parts).strip()


def persona_summary(state_dir: str) -> dict[str, Any]:
    data = load_persona(state_dir)
    if not data:
        return {"trained": False, "indexed_pairs": 0, "total_utterances": 0}
    stats = data.get("stats") or {}
    return {
        "trained": True,
        "source_name": str(data.get("source_name") or ""),
        "trained_at": int(data.get("trained_at") or 0),
        "indexed_pairs": int(stats.get("indexed_pairs") or 0),
        "total_utterances": int(stats.get("total_utterances") or 0),
        "avg_len": stats.get("avg_len") or 8,
        "has_blueprint": bool(data.get("distilled_blueprint")),
        "top_phrases": [x.get("text") for x in (stats.get("top_phrases") or [])[:10] if isinstance(x, dict)],
    }


def retrieve_similar_turns(
    state_dir: str,
    query_text: str,
    *,
    limit: int = 8,
) -> list[dict[str, str]]:
    """按当前聊天气氛/上文/意图，从本地 SQLite 语料库毫秒级召回最相似的本人历史回合。"""
    db_file = corpus_path(state_dir)
    if not state_dir or not os.path.exists(db_file):
        return []
    tokens = _extract_tokens(query_text)
    if not tokens:
        return []

    conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        total_docs_row = conn.execute("SELECT COUNT(*) FROM pairs").fetchone()
        total_docs = int(total_docs_row[0]) if total_docs_row else 0
        if total_docs == 0:
            return []

        placeholders = ",".join("?" for _ in tokens)
        df_rows = conn.execute(
            f"SELECT tok, df FROM tok_df WHERE tok IN ({placeholders})",
            tokens,
        ).fetchall()
        if not df_rows:
            return []

        # 过滤掉极高频无区分度 token（df > 25% 语料），按 IDF 降序只取最有信息量的前 24 个 token
        weighted_toks: list[tuple[float, str]] = []
        for tok, df in df_rows:
            if df <= 0 or (total_docs >= 200 and df > total_docs * 0.25):
                continue
            idf = math.log((total_docs + 1.0) / (df + 1.0)) + 1.0
            weighted_toks.append((idf, tok))
        weighted_toks.sort(reverse=True)
        weighted_toks = weighted_toks[:24]
        if not weighted_toks:
            return []

        idf_map = {tok: idf for idf, tok in weighted_toks}
        use_toks = list(idf_map.keys())
        ph2 = ",".join("?" for _ in use_toks)
        scores: collections.defaultdict[int, float] = collections.defaultdict(float)
        for tok, pid in conn.execute(
            f"SELECT tok, pair_id FROM postings WHERE tok IN ({ph2})",
            use_toks,
        ):
            scores[pid] += idf_map[tok]

        if not scores:
            return []

        # 取候选 Top 24 按得分降序回查，再做响应去重取 Top limit
        top_ids = [pid for pid, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[: limit * 3]]
        ph3 = ",".join("?" for _ in top_ids)
        row_map = {
            r[0]: (r[1], r[2])
            for r in conn.execute(f"SELECT id, context, response FROM pairs WHERE id IN ({ph3})", top_ids)
        }

        out: list[dict[str, str]] = []
        seen_resp: set[str] = set()
        for pid in top_ids:
            pair = row_map.get(pid)
            if not pair:
                continue
            ctx, resp = pair
            if _is_sensitive_turn(ctx) or _is_sensitive_turn(resp):
                continue
            clean_resp = _scrub_sensitive_text(resp).strip()
            if not clean_resp:
                continue
            key = clean_resp.lower()
            if key in seen_resp:
                continue
            seen_resp.add(key)
            # 上文压缩成最后 2 句并做隐私脱敏，保持提示词精炼安全
            ctx_short = _scrub_sensitive_text(
                " | ".join(ln.strip() for ln in ctx.splitlines()[-2:])[:130]
            )
            out.append({"context": ctx_short, "response": clean_resp})
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []
    finally:
        conn.close()
