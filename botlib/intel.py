"""每日主动情报海报卡片（Proactive Daily Intelligence Poster）。

把分散在待办承诺（FollowUpBook）、影子副驾草稿（CopilotBook）、结构化事实变更
（FactBook）、高价值链接（links）与重要消息雷达（radar / Brain）里的高信号信息，
浓缩成 3 组零废话的情报清单，并直接通过 botlib.cardrender 渲染成手机端易读的 PNG 海报卡片。
"""

from __future__ import annotations

import re
import time
from urllib.parse import urlparse

from . import cardrender as cardrender_mod
from . import links as links_mod
from . import radar as radar_mod

_WS = re.compile(r"\s+")
_URL_RE = re.compile(r"https?://\S+", re.I)


def _clean_text(text: str, limit: int = 44) -> str:
    body = _WS.sub(" ", str(text or "")).strip()
    if len(body) <= limit:
        return body
    return body[: max(1, limit - 1)].rstrip("，,、；;：: ") + "…"


def _short_url(url: str, limit: int = 38) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        host = (parsed.netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        path = (parsed.path or "").rstrip("/")
        display = f"{host}{path}" if host else raw
    except ValueError:
        display = raw
    if len(display) <= limit:
        return display
    return display[: max(1, limit - 1)] + "…"


def _collect_followups_and_copilot(followups, copilot, now_ts: float) -> tuple[list[str], dict]:
    local = time.localtime(now_ts)
    today_start = time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1
    ))
    today_end = today_start + 86400

    raw_items = []
    if followups is not None:
        if hasattr(followups, "list"):
            try:
                raw_items = list(followups.list(status="open", limit=30) or [])
            except TypeError:
                raw_items = [
                    x for x in (followups.list() or [])
                    if isinstance(x, dict) and x.get("status", "open") == "open"
                ]
        elif isinstance(followups, (list, tuple)):
            raw_items = [
                x for x in followups
                if isinstance(x, dict) and x.get("status", "open") == "open"
            ]

    def _sort_key(item: dict):
        day = float(item.get("day") or 0)
        if day and day < today_start:
            bucket = 0  # 已逾期最优先
        elif day and day < today_end:
            bucket = 1  # 今日到期
        elif day:
            bucket = 2  # 未来日程
        else:
            bucket = 3
        return (bucket, day or float("inf"), float(item.get("created_at") or 0))

    raw_items.sort(key=_sort_key)

    overdue = 0
    due_today = 0
    for item in raw_items:
        day = float(item.get("day") or 0)
        if day and day < today_start:
            overdue += 1
        elif day and day < today_end:
            due_today += 1

    lines: list[str] = []
    for item in raw_items[:4]:
        day = float(item.get("day") or 0)
        if day and day < today_start:
            tag = "【已逾期】"
        elif day and day < today_end:
            tag = "【今日】"
        elif day:
            tag = f"【{time.strftime('%m-%d', time.localtime(day))}】"
        else:
            tag = ""
        who = str(item.get("assignee") or item.get("sender") or "").strip()
        topic = _clean_text(item.get("topic") or "", limit=34)
        if not topic:
            continue
        prefix = f"{tag}{who}：" if who else tag
        lines.append(f"{prefix}{topic}")

    pending_copilot = 0
    if copilot is not None:
        if hasattr(copilot, "list"):
            try:
                drafts = copilot.list(status="pending", limit=50) or []
            except TypeError:
                drafts = [
                    x for x in (copilot.list() or [])
                    if isinstance(x, dict) and x.get("status") == "pending"
                ]
            pending_copilot = len(drafts)
        elif isinstance(copilot, (list, tuple)):
            pending_copilot = sum(
                1 for x in copilot if isinstance(x, dict) and x.get("status", "pending") == "pending"
            )
        elif isinstance(copilot, int):
            pending_copilot = max(0, copilot)

    if pending_copilot > 0:
        lines.append(f"影子副驾待审批草稿：{pending_copilot} 条（回复「草稿」处理）")

    stats = {
        "open_followups": len(raw_items),
        "overdue_followups": overdue,
        "due_today_followups": due_today,
        "pending_copilot": pending_copilot,
    }
    return lines, stats


def _collect_fact_changes(facts) -> tuple[list[str], int]:
    if facts is None:
        return [], 0
    if hasattr(facts, "list"):
        try:
            items = list(facts.list(limit=200) or [])
        except TypeError:
            items = list(facts.list() or [])
    elif isinstance(facts, (list, tuple)):
        items = [x for x in facts if isinstance(x, dict)]
    else:
        items = []

    changed = []
    for item in items:
        if not isinstance(item, dict):
            continue
        hist = item.get("history") or []
        if not isinstance(hist, list) or not hist:
            continue
        prev = str((hist[-1] if isinstance(hist[-1], dict) else {}).get("object") or "").strip()
        curr = str(item.get("object") or "").strip()
        if not prev or not curr or prev == curr:
            continue
        changed.append((item, prev, curr))

    changed.sort(key=lambda row: float(row[0].get("updated_at") or 0), reverse=True)

    lines: list[str] = []
    for item, prev, curr in changed[:3]:
        subject = _clean_text(item.get("subject") or "联系人", limit=12)
        predicate = _clean_text(item.get("predicate") or "事实", limit=10)
        lines.append(f"{subject} · {predicate}：{prev} → {curr}")
    return lines, len(changed)


def _collect_links_and_clues(brain, links, radar, now_ts: float) -> tuple[list[str], int, int]:
    link_rows = []
    if isinstance(links, (list, tuple)):
        link_rows = [x for x in links if isinstance(x, dict)]
    elif links is not None and hasattr(links, "collect") and brain is not None:
        try:
            link_rows = list(links.collect(brain, days=7, limit=10, now=now_ts) or [])
        except Exception:
            link_rows = []
    elif brain is not None and hasattr(brain, "events_since"):
        try:
            link_rows = list(links_mod.collect(brain, days=7, limit=10, now=now_ts) or [])
        except Exception:
            link_rows = []

    radar_rows = []
    if isinstance(radar, (list, tuple)):
        radar_rows = [x for x in radar if isinstance(x, dict)]
    elif radar is not None and hasattr(radar, "collect") and brain is not None:
        try:
            radar_rows = list(
                radar.collect(brain, since=now_ts - 48 * 3600, until=now_ts, min_score=4, limit=10)
                or []
            )
        except Exception:
            radar_rows = []
    elif brain is not None and hasattr(brain, "events_since"):
        try:
            collected = list(
                radar_mod.collect(brain, since=now_ts - 48 * 3600, until=now_ts, min_score=4, limit=10)
                or []
            )
            if radar is not None and hasattr(radar, "unseen"):
                unseen = radar.unseen(collected)
                radar_rows = unseen if unseen else collected
            else:
                radar_rows = collected
        except Exception:
            radar_rows = []

    lines: list[str] = []
    seen_urls: set[str] = set()
    seen_texts: set[str] = set()

    # 若同时有链接和雷达线索，优先取最多 2 条链接 + 补足高分雷达线索到 3 条；否则最多取 3 条链接。
    link_quota = 2 if radar_rows else 3
    for row in link_rows:
        if len(lines) >= link_quota:
            break
        url = str(row.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        short = _short_url(url, limit=34)
        senders = row.get("senders") or []
        sender = str(senders[0] if isinstance(senders, list) and senders else row.get("sender") or "").strip()
        sample = _URL_RE.sub("", str(row.get("sample") or "")).strip(" ：:，,。")
        snippet = _clean_text(sample, limit=24)
        if sender and snippet:
            line = f"{sender} 分享「{snippet}」({short})"
        elif snippet:
            line = f"「{snippet}」({short})"
        elif sender:
            line = f"{sender} 分享链接：{short}"
        else:
            line = f"链接：{short}"
        lines.append(line)

    for row in radar_rows:
        if len(lines) >= 3:
            break
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        # 避免与已选链接重复
        if any(u in text for u in seen_urls):
            continue
        norm = _WS.sub("", text)[:40]
        if norm in seen_texts:
            continue
        seen_texts.add(norm)
        sender = str(row.get("sender") or "某人").strip()
        chat_name = str(row.get("chat_name") or "").strip()
        reasons = [str(r) for r in (row.get("reasons") or []) if str(r).strip()][:2]
        snippet = _clean_text(text, limit=34)
        head = f"{chat_name}·{sender}" if chat_name and chat_name != sender else sender
        flag = f"（{'/'.join(reasons)}）" if reasons else ""
        lines.append(f"{head}：{snippet}{flag}")

    return lines[:3], len(link_rows), len(radar_rows)


def build_daily_intel(
    *,
    brain=None,
    followups=None,
    facts=None,
    radar=None,
    links=None,
    copilot=None,
    now: float | None = None,
) -> dict:
    """聚合个人高信号情报，生成 3 组零废话结构化简报，供文字发送或卡片图渲染。"""
    now_ts = time.time() if now is None else float(now)
    date_str = time.strftime("%Y-%m-%d", time.localtime(now_ts))
    title = f"今日个人情报海报 · {date_str}"

    todo_items, todo_stats = _collect_followups_and_copilot(followups, copilot, now_ts)
    fact_items, fact_changes = _collect_fact_changes(facts)
    clue_items, links_count, radar_count = _collect_links_and_clues(brain, links, radar, now_ts)

    sections = [
        {"heading": "高优待办与承诺", "items": todo_items},
        {"heading": "近期关键事实变更", "items": fact_items},
        {"heading": "值得回看的高价值链接与线索", "items": clue_items},
    ]

    total_items = sum(len(sec["items"]) for sec in sections)
    stats = {
        "date": date_str,
        **todo_stats,
        "fact_changes": fact_changes,
        "links": links_count,
        "radar": radar_count,
        "total_items": total_items,
    }

    sub_parts = []
    if stats["open_followups"]:
        sub_parts.append(f"待办 {stats['open_followups']} 项")
    if stats["pending_copilot"]:
        sub_parts.append(f"待批草稿 {stats['pending_copilot']} 条")
    if fact_changes:
        sub_parts.append(f"事实变更 {fact_changes} 项")
    if clue_items:
        sub_parts.append(f"高价值线索 {len(clue_items)} 条")
    subtitle = " · ".join(sub_parts) if sub_parts else "今日暂无新增高优待办与关键变更"

    text_lines = [title, subtitle]
    for sec in sections:
        if not sec["items"]:
            continue
        text_lines.append("")
        text_lines.append(f"【{sec['heading']}】")
        for row in sec["items"]:
            text_lines.append(f"- {row}")

    return {
        "title": title,
        "subtitle": subtitle,
        "sections": sections,
        "summary_text": "\n".join(text_lines),
        "stats": stats,
    }


def render_intel_card(intel_data: dict, theme: str = "dark") -> bytes | None:
    """将 build_daily_intel 的结果渲染为高清 PNG 海报卡片（失败或无内容时返回 None）。"""
    if not isinstance(intel_data, dict):
        return None
    title = str(intel_data.get("title") or "今日个人情报海报").strip()
    subtitle = str(intel_data.get("subtitle") or "").strip()
    sections = intel_data.get("sections") or []
    return cardrender_mod.render_digest_card(
        title=title,
        subtitle=subtitle,
        sections=sections,
        footer="WeChat Bot · 每日个人情报海报",
        theme=theme,
    )
