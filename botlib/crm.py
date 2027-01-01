"""以人为中心的私人记忆图谱（Personal CRM）：人物卡片 + 承诺账本 + 聊前小纸条。

把散落在 FactBook（结构化事实与变更历史）、FollowupBook（未兑现承诺）、
Brain / SemanticIndex（历史原话与语义记忆）和 ProfileStore（人物画像）里的线索，
按「人」聚合成一份可读、可检索、可渲染成 PNG 卡片的私人参谋视图。

全部只读本机数据，零云端同步。
"""

from __future__ import annotations

import re
import time


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def _name_matches(candidate: str, query: str) -> bool:
    c = _norm(candidate)
    q = _norm(query)
    if not c or not q:
        return False
    return q == c or q in c or c in q


def _load_facts_items(facts_book) -> list[dict]:
    if facts_book is None:
        return []
    if hasattr(facts_book, "list"):
        try:
            return list(facts_book.list() or [])
        except TypeError:
            try:
                return list(facts_book.list(limit=500) or [])
            except Exception:
                return []
        except Exception:
            return []
    if hasattr(facts_book, "_load"):
        try:
            return list((facts_book._load() or {}).get("items") or [])
        except Exception:
            return []
    return []


def _load_followup_items(followup_book) -> list[dict]:
    if followup_book is None:
        return []
    if hasattr(followup_book, "list"):
        try:
            return list(followup_book.list() or [])
        except Exception:
            pass
    if hasattr(followup_book, "_load"):
        try:
            data = followup_book._load()
            if isinstance(data, dict):
                return list(data.get("items") or [])
            if isinstance(data, list):
                return list(data)
        except Exception:
            pass
    return []


def _fmt_day(ts: float) -> str:
    if not ts:
        return ""
    try:
        return time.strftime("%m-%d", time.localtime(float(ts)))
    except Exception:
        return ""


def build_person_card(
    person: str,
    *,
    facts=None,
    followups=None,
    brain=None,
    semantic=None,
    profiles=None,
    chat_key: str = "",
    now: float | None = None,
) -> dict:
    """为指定联系人生成完整的私人记忆卡片。"""
    target_name = str(person or "").strip()
    now_ts = float(now if now is not None else time.time())
    if not target_name:
        return {"person": "", "facts": [], "changes": [], "they_promised": [], "i_promised": [], "recent_topics": [], "profile_note": "", "whisper": ""}

    # 1. 结构化事实 + 变更历史（如 居住地：上海 → 杭州）
    person_facts = []
    fact_changes = []
    for item in _load_facts_items(facts):
        subj = str(item.get("subject") or "")
        if not _name_matches(subj, target_name):
            continue
        pred = str(item.get("predicate") or "").strip()
        obj = str(item.get("object") or "").strip()
        if not pred or not obj:
            continue
        hist = list(item.get("history") or [])
        person_facts.append({
            "predicate": pred,
            "object": obj,
            "updated_at": float(item.get("updated_at") or item.get("created_at") or 0),
            "history": hist,
        })
        if hist:
            prev = hist[-1]
            prev_val = str(prev.get("object") if isinstance(prev, dict) else prev).strip()
            if prev_val and prev_val != obj:
                fact_changes.append(f"{pred}：{prev_val} → {obj}")

    # 2. 承诺账本（谁欠谁什么事）
    they_promised = []
    i_promised = []
    for item in _load_followup_items(followups):
        if item.get("done") or item.get("asked") or item.get("status") == "done":
            continue
        sender = str(item.get("sender") or item.get("who") or "")
        topic = str(item.get("topic") or item.get("text") or "").strip()
        item_chat = str(item.get("chat_key") or item.get("key") or "")
        matched = _name_matches(sender, target_name) or _name_matches(topic, target_name)
        if not matched and chat_key and item_chat == chat_key:
            matched = True
        if not matched or not topic:
            continue
        due_at = float(item.get("due_at") or item.get("due") or item.get("day") or 0)
        overdue = bool(due_at and due_at < now_ts)
        entry = {
            "topic": topic[:80],
            "due": _fmt_day(due_at),
            "due_at": due_at,
            "overdue": overdue,
            "owner": str(item.get("owner") or "other"),
        }
        if entry["owner"] in ("bot", "me", "self", "我"):
            i_promised.append(entry)
        else:
            they_promised.append(entry)

    # 3. 近期上下文与语义记忆线索
    recent_topics = []
    seen = set()
    if semantic is not None and hasattr(semantic, "search"):
        try:
            for hit in semantic.search(target_name, chat_key=chat_key or None, limit=5) or []:
                txt = str(hit.get("text") or "").strip()
                if txt and txt not in seen:
                    seen.add(txt)
                    recent_topics.append({
                        "text": txt[:120],
                        "day": _fmt_day(hit.get("ts") or 0),
                        "source": "semantic",
                    })
        except Exception:
            pass
    if brain is not None and hasattr(brain, "search"):
        try:
            for hit in brain.search(target_name, chat_key=chat_key or None, limit=5) or []:
                txt = str(hit.get("text") or hit.get("content") or "").strip()
                if txt and txt not in seen:
                    seen.add(txt)
                    recent_topics.append({
                        "text": txt[:120],
                        "day": _fmt_day(hit.get("ts") or hit.get("created_at") or 0),
                        "source": "brain",
                    })
        except Exception:
            pass

    # 4. 画像摘要
    profile_note = ""
    if profiles is not None:
        try:
            if hasattr(profiles, "get"):
                raw_p = profiles.get(target_name)
                if isinstance(raw_p, dict):
                    profile_note = str(raw_p.get("summary") or raw_p.get("note") or "").strip()[:200]
                elif isinstance(raw_p, str):
                    profile_note = raw_p.strip()[:200]
        except Exception:
            pass

    card = {
        "person": target_name,
        "facts": person_facts[:12],
        "changes": fact_changes[:5],
        "they_promised": they_promised[:6],
        "i_promised": i_promised[:6],
        "recent_topics": recent_topics[:6],
        "profile_note": profile_note,
    }
    card["whisper"] = render_whisper(card)
    return card


def render_whisper(card: dict) -> str:
    """提炼 1–2 句「聊前小纸条」，只报高价值提醒（承诺 + 近期变更 + 禁忌/喜好）。"""
    person = str(card.get("person") or "").strip()
    if not person:
        return ""
    notes = []
    for c in (card.get("i_promised") or [])[:1]:
        due = f"（{c['due']}{'已到期' if c.get('overdue') else ''}）" if c.get("due") else ""
        notes.append(f"你答应过{due}：{c['topic']}")
    for c in (card.get("they_promised") or [])[:1]:
        due = f"（{c['due']}{'已到期' if c.get('overdue') else ''}）" if c.get("due") else ""
        notes.append(f"TA 答应过{due}：{c['topic']}")
    for ch in (card.get("changes") or [])[:1]:
        notes.append(f"近期变更：{ch}")
    important_preds = {"忌口", "过敏", "生日", "居住地", "职业"}
    key_facts = [
        f"{f['predicate']}{f['object']}"
        for f in (card.get("facts") or [])
        if f.get("predicate") in important_preds
    ][:2]
    if key_facts:
        notes.append("记住：" + "、".join(key_facts))
    if not notes:
        if card.get("recent_topics"):
            return f"【{person} · 聊前提示】最近聊过：{card['recent_topics'][0]['text'][:60]}"
        return ""
    return f"【{person} · 聊前小纸条】" + "；".join(notes) + "。"


def render_person_text(card: dict) -> str:
    """把人物卡片渲染成清爽可读的微信纯文本。"""
    person = card.get("person") or "未知联系人"
    lines = [f"📇 人物记忆卡片 · {person}"]
    if card.get("whisper"):
        lines.append(card["whisper"])
    if card.get("facts"):
        lines.append("【已知信息】" + " / ".join(f"{f['predicate']}：{f['object']}" for f in card["facts"][:6]))
    if card.get("changes"):
        lines.append("【近期变更】" + "；".join(card["changes"][:3]))
    if card.get("i_promised"):
        lines.append("【我答应的】" + "；".join(f"{c['topic']}({c['due'] or '待定'})" for c in card["i_promised"][:3]))
    if card.get("they_promised"):
        lines.append("【TA 答应的】" + "；".join(f"{c['topic']}({c['due'] or '待定'})" for c in card["they_promised"][:3]))
    if card.get("recent_topics"):
        lines.append("【最近线索】" + card["recent_topics"][0]["text"][:80])
    if len(lines) == 1:
        lines.append("本地记忆库里还没有关于 TA 的结构化记录。")
    return "\n".join(lines)


def render_person_digest_sections(card: dict) -> list[dict]:
    """转换成 cardrender.render_digest_card() 所需的分组结构。"""
    sections = []
    if card.get("facts"):
        sections.append({
            "heading": "关键信息",
            "items": [f"{f['predicate']}：{f['object']}" for f in card["facts"][:5]],
        })
    if card.get("changes"):
        sections.append({"heading": "近期变更", "items": list(card["changes"][:3])})
    promises = []
    for c in card.get("i_promised") or []:
        promises.append(f"[我承诺] {c['topic']}" + (f"（{c['due']}）" if c.get("due") else ""))
    for c in card.get("they_promised") or []:
        promises.append(f"[TA承诺] {c['topic']}" + (f"（{c['due']}）" if c.get("due") else ""))
    if promises:
        sections.append({"heading": "承诺账本", "items": promises[:4]})
    if card.get("recent_topics"):
        sections.append({
            "heading": "近期上下文",
            "items": [t["text"][:64] for t in card["recent_topics"][:3]],
        })
    if not sections:
        sections.append({"heading": "状态", "items": ["暂未记录该联系人的结构化记忆"]})
    return sections


def list_people(*, facts=None, followups=None, limit: int = 30) -> list[dict]:
    """按信息丰度（事实数 + 未完成承诺数）列出本地知识图谱中的人物列表。"""
    stats: dict[str, dict] = {}

    def _slot(name: str) -> dict:
        key = str(name or "").strip()
        if key not in stats:
            stats[key] = {"person": key, "facts_count": 0, "changes_count": 0, "commitments_count": 0}
        return stats[key]

    for item in _load_facts_items(facts):
        subj = str(item.get("subject") or "").strip()
        if not subj:
            continue
        s = _slot(subj)
        s["facts_count"] += 1
        if item.get("history"):
            s["changes_count"] += 1

    for item in _load_followup_items(followups):
        if item.get("done") or item.get("asked") or item.get("status") == "done":
            continue
        who = str(item.get("sender") or item.get("who") or "").strip()
        if not who:
            continue
        _slot(who)["commitments_count"] += 1

    ranked = sorted(
        stats.values(),
        key=lambda x: (x["commitments_count"] * 3 + x["facts_count"] + x["changes_count"] * 2, x["person"]),
        reverse=True,
    )
    return ranked[:max(1, int(limit or 30))]


_CMD_CRM = re.compile(r"^(?:查人|人物卡片|人物档案|聊前提示|小纸条)\s+(.{1,30})$")
_CMD_CRM_LIST = re.compile(r"^(?:人物列表|关系图谱|承诺账本)[?？]?$")


def parse_admin_command(text: str) -> dict | None:
    body = str(text or "").strip()
    if not body or len(body) > 50:
        return None
    if _CMD_CRM_LIST.match(body):
        return {"action": "list"}
    m = _CMD_CRM.match(body)
    if m:
        name = m.group(1).strip(" @:：")
        if name:
            want_card = body.startswith("人物卡片")
            return {"action": "card", "person": name, "as_image": want_card}
    return None
