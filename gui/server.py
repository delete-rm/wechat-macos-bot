"""本地管理界面：stdlib HTTP 服务 + 单页前端。

只监听 127.0.0.1。写操作校验 Host/Origin，避免浏览器里的其他页面跨站改配置。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 同一台机器上常常同时挂着几个旧 GUI 进程，光看端口或版本号分不出
# 「哪个是改完代码后新起的」。桌面 App 用启动时间 + 构建指纹来挑：
# 指纹只随代码内容变，不会因为一次无关的文件重写就作废所有旧进程。
PROCESS_STARTED_AT = time.time()


def build_fingerprint():
    """server.py 与前端资源的 sha256 摘要。

    读盘失败时返回空串，调用方会把它当成「无法证明是当前代码」。
    """
    digest = hashlib.sha256()
    for relative in ("gui/server.py", "gui/app.css", "gui/shell.js", "gui/index.html"):
        try:
            with open(os.path.join(ROOT, relative), "rb") as handle:
                digest.update(handle.read())
        except OSError:
            return ""
        digest.update(b"\0")
    return digest.hexdigest()[:16]


BUILD_FINGERPRINT = build_fingerprint()
# sherpa-onnx 装在项目内 vendor/python（和 bot.py 一样），GUI 里试听/注册
# 声纹也要用它。不加这一步，界面会报 "No module named 'sherpa_onnx'"。
_VENDOR_PY = os.path.join(ROOT, "vendor", "python")
if os.path.isdir(_VENDOR_PY) and _VENDOR_PY not in sys.path:
    sys.path.insert(0, _VENDOR_PY)

from botlib import config as config_mod  # noqa: E402
from botlib import console_io  # noqa: E402
from botlib import control as control_mod  # noqa: E402
from botlib import logpath as logpath_mod  # noqa: E402
from botlib import instance as instance_mod  # noqa: E402
from botlib import netutil  # noqa: E402
from botlib import pythonenv  # noqa: E402
from botlib import supervisor as supervisor_mod  # noqa: E402
from botlib import version as version_mod  # noqa: E402
from gui import updates as updates_mod  # noqa: E402
from botlib import transcript as transcript_mod  # noqa: E402
from botlib import prompts as prompts_mod  # noqa: E402
from botlib import profile as profile_mod  # noqa: E402
from botlib import names as names_mod  # noqa: E402
from botlib import contacts as contacts_mod  # noqa: E402
from botlib import media as media_mod  # noqa: E402
from botlib import docread as docread_mod  # noqa: E402
from botlib import trace as trace_mod  # noqa: E402
from botlib import brain as brain_mod  # noqa: E402
from botlib import digest as digest_mod  # noqa: E402
from botlib import decisions as decisions_mod  # noqa: E402
from botlib import backup as backup_mod  # noqa: E402
from botlib import doctor as doctor_mod  # noqa: E402
from botlib import followup as followup_mod  # noqa: E402
from botlib import insight as insight_mod  # noqa: E402
from botlib import facts as facts_mod  # noqa: E402
from botlib import journal as journal_mod  # noqa: E402
from botlib import kb as kb_mod  # noqa: E402
from botlib import guide as guide_mod  # noqa: E402
from botlib import slang as slang_mod  # noqa: E402
from botlib import ics as ics_mod  # noqa: E402
from botlib import pollbook as pollbook_mod  # noqa: E402
from botlib import roster as roster_mod  # noqa: E402
from botlib import agenda as agenda_mod  # noqa: E402
from botlib import bulletin as bulletin_mod  # noqa: E402
from botlib import notice as notice_mod  # noqa: E402
from botlib import usage as usage_mod  # noqa: E402
from botlib import faq as faq_mod  # noqa: E402
from botlib import commands as commands_mod  # noqa: E402
from botlib import morning as morning_mod  # noqa: E402
from botlib import minutes as minutes_mod  # noqa: E402
from botlib import polls as polls_mod  # noqa: E402
from botlib import replay as replay_mod  # noqa: E402
from botlib import selftest as selftest_mod  # noqa: E402
from botlib import why as why_mod  # noqa: E402
from botlib import groupweekly as groupweekly_mod  # noqa: E402
from botlib import health as health_mod  # noqa: E402
from botlib import notify as notify_mod  # noqa: E402
from botlib import radar as radar_mod  # noqa: E402
from botlib import tasks as tasks_mod  # noqa: E402
from botlib.memory import MemoryStore  # noqa: E402
from botlib.schedule import ScheduleBook, ScheduleError  # noqa: E402
from botlib.transport import OneBotTransport  # noqa: E402
from gui import deploy, probe, schema  # noqa: E402

# Windows 控制台默认 cp936：日志里带中文/emoji 时会直接抛编码异常。
console_io.utf8_stdio()

# 和 bot.py / botctl / supervisor 用同一条规则：WXBOT_CONFIG 可以指向另一份
# 配置（隔离实例、双开、把配置放在备份盘）。写死 bot_config.json 时，界面
# 会显示一份配置、改的却是另一份，而 bot 根本读不到。
CONFIG_PATH = os.environ.get("WXBOT_CONFIG") or os.path.join(ROOT, "bot_config.json")
INDEX_PATH = os.path.join(HERE, "index.html")
APP_CSS_PATH = os.path.join(HERE, "app.css")
APP_JS_PATH = os.path.join(HERE, "shell.js")
# bot.py 自己写 ROOT/bot.log（谁启动它都一样）。面板读这个文件才不会因为
# 「用 nohup 起的」还是「用界面起的」而显示不同的内容。
# 界面启动 bot 时把 stdout 收到这里，避免和 bot.log 里的同一批日志重复。
MAX_LOG_BYTES = 200_000
# 对话台账超过这个大小就不再往下读，避免界面卡住。
MAX_TRANSCRIPT_BYTES = 400_000
# 面板一次最多展示的提醒与媒体文件数。超出时让用户到文件系统清理，
# 不把整份历史塞进 HTTP 响应。
MAX_SCHEDULE_ITEMS = 100
MAX_MEDIA_FILES = 200
MAX_FOLLOWUP_ITEMS = 200

_write_lock = threading.Lock()
IS_WINDOWS = sys.platform.startswith("win")


def state_dir():
    # 和 bot 用同一个函数：双开时界面的台账必须跟着自己的实例目录走，
    # 否则会读到另一个实例的对话和记忆。
    return instance_mod.state_dir(read_config())


def brain():
    """档案库跟随实例目录，双开时各查各的，不会互相串。"""
    return brain_mod.Brain(state_dir())


def followups():
    return followup_mod.FollowUpBook(os.path.join(state_dir(), "followups.json"))


def read_followups(limit=60):
    """话题跟进面板：待办清单 + 状态统计 + 到期的有哪些。"""
    book = followups()
    items = book.list(limit=limit)
    for item in items:
        item["day_label"] = followup_mod.day_label(item.get("day") or 0)
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    return {
        "ok": True,
        "enabled": bool(cfg.get("followup_enabled")),
        "stats": book.stats(),
        "items": items,
        "due": [
            {**item, "day_label": followup_mod.day_label(item.get("day") or 0)}
            for item in book.due(grace_days=cfg.get("followup_grace_days", 2))
        ][:10],
    }


def watches():
    return insight_mod.WatchBook(os.path.join(state_dir(), "watches.json"))


def facts():
    return facts_mod.FactBook(os.path.join(state_dir(), "facts.json"))


def read_facts(subject=""):
    book = facts()
    items = book.list(subject=subject, limit=300)
    for item in items:
        item["updated_label"] = (
            time.strftime("%m-%d %H:%M", time.localtime(float(item["updated_at"])))
            if item.get("updated_at") else ""
        )
    return {"ok": True, "items": items, "stats": book.stats()}


def build_morning_preview(use_model=False, now=None):
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    data = morning_mod.collect(
        brain(), now=now, start_hour=cfg.get("morning_start_hour", 23)
    )
    raw = str(cfg.get("morning_chats") or "").strip()
    if raw:
        allowed = set()
        for target, is_group in notify_mod.target_list(raw)[0]:
            allowed.add(("group:" if is_group else "user:") + target)
        data["chats"] = [b for b in data["chats"] if b.get("key") in allowed]
        data["total"] = sum(b["count"] for b in data["chats"])
        data["important"] = [
            item for item in data["important"] if item.get("chat_key") in allowed
        ]
    summary = ""
    if use_model and data.get("total"):
        from botlib import llm

        summary = llm.complete(
            cfg=dict(cfg, max_tokens=max(500, int(cfg.get("max_tokens") or 400))),
            messages=[
                {"role": "system", "content": "你是一个记事准确、说话干脆的助理。只写事实。"},
                {"role": "user", "content": morning_mod.build_prompt(data)},
            ],
            timeout=90,
        )
    return {
        "ok": True,
        "text": morning_mod.render(data, summary, now=now),
        "used_model": bool(summary),
        "chats": len(data.get("chats") or []),
        "count": data.get("total") or 0,
        "important": data.get("important") or [],
    }


def read_radar(hours=24):
    """最近 N 小时的高分消息，给界面「重要消息」面板。"""
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    now = time.time()
    items = radar_mod.collect(
        brain(),
        since=now - max(1, min(168, int(hours or 24))) * 3600,
        min_score=cfg.get("radar_min_score", 4),
        limit=60,
    )
    return {
        "ok": True,
        "hours": hours,
        "items": items,
        "enabled": bool(cfg.get("radar_enabled")),
        "target": cfg.get("radar_target") or cfg.get("admin_target") or "",
    }


def read_inbox(hours=48):
    from botlib import inbox as inbox_mod

    items = inbox_mod.pending(brain(), max_age_hours=hours)
    return {"ok": True, "hours": hours, "items": items}


def read_graph(chat_key, days=14):
    from botlib import graph as graph_mod

    if not chat_key:
        return {"ok": False, "error": "先选一个会话"}
    data = graph_mod.build(brain(), chat_key=chat_key, days=days)
    data["ok"] = True
    data["chat_key"] = chat_key
    return data


def export_chat(chat_key, *, days=7, limit=500, redact=True, fmt="md"):
    from botlib import export as export_mod

    since = time.time() - max(1, min(365, int(days or 7))) * 86400
    items = brain().events_since(
        since, chat_key=chat_key, limit=max(1, min(2000, int(limit or 500))),
        max_chars=2000,
    )
    title = "聊天记录"
    if items:
        title = str(items[0].get("chat_name") or chat_key or "聊天记录")
        if redact:
            title = "聊天记录"
    if fmt == "json":
        return {
            "ok": True,
            "format": "json",
            "count": len(items),
            "data": export_mod.to_json(items, redact=redact),
        }
    return {
        "ok": True,
        "format": "md",
        "count": len(items),
        "text": export_mod.to_markdown(items, title=title, redact=redact),
    }


def read_threads(chat_key, hours=6):
    from botlib import threads as threads_mod

    if not chat_key:
        return {"ok": False, "error": "先选一个会话"}
    topics = threads_mod.build(brain(), chat_key=chat_key, hours=hours)
    return {"ok": True, "items": topics, "hours": hours, "chat_key": chat_key}


def read_links(days=30, chat_key=""):
    from botlib import links as links_mod

    items = links_mod.collect(brain(), days=days, chat_key=chat_key)
    return {"ok": True, "items": items, "days": days}


def read_decisions(days=90, chat_key="", keyword=""):
    if keyword:
        items = decisions_mod.relevant(
            brain(), keyword, chat_key=chat_key, days=days, limit=30
        )
    else:
        items = decisions_mod.collect(
            brain(), chat_key=chat_key, days=days, limit=40
        )
    return {
        "ok": True,
        "items": items,
        "days": days,
        "confirmed": sum(1 for item in items if item.get("confirmed")),
        "conflicts": decisions_mod.conflicts(
            brain(), chat_key=chat_key, days=days, limit=10
        ),
    }


def faq_state():
    return faq_mod.FAQState(os.path.join(state_dir(), "faq_state.json"))


def read_faq(days=180, chat_key=""):
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    items = faq_mod.collect(
        brain(),
        chat_key=chat_key,
        days=days,
        min_asks=cfg.get("faq_min_asks", 3),
    )
    state = faq_state().view()
    for item in items:
        item["blocked"] = item["key"] in state["blocked"]
        item["pinned"] = state["pinned"].get(item["key"], "")
    return {
        "ok": True,
        "items": items,
        "enabled": bool(cfg.get("faq_enabled")),
        "min_asks": cfg.get("faq_min_asks", 3),
        "ready": sum(1 for item in items if item["ready"] and not item["blocked"]),
    }


def read_polls(chat_key="", days=7):
    items = polls_mod.collect(brain(), chat_key=chat_key, days=days, limit=10)
    return {"ok": True, "items": items, "days": days}


def build_minutes(chat_key, hours=3, use_model=False):
    if not chat_key:
        return {"ok": False, "error": "先选一个会话"}
    data = minutes_mod.build(brain(), chat_key=chat_key, hours=hours)
    summary = ""
    if use_model and data["stats"]["messages"]:
        cfg = config_mod.normalize(read_config(), base_dir=ROOT)
        try:
            from botlib import llm as llm_mod

            summary = llm_mod.complete(
                cfg=dict(cfg, max_tokens=max(300, int(cfg.get("max_tokens") or 400))),
                messages=[
                    {"role": "system", "content": "你只根据给定材料写纪要，不补充任何未出现的事实。"},
                    {"role": "user", "content": minutes_mod.build_prompt(data)},
                ],
                timeout=60,
            )
        except Exception as error:
            return {
                "ok": False,
                "error": f"模型不可用：{str(error)[:120]}",
                "data": data,
            }
    return {
        "ok": True,
        "hours": hours,
        "stats": data["stats"],
        "summary": summary,
        "decisions": data["decisions"],
        "promises": data["promises"],
        "questions": data["questions"],
        "text": minutes_mod.render(data, summary),
    }


def read_replay(chat_key="", hours=0):
    data = replay_mod.build(brain(), chat_key=chat_key, hours=hours)
    data["ok"] = True
    data["text"] = replay_mod.render(data)
    return data


def read_group_weekly(chat_key):
    if not chat_key:
        return {"ok": False, "error": "先选一个群"}
    data = groupweekly_mod.build(brain(), chat_key=chat_key)
    data["ok"] = True
    data["text"] = groupweekly_mod.render(data)
    return data


def read_guide(chat_key):
    if not chat_key:
        return {"ok": False, "error": "先选一个群"}
    result = guide_mod.build(brain(), knowledge(), chat_key=chat_key)
    return {"ok": True, **result}


def read_agenda(chat_key, days=7):
    if not chat_key:
        return {"ok": False, "error": "先选一个群"}
    result = agenda_mod.build(
        brain(), chat_key, days=max(1, min(60, int(days or 7)))
    )
    return {"ok": True, **result}


def read_bulletin(chat_key, days=7):
    if not chat_key:
        return {"ok": False, "error": "先选一个群"}
    result = bulletin_mod.build(
        decisions=decisions_mod,
        kb=knowledge(),
        notices=notice_mod.NoticeBook(os.path.join(state_dir(), "notices.json")),
        chat_key=chat_key,
        days=max(1, min(60, int(days or 7))),
    )
    return {"ok": True, **result}


def send_generated(chat_key, text, kind="weekly"):
    """把界面生成的周报 / 新人指南发到对应群。"""
    if not chat_key.startswith("group:"):
        return {"ok": False, "error": "只能发到群聊"}
    target = chat_key.split(":", 1)[1]
    body = str(text or "").strip()
    if not target or not body:
        return {"ok": False, "error": "内容为空"}
    outcome = test_send(target, body[:2000], True, False)
    if outcome.get("ok"):
        # 记进本地台账，和 bot 自己发的消息一样能在会话里看到。
        # source 用 live：这确实是发到微信里的真实消息，不是测试数据。
        try:
            transcript_mod.append(state_dir(), chat_key, {
                "role": "bot",
                "key": chat_key,
                "chat_type": "group",
                "chat_name": chat_key,
                "sender": "bot",
                "text": body[:2000],
                "state": outcome.get("state") or "",
                "ok": True,
                "detail": kind,
            })
        except Exception:
            pass
    return {"ok": bool(outcome.get("ok")), "detail": outcome.get("detail") or outcome.get("state")}


def read_health():
    raw = read_config()
    cfg = config_mod.normalize(raw, base_dir=ROOT)
    return health_mod.check(
        brain(), state_dir=state_dir(), ttl_days=cfg.get("brain_ttl_days", 180)
    )


def read_usage(days=14):
    """用量与花费：今日/本月汇总、按模型拆分、最近每日曲线。只读。"""
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    book = usage_mod.UsageBook(os.path.join(state_dir(), "usage.db"))
    breakers = []
    try:
        breaker_path = os.path.join(state_dir(), "llm_breaker.json")
        if os.path.exists(breaker_path):
            with open(breaker_path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            now = time.time()
            for row in payload.get("items") or []:
                if not isinstance(row, dict):
                    continue
                retry_in = float(row.get("retry_in") or 0) - (
                    now - float(payload.get("updated") or now)
                )
                breakers.append({
                    "api_base": str(row.get("api_base") or ""),
                    "model": str(row.get("model") or ""),
                    "fails": int(row.get("fails") or 0),
                    "open": retry_in > 0,
                    "retry_in": max(0.0, retry_in),
                    "last": str(row.get("last") or "")[:160],
                })
    except Exception:
        breakers = []
    try:
        start = usage_mod.day_start()
        today = book.summary(since=start, until=start + 86400)
        month = book.summary(since=start - 29 * 86400)
        total = book.summary()
        models = book.by_model(since=start - 29 * 86400)
        chats = book.by_chat(since=start - 29 * 86400)
        daily = book.daily(days=max(1, min(90, int(days or 14))))
    except Exception as error:
        return {"ok": False, "error": str(error)[:200]}
    budget = float(cfg.get("usage_daily_budget") or 0)
    chat_budget = float(cfg.get("usage_chat_daily_budget") or 0)
    # 花费按 chat_key 记；界面要能直接看到「项目群」而不是一串 @chatroom。
    names = {}
    try:
        for row in brain().chat_index(limit=400):
            if row.get("key"):
                names[str(row["key"])] = str(row.get("name") or "")
    except Exception:
        names = {}
    for row in chats:
        row["chat_name"] = names.get(str(row.get("chat_key") or ""), "")
    return {
        "ok": True,
        "today": today,
        "month": month,
        "total": total,
        "models": models,
        "chats": chats,
        "breakers": breakers,
        "daily": daily,
        "budget": budget,
        "chat_budget": chat_budget,
        "remaining": max(0.0, budget - today["cost"]) if budget > 0 else None,
        "priced": bool(
            float(cfg.get("usage_input_price") or 0)
            or float(cfg.get("usage_output_price") or 0)
            or cfg.get("usage_prices")
        ),
    }


def read_overview():
    """总览页的一次性聚合：本地只读，不调模型、不发消息。

    首页要同时显示链路、花费、档案规模和最近活跃会话。以前前端要并发
    打六个接口，桌面壳首次打开时会明显白屏；这里合成一个响应，
    任何一块出错都只降级成该块的空值，不影响其它块。
    """
    probed = probe.collect(read_config())
    components = probed.get("components") or {}
    health = probed.get("health") or {}

    usage = {}
    try:
        usage = read_usage(14)
    except Exception:
        usage = {"ok": False}

    brain = {}
    try:
        brain = brain_summary()
    except Exception:
        brain = {"ok": False, "stats": {}}

    chats = []
    try:
        chats = _chat_index()[:8]
    except Exception:
        chats = []

    inbound = components.get("bot", {}).get("inbound") or {}
    return {
        "ok": True,
        "ts": time.time(),
        "version": version_mod.read(),
        "platform": probed.get("platform") or ("windows" if IS_WINDOWS else "macos"),
        "components": components,
        "health": health,
        "usage": {
            "today_cost": (usage.get("today") or {}).get("cost", 0),
            "today_tokens": int((usage.get("today") or {}).get("prompt_tokens", 0))
            + int((usage.get("today") or {}).get("completion_tokens", 0)),
            "today_calls": (usage.get("today") or {}).get("calls", 0),
            "month_cost": (usage.get("month") or {}).get("cost", 0),
            "budget": usage.get("budget", 0),
            "remaining": usage.get("remaining"),
            "priced": usage.get("priced", False),
            "daily": (usage.get("daily") or [])[-14:],
            "failed": int((usage.get("today") or {}).get("failed", 0)),
            "avg_ms": (usage.get("today") or {}).get("avg_ms", 0),
            "models": (usage.get("models") or [])[:3],
        },
        "brain": {
            "total": (brain.get("stats") or {}).get("total", 0),
            "recalled": (brain.get("stats") or {}).get("recalled", 0),
            "images": (brain.get("stats") or {}).get("images", 0),
            "voices": (brain.get("stats") or {}).get("voices", 0),
            "bytes": (brain.get("stats") or {}).get("bytes", 0),
        },
        "chats": chats,
        "inbound": inbound,
    }


def usage_csv(days=90):
    """花费明细 CSV：按天 + 会话 + 模型聚合，不含聊天内容。"""
    book = usage_mod.UsageBook(os.path.join(state_dir(), "usage.db"))
    return usage_mod.csv_report(book, days=max(1, min(365, int(days or 90))))


def knowledge():
    return kb_mod.KnowledgeBase(os.path.join(state_dir(), "kb.json"))


def slangs():
    return slang_mod.SlangBook(os.path.join(state_dir(), "slang.json"))


def read_slang(chat_key=""):
    items = slangs().list(chat_key)
    for item in items:
        item["updated_label"] = (
            time.strftime("%m-%d %H:%M", time.localtime(item["updated_at"]))
            if item.get("updated_at") else ""
        )
    return {
        "ok": True,
        "items": items,
        "enabled": bool(
            config_mod.normalize(read_config(), base_dir=ROOT).get("slang_enabled", True)
        ),
    }


def read_live_poll(chat_key=""):
    """bot 自己发起的投票：当前票数。只读。"""
    try:
        book = pollbook_mod.PollBook(os.path.join(state_dir(), "pollbook.json"))
        poll = book.latest(chat_key) if chat_key else None
    except Exception as error:
        return {"ok": False, "error": str(error)[:200]}
    return {"ok": True, "poll": poll}


def read_live_roster(chat_key=""):
    """bot 自己发起的接龙：当前名单。只读。"""
    try:
        book = roster_mod.RosterBook(os.path.join(state_dir(), "roster.json"))
        roster = book.active(chat_key) if chat_key else None
    except Exception as error:
        return {"ok": False, "error": str(error)[:200]}
    return {"ok": True, "roster": roster}


def read_kb(chat_key=""):
    items = knowledge().list(chat_key)
    for item in items:
        item["updated_label"] = (
            time.strftime("%m-%d %H:%M", time.localtime(item["updated_at"]))
            if item.get("updated_at") else ""
        )
    return {
        "ok": True,
        "items": items,
        "enabled": bool(
            config_mod.normalize(read_config(), base_dir=ROOT).get("kb_enabled", True)
        ),
    }


def _doc_cache():
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    # 双开实例的文档缓存必须跟着自己的 state_dir，不能用配置文件里的仓库根目录，
    # 否则两个实例会共用一份正文缓存，清空时互相影响。
    directory = os.path.join(state_dir(), "doc_cache")
    return docread_mod.DocCache(directory)


def read_docs(limit=60):
    """文档缓存：机器人读过的文件清单。只读元信息，不回传正文。"""
    cache = _doc_cache()
    items = cache.list(limit=max(1, min(300, int(limit or 60))))
    for item in items:
        item["label"] = (
            time.strftime("%m-%d %H:%M", time.localtime(item["ts"]))
            if item.get("ts") else ""
        )
    return {
        "ok": True,
        "dir": cache.directory,
        "items": items,
        "enabled": bool(
            config_mod.normalize(read_config(), base_dir=ROOT).get("doc_understanding", True)
        ),
    }


def read_doc_text(key):
    """按 hash 取一份已解析的文档正文，供界面预览。"""
    item = _doc_cache().read(str(key or ""))
    if not item:
        return {"ok": False, "error": "这份文档缓存已经不在了"}
    return {"ok": True, **item}


def _trace():
    return trace_mod.Trace(os.path.join(state_dir(), "trace.jsonl"))


def read_trace(limit=40):
    """每轮上下文的构成与耗时。只含长度统计，不含聊天正文。"""
    book = _trace()
    rows = book.recent(limit=max(1, min(200, int(limit or 40))))
    for row in rows:
        row["label"] = (
            time.strftime("%m-%d %H:%M:%S", time.localtime(float(row.get("ts") or 0)))
            if row.get("ts") else ""
        )
    return {"ok": True, "items": rows, "summary": book.summary()}


def read_mute():
    book = commands_mod.MuteBook(os.path.join(state_dir(), "mute.json"))
    muted, remain = book.muted()
    return {"ok": True, "muted": muted, "remain": remain}


def read_watches():
    items = watches().list()
    for item in items:
        item["hit_label"] = (
            time.strftime("%m-%d %H:%M", time.localtime(float(item["last_hit"])))
            if item.get("last_hit") else ""
        )
    return {
        "ok": True,
        "enabled": bool(config_mod.normalize(read_config(), base_dir=ROOT).get("watch_enabled")),
        "items": items,
        "stats": {
            "total": len(items),
            "hits": sum(int(item.get("hits") or 0) for item in items),
        },
    }


def read_insights(days=7):
    """热词 + 活跃脉冲 + 会话排行。纯本地聚合，不调模型。"""
    days = max(1, min(30, int(days or 7)))
    store = brain()
    return {
        "ok": True,
        "days": days,
        "hotspots": insight_mod.hotspots(store, days=min(days, 7)),
        "pulse": insight_mod.pulse(store, days=days),
        "chats": insight_mod.timerange_stats(store, days=days),
    }


def read_person(name, use_model=False):
    """人物速查卡。默认只返回材料；点「用模型概括」才花 token。"""
    store = brain()
    card = store.profile_card(name)
    if not card:
        return {"ok": False, "error": "档案里没有这个人的原话"}
    card["ok"] = True
    if use_model and card.get("recent"):
        cfg = config_mod.normalize(read_config(), base_dir=ROOT)
        from botlib import llm

        try:
            card["summary"] = llm.complete(
                cfg=dict(cfg, max_tokens=min(500, int(cfg.get("max_tokens") or 400))),
                messages=[
                    {"role": "system", "content": "你是一个只依据材料说话的助理。"},
                    {"role": "user", "content": insight_mod.card_prompt(card)},
                ],
                timeout=60,
            )
        except Exception as error:
            card["summary_error"] = str(error)[:160]
    return card


def read_timeline(event_id):
    store = brain()
    rows = store.timeline(event_id)
    if not rows:
        return {"ok": False, "error": "这条档案不存在，或已经被清理"}
    return {"ok": True, "items": rows, "event": store.event(event_id)}


def read_timeline_window(chat_key="", center=0, before=12, after=12):
    """会话时间轴：围绕某条消息取一段连续对话，供回放滑块拖动。"""
    return brain().replay(
        chat_key=str(chat_key or ""),
        center=int(center or 0),
        before=before,
        after=after,
    )


def read_timeline_bounds(chat_key=""):
    """时间轴两端，给滑块 min/max。"""
    return brain().replay_bounds(chat_key=str(chat_key or ""))


def build_digest_preview(use_model=False):
    """生成今天的摘要预览。默认不调模型，界面点「用模型」才花 token。"""
    buckets = digest_mod.collect(brain(), chats=_digest_chat_filter())
    summary = ""
    if use_model and buckets:
        cfg = config_mod.normalize(read_config(), base_dir=ROOT)
        from botlib import llm

        summary = llm.complete(
            cfg=dict(cfg, max_tokens=max(400, int(cfg.get("max_tokens") or 400))),
            messages=[
                {"role": "system", "content": "你是一个做事干练的助理，只写事实，不写客套话。"},
                {"role": "user", "content": digest_mod.build_prompt(buckets)},
            ],
            timeout=90,
        )
    return {
        "ok": True,
        "text": digest_mod.render(buckets, summary),
        "used_model": bool(summary),
        "count": sum(bucket["count"] for bucket in buckets),
        "chats": len(buckets),
    }


def ask_followup_now(item_id):
    """从界面手动触发一次跟进：立刻生成并发送，不等轮询。"""
    book = followups()
    item = next((row for row in book.list(limit=MAX_FOLLOWUP_ITEMS) if row.get("id") == item_id), None)
    if not item:
        return {"ok": False, "error": "这条待办不存在"}
    key = str(item.get("chat_key") or "")
    target = key.split(":", 1)[1] if ":" in key else key
    if not target:
        return {"ok": False, "error": "待办没有可发送的会话"}
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    from botlib import llm

    try:
        raw = llm.complete(
            cfg=cfg,
            messages=[
                {"role": "system", "content": cfg.get("persona") or ""},
                {"role": "system", "content": followup_mod.build_prompt(item)},
            ],
            timeout=60,
        )
    except Exception as error:
        return {"ok": False, "error": f"生成失败：{str(error)[:120]}"}
    text = llm.flatten_reply(raw, limit=80)
    if not text:
        return {"ok": False, "error": "模型没给出可用内容"}
    outcome = OneBotTransport(cfg["onebot"], cfg["token"], timeout_seconds=15).send(
        target, text, confirm_seconds=0
    )
    if not outcome.ok:
        return {"ok": False, "error": outcome.detail or outcome.state, "state": outcome.state}
    book.mark(item_id, "asked")
    return {"ok": True, "text": text, "state": outcome.state, "followups": read_followups()}


def _digest_chat_filter():
    raw = str(read_config().get("digest_chats") or "").strip()
    if not raw:
        return None
    keys = set()
    for target, is_group in notify_mod.target_list(raw)[0]:
        keys.add(("group:" if is_group else "user:") + target)
    return keys or None


def stdout_path():
    # Resolve on every call: tests and the launcher both switch
    # WXBOT_STATE_DIR at runtime, so a module-level constant would leak output
    # into /tmp or into another profile.
    override = os.environ.get("WXBOT_STATE_DIR")
    if override:
        return os.path.join(override, "bot.out")
    if IS_WINDOWS:
        # Windows 没有 /tmp；用临时目录，别在仓库里留运行数据。
        return os.path.join(tempfile.gettempdir(), "wxbot.out")
    # 第二实例不能往 /tmp/bot.out 那份公共文件里写，否则两份实例日志混在一起。
    profile = instance_mod.profile_name()
    if profile:
        return os.path.join(tempfile.gettempdir(), "wxbot-%s.out" % profile)
    return "/tmp/bot.out"


# ---------------------------------------------------------------- 配置


def read_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        return {}


def write_config(raw):
    directory = os.path.dirname(os.path.abspath(CONFIG_PATH))
    os.makedirs(directory, mode=0o700, exist_ok=True)
    tmp = os.path.join(
        directory, f".{os.path.basename(CONFIG_PATH)}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    descriptor = None
    try:
        descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = None
            json.dump(raw, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, CONFIG_PATH)
        try:
            os.chmod(CONFIG_PATH, 0o600)
        except OSError:
            pass
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def mask(value):
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 8:
        return "\u2022" * len(text)
    return text[:4] + "\u2026" + text[-4:]


def config_view(health=None):
    raw = read_config()
    normalized = config_mod.normalize(raw, base_dir=ROOT)
    values = {}
    for field in schema.all_fields():
        key = field["key"]
        value = normalized.get(key)
        if key in schema.SECRET_KEYS:
            values[key] = mask(value)
            values[key + "__set"] = bool(value)
            # 与 apply_config 使用同一份掩码字符串；前端可以原样比对，
            # 而不是猜“含省略号就是掩码”。
            values[key + "__masked"] = values[key]
        else:
            values[key] = value
    # bot 实际加载的是哪份配置、登录账号是谁：两样都来自 bot 自己的 /health。
    # health 由调用方传入（/api/state 已经探过一次），这里不再发第二次请求。
    # 界面和 bot 用不同 WXBOT_CONFIG 时，前端据此提示配置错位。
    runtime = health or {}
    values["runtime_config_path"] = str(runtime.get("config_path") or "")
    values["login_wxid"] = str(runtime.get("login_wxid") or "")
    return {
        "values": values,
        "schema": schema.GROUPS,
        "config_path": CONFIG_PATH,
        "root": ROOT,
        "config_mismatch": bool(
            runtime.get("config_path")
            and os.path.realpath(str(runtime["config_path"]))
            != os.path.realpath(CONFIG_PATH)
        ),
    }


def apply_config(patch):
    if not isinstance(patch, dict):
        raise ValueError("配置必须是对象")
    unknown = set(patch) - schema.keys()
    if unknown:
        raise ValueError("未知配置项：" + ", ".join(sorted(unknown)))

    with _write_lock:
        # 写之前留一份旧配置。改坏 JSON 或填错值时，界面还能一键回滚。
        try:
            backup_mod.snapshot(CONFIG_PATH, state_dir(), reason="save")
        except Exception:
            pass
        raw = read_config()
        for key, value in patch.items():
            if key in schema.SECRET_KEYS:
                text = str(value or "")
                # 长密钥的掩码是 "abcd…wxyz"，不能只检查圆点开头。
                # 前端显示什么就必须原样保留什么，避免把掩码写回配置。
                if text == mask(raw.get(key)) or text.startswith("\u2022"):
                    continue
            raw[key] = value
        normalized = config_mod.normalize(raw, base_dir=ROOT)
        merged = dict(raw)
        for field in schema.all_fields():
            merged[field["key"]] = normalized[field["key"]]
        write_config(merged)
    return config_view()


def read_doctor():
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    result = doctor_mod.check(cfg)
    extra = doctor_mod.check_state_dir(state_dir())
    if extra:
        result["items"].extend(extra)
        result["warnings"] += len(extra)
        result["score"] = max(0, result["score"] - 5 * len(extra))
    result["ok"] = True
    return result


def run_selftest():
    try:
        result = selftest_mod.run()
        # 自检结果自己带 ok（全部通过才为 True），不能被这里覆盖成成功。
        return result
    except Exception as error:
        return {"ok": False, "error": f"{type(error).__name__}: {str(error)[:200]}"}


def read_why(lines=4000):
    data = read_log(lines)
    rows = why_mod.parse(data.get("text") or "", limit=300)
    return {
        "ok": True,
        "total": len(rows),
        "items": rows[-60:],
        "summary": why_mod.summarize(rows),
        "text": why_mod.render(why_mod.summarize(rows), len(rows)),
    }


def read_backups():
    return {"ok": True, "items": backup_mod.list_backups(state_dir())}


def read_journal(limit=60):
    items = journal_mod.list_days(state_dir(), limit=limit)
    for item in items:
        # 标签就是归档日期本身；用 mtime 会显示成「写入时间」，和文件名对不上。
        item["label"] = item.get("day") or ""
    return {"ok": True, "items": items}


def read_journal_day(day):
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(day or "")):
        return {"ok": False, "error": "日期格式应为 YYYY-MM-DD"}
    text = journal_mod.read(state_dir(), day)
    return {"ok": bool(text), "day": day, "text": text}


def restore_backup(name):
    ok, detail = backup_mod.restore(CONFIG_PATH, state_dir(), str(name or ""))
    return {"ok": ok, "detail": detail, "config": config_view() if ok else None}


# ---------------------------------------------------------------- 进程控制


def _pid(field, pattern):
    if IS_WINDOWS:
        return _windows_pid(pattern)
    try:
        result = subprocess.run(
            ["/usr/bin/pgrep", field, pattern],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    out = (result.stdout or "").strip()
    return out.splitlines()[0].strip() if out else None


def _windows_pid(pattern):
    """Windows 没有 pgrep：按命令行关键字找进程。

    只用来定位本仓库的 python 进程，匹配串是脚本文件名，不会误伤系统进程。
    必须排除 powershell 自己：这条查询的命令行里就带着脚本名，不排除的话
    每次都把自己当成目标进程。
    """
    script = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -notmatch '^(powershell|pwsh)' "
        "-and $_.CommandLine -like '*%s*' } | "
        "Select-Object -First 1 -ExpandProperty ProcessId"
    ) % str(pattern).replace("'", "''")
    extra = {}
    if IS_WINDOWS:
        # 每 8 秒轮询一次面板都会调到这里，不能让 PowerShell 窗口不停闪。
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        extra["startupinfo"] = info
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=8,
            **extra,
        )
    except (subprocess.SubprocessError, OSError, ValueError):
        return None
    out = (result.stdout or "").strip()
    return out.splitlines()[-1].strip() if out else None


def bridge_pid():
    return _pid("-f", "wcferry_bridge.py")


def _autostart_enabled():
    """开机自启是否已注册。读失败一律当作未开启，不能拖垮整个状态接口。"""
    try:
        from botlib import autostart as autostart_mod

        return bool(autostart_mod.status())
    except Exception:
        return False


def runtime_view():
    """实例、版本、守护、端口——产品层面「我在跑哪一份」的信息。

    以前这些只能靠 ps 和环境变量猜，双开后尤其容易搞混：界面看着正常，
    改的却是另一个实例的配置。
    """
    cfg = read_config()
    ident = instance_mod.describe(cfg)
    guard = supervisor_mod.status(ident["state_dir"])
    return {
        "version": version_mod.read(),
        # 顶层也放一份根目录：botctl / 外部脚本判「端口是谁的」时不必再往里钻。
        "root": ROOT,
        # 桌面 App 用这几项判断「这个进程是不是当前代码」。
        "pid": os.getpid(),
        "started_at": PROCESS_STARTED_AT,
        "build": BUILD_FINGERPRINT,
        "instance": ident,
        "supervisor": guard,
        "platform": "windows" if IS_WINDOWS else "macos",
    }


def _windows_bridge_args():
    """按当前配置拼桥的参数。

    **令牌不走命令行**：Windows 的进程命令行对同机其他用户可见（任务管理器、
    `wmic process`），把 token 写进 argv 等于把它贴在屏幕上。令牌改由
    `_windows_bridge_env()` 通过环境变量传给子进程。
    """
    cfg = _bridge_config()
    args = [pythonenv.interpreter(ROOT), "wcferry_bridge.py", "--no-block", "--follow-bot-state"]
    # 桥就是 bot 配置里那个 onebot 地址的实现。用户把 onebot 改成别的端口时，
    # 桥必须跟着改，否则 bot 连 58080 而桥在 58080 起了个"没人用"的服务。
    host, port = _onebot_endpoint(cfg)
    args += ["--host", host, "--port", str(port)]
    args += ["--bot", "http://127.0.0.1:%s" % instance_mod.bot_port()]
    # OCR 走微信自带接口，而且必须在下载图片之前调用；关掉图片理解时没必要花这次 RPC。
    if cfg.get("image_ocr", True):
        args.append("--ocr")
    if not cfg.get("voice_understanding", True):
        args.append("--no-voice")
    if cfg.get("video_understanding", True):
        args.append("--download-video")
    return args


def _onebot_endpoint(cfg=None):
    """从配置里的 onebot 地址取 (host, port)，解析失败退回 127.0.0.1:58080。"""
    cfg = cfg or _bridge_config()
    raw = str(cfg.get("onebot") or "").strip()
    parsed = urllib.parse.urlsplit(raw if "//" in raw else "//" + raw)
    host = parsed.hostname or "127.0.0.1"
    try:
        port = int(parsed.port or 58080)
    except ValueError:
        port = 58080
    return host, port


_LOCAL_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "::1")


def _onebot_is_local(cfg=None):
    """配置里的 OneBot 是不是本机自带的那一个。

    指向远程地址时说明用户自己跑着 OneBot，wcferry 桥不该去抢那个端口。
    """
    host, _port = _onebot_endpoint(cfg)
    return host in _LOCAL_HOSTS


def _bridge_config():
    return config_mod.normalize(read_config(), base_dir=ROOT)


def _windows_bridge_env(cfg=None):
    """桥要的令牌走环境变量，不进命令行。

    event_token 必须单独透传：bot 用 `event_token or token` 验签，用户配了
    独立 event_token 时只传 token 会让每一条事件都被 401 拒掉，界面上看是
    「桥在收消息，bot 一条都不回」。
    """
    cfg = cfg or _bridge_config()
    env = dict(os.environ)
    token = str(cfg.get("token") or "")
    event = str(cfg.get("event_token") or "")
    if token:
        env["WXBOT_TOKEN"] = token
    if event and event != token:
        env["WXBOT_EVENT_TOKEN"] = event
    return env


def _windows_hidden_flags():
    """后台进程不要弹黑框：桥和 bot 都是常驻服务。"""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )


def _windows_start_bridge():
    """后台拉起 wcferry 桥；已经在了就直接返回。"""
    existing = bridge_pid()
    if existing:
        return {"ok": True, "pid": existing, "message": "桥已在运行"}
    if not _onebot_is_local():
        # 用户把 onebot 指向了远程服务，说明 macOS 那边（或别的机器）已经在
        # 提供 OneBot。再起一个本地桥只会占一个没人连的端口。
        return {
            "ok": False,
            "message": "onebot 指向远程地址，未启动本地 wcferry 桥；请确认远程 OneBot 可用",
        }
    path = stdout_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "ab") as log_handle:
        process = subprocess.Popen(
            _windows_bridge_args(),
            cwd=ROOT,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=_windows_bridge_env(),
            creationflags=_windows_hidden_flags(),
        )
    time.sleep(2.5)
    if process.poll() is not None:
        return {
            "ok": False,
            "message": "桥启动后立即退出（退出码 %s），检查是否已装微信 3.9.12.51"
                       % process.returncode,
        }
    return {"ok": True, "pid": process.pid, "message": "桥已启动"}


def bot_pid():
    return _pid("-f", os.path.join(ROOT, "bot.py")) or _pid("-f", "bot.py")


def stop_supervisor():
    """停掉守护并等它真的退出。

    顺序很重要：守护是 bot 的父进程，先杀 bot 会在 1 秒后被打回来，
    表现成「点了停止但还在跑」「重启后起来的是旧进程」。
    """
    guard = supervisor_mod.status(state_dir())
    if not guard:
        return False
    pid = str(guard.get("pid"))
    if IS_WINDOWS:
        _windows_kill(pid, "supervisor.py")
    else:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (TypeError, ValueError, OSError):
            pass
        for _ in range(30):
            time.sleep(0.1)
            if not supervisor_mod.status(state_dir()):
                break
    return True


def start_bot():
    existing = bot_pid()
    if existing:
        return {"ok": True, "pid": existing, "message": "bot 已在运行"}
    missing = _missing_windows_dep()
    if missing:
        return {"ok": False, "message": missing}
    if IS_WINDOWS and not bridge_pid():
        # Windows 的 OneBot 接口由桥提供。只起 bot 的话它连 58080 会一直失败，
        # 界面上看是"bot 在跑但一条消息都不回"。
        started = _windows_start_bridge()
        if not started.get("ok"):
            return started
    path = stdout_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "ab") as log_handle:
        process = subprocess.Popen(
            # 和命令行一样走守护：界面启动的机器人也应该在崩溃后自愈，
            # 否则「用 GUI 起的」和「用 botctl 起的」可靠性不一样。
            [pythonenv.interpreter(ROOT), os.path.join("botlib", "supervisor.py")],
            cwd=ROOT,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=not IS_WINDOWS,
            creationflags=_windows_hidden_flags() if IS_WINDOWS else 0,
        )
    time.sleep(1.5)
    if process.poll() is not None:
        return {
            "ok": False,
            "message": "bot 启动后立即退出，查看日志",
            "code": process.returncode,
        }
    return {"ok": True, "pid": process.pid, "message": "已启动"}


def stop_bot():
    # 守护模式必须先停守护，否则它会把刚停掉的 bot 重新拉起来。
    if stop_supervisor():
        time.sleep(0.6)
    pid = bot_pid()
    if not pid:
        if IS_WINDOWS:
            # Windows 的「停止」连桥一起收掉：只停 bot 的话桥还在收消息、
            # 还在往 36060 转发，用户会以为根本没停。
            if bridge_pid():
                return _windows_stop_bridge()
        return {"ok": True, "message": "bot 未运行"}
    if IS_WINDOWS:
        result = _windows_kill(pid, "bot.py")
        if bridge_pid():
            bridge_result = _windows_stop_bridge()
            if not bridge_result.get("ok"):
                result = bridge_result
        return result
    try:
        os.kill(int(pid), signal.SIGTERM)
    except (ProcessLookupError, ValueError):
        return {"ok": True, "message": "bot 已退出"}
    for _ in range(20):
        time.sleep(0.1)
        if not bot_pid():
            return {"ok": True, "message": "已停止"}
    return {"ok": False, "message": "停止超时，进程仍在"}


def _windows_stop_bridge():
    """先请求桥自己清理注入，再按进程兜底。

    直接 taskkill 会跳过 wcferry 的 cleanup()：spy.dll 还留在微信进程里，
    下次启动常常卡在「注入成功但 RPC 连不上」，只能重启微信。
    """
    pid = bridge_pid()
    if not pid:
        return {"ok": True, "message": "桥未运行"}
    cfg = _bridge_config()
    token = str(cfg.get("token") or "")
    host, port = _onebot_endpoint(cfg)
    request = urllib.request.Request(
        "http://%s:%d/shutdown" % (host, port),
        b"{}",
        {"Content-Type": "application/json", "Authorization": "Bearer " + token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            response.read()
    except (urllib.error.URLError, OSError):
        # 老版本桥没有这个路由，或者端口已经没了：继续走 taskkill。
        pass
    for _ in range(40):
        time.sleep(0.25)
        if not bridge_pid():
            return {"ok": True, "message": "桥已停止并清理注入"}
    return _windows_kill(pid, "wcferry_bridge.py")


def _windows_kill(pid, pattern):
    """Windows 用 taskkill 结束整棵进程树（bot 可能拉起子进程）。"""
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (subprocess.SubprocessError, OSError) as error:
        return {"ok": False, "message": f"{type(error).__name__}: {error}"}
    for _ in range(20):
        time.sleep(0.1)
        if not _pid("-f", pattern):
            return {"ok": True, "message": "已停止"}
    return {"ok": False, "message": "停止超时，进程仍在"}


def _missing_windows_dep():
    """Windows 启动前先查 python 依赖，比让子进程闪退后再翻日志直观。"""
    if not IS_WINDOWS:
        return ""
    try:
        import importlib.util

        if importlib.util.find_spec("wcferry") is None:
            return "缺少 wcferry：先运行 python -m pip install wcferry"
        if importlib.util.find_spec("PIL") is None:
            return "缺少 Pillow：先运行 python -m pip install pillow"
    except (ImportError, ValueError):
        pass
    return ""


def restart_bot():
    stop_bot()
    time.sleep(0.5)
    return start_bot()


def restart_stack():
    """一键按正确顺序重启 微信 / OneBot / bot。

    这里最容易踩的坑：原版微信和补丁版用的是同一个可执行名 `WeChat`，
    `pkill -x WeChat` 会一起杀掉，之后必须显式启动补丁版；否则 Gadget 不注入、
    事件永远进不来，而界面上只看到"微信在运行"。
    """
    # 链路刚重启，微信进程/二进制都换了；清掉探针缓存，别把旧 PID 显示成新的。
    probe.clear_cache()
    if IS_WINDOWS:
        return _windows_restart_stack()
    script = os.path.join(ROOT, "wxbot.sh")
    if not os.path.exists(script):
        return {"ok": False, "message": "找不到 wxbot.sh"}
    # wxbot.sh 自己不会管守护，不停掉的话 bot 会被立刻拉回旧进程。
    stop_supervisor()
    try:
        result = subprocess.run(
            ["/bin/bash", script, "restart"],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.SubprocessError as error:
        return {"ok": False, "message": f"{type(error).__name__}: {error}"}
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    return {
        "ok": result.returncode == 0,
        "message": output[-2000:] or ("退出码 %s" % result.returncode),
    }


def flush_outbox():
    """让 bot 立刻补发一次，而不是等它自己的 15 秒轮询。

    走 bot 的 `/control/outbox/flush`：补发要复用 bot 进程内的发送通道、
    seed 状态和台账，GUI 自己另发一遍会重复。令牌沿用 control_token。
    """
    cfg = _bridge_config()
    token = str(cfg.get("control_token") or cfg.get("token") or "")
    host, port = "127.0.0.1", instance_mod.bot_port()
    request = urllib.request.Request(
        "http://%s:%d/control/outbox/flush" % (host, port),
        b"{}",
        {"Content-Type": "application/json", "Authorization": "Bearer " + token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        try:
            payload = json.load(error)
        except Exception:
            payload = {}
        return {
            "ok": False,
            "error": payload.get("error") or ("HTTP %s" % error.code),
        }
    except (urllib.error.URLError, OSError, ValueError) as error:
        return {"ok": False, "error": "bot 未响应：%s" % str(error)[:160]}


def _post_bot_control(endpoint, payload=None, timeout=15):
    """代理 POST 请求到运行中的 bot `/control/*` 接口（沿用 control_token 或 token）。"""
    cfg = _bridge_config()
    token = str(cfg.get("control_token") or cfg.get("token") or "")
    host, port = "127.0.0.1", instance_mod.bot_port()
    body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        "http://%s:%d%s" % (host, port, endpoint),
        body,
        {"Content-Type": "application/json", "Authorization": "Bearer " + token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        try:
            err_body = json.load(error)
        except Exception:
            err_body = {}
        return {
            "ok": False,
            "error": err_body.get("error") or ("HTTP %s" % error.code),
        }
    except (urllib.error.URLError, OSError, ValueError) as error:
        return {"ok": False, "error": "bot 未响应：%s" % str(error)[:160]}


def read_lifeos():
    """聚合个人数字外脑（Life OS）首页所需的全部实时状态，供原生 App 与 Web 使用。"""
    from botlib import copilot as copilot_mod
    from botlib import crm as crm_mod
    from botlib import facts as facts_mod
    from botlib import followup as followup_mod
    from botlib import mcp_client as mcp_mod
    from botlib import offsets as offsets_mod
    from botlib import remote_ops as remote_ops_mod

    cfg = read_config()
    sdir = state_dir()

    drafts = []
    try:
        drafts = copilot_mod.CopilotBook(
            os.path.join(sdir, "copilot_drafts.json")
        ).list(status="pending", limit=20)
    except Exception:
        drafts = []

    people = []
    try:
        people = crm_mod.list_people(
            facts=facts_mod.FactBook(os.path.join(sdir, "facts.json")),
            followups=followup_mod.FollowUpBook(os.path.join(sdir, "followups.json")),
            limit=20,
        )
    except Exception:
        people = []

    approvals = []
    try:
        approvals = remote_ops_mod.ApprovalBook(
            os.path.join(sdir, "remote_approvals.json")
        ).list(status="pending")
    except Exception:
        approvals = []

    mcp_status = {"servers": [], "tool_count": 0}
    try:
        mcp_status = dict(mcp_mod.MCPRegistry(cfg).status() or {})
        mcp_status.setdefault("servers", [])
        mcp_status["tool_count"] = int(
            mcp_status.get("tool_count")
            if mcp_status.get("tool_count") is not None
            else (mcp_status.get("tools_total") or 0)
        )
    except Exception:
        mcp_status = {"servers": [], "tool_count": 0}

    offsets_list = []
    onboarding = []
    try:
        offsets_list = offsets_mod.local_configs(ROOT)
        onboarding = offsets_mod.onboarding_steps(ROOT, cfg)
    except Exception:
        offsets_list = []
        onboarding = []

    channels_list = []
    ch_res = _post_bot_control("/control/channels", {"action": "status"}, timeout=1.5)
    if ch_res.get("ok") and isinstance(ch_res.get("channels"), list):
        channels_list = ch_res["channels"]
    else:
        channels_list = [{"channel": "wechat", "kind": "onebot", "ok": bool(ch_res.get("ok"))}]

    # 实时静音状态
    muted = False
    mute_remain = 0
    try:
        from botlib import commands as commands_mod

        muted, mute_remain = commands_mod.MuteBook(
            os.path.join(sdir, "mute.json")
        ).muted()
    except Exception:
        muted, mute_remain = False, 0

    # 实时健康三灯 + 5 步首屏交互式教程
    comp_summary = {"wechat": False, "onebot": False, "bot": False}
    seed_ready = False
    patch_ready = False
    try:
        probed = probe.collect(cfg) or {}
        comps = probed.get("components") or {}
        comp_summary = {
            "wechat": bool((comps.get("wechat") or {}).get("ok")),
            "onebot": bool((comps.get("onebot") or {}).get("ok")),
            "bot": bool((comps.get("bot") or {}).get("ok")),
        }
        platform = probed.get("platform") or ("windows" if IS_WINDOWS else "macos")
        sg = probe.seed_guide(ROOT, platform) or {}
        seed_ready = bool(sg.get("ready") or sg.get("seeded") or sg.get("ok"))
    except Exception:
        pass
    try:
        ps = deploy.patch_status() or {}
        patch_ready = bool(ps.get("patched") or ps.get("ok"))
    except Exception:
        patch_ready = any(bool(x.get("valid")) for x in offsets_list)

    api_base = str(cfg.get("api_base") or "").strip()
    model_name = str(cfg.get("model") or "").strip()
    api_key = str(cfg.get("api_key") or "").strip()
    is_local_api = any(h in api_base for h in ("127.0.0.1", "localhost", "::1"))
    model_ready = bool(api_base and model_name and (is_local_api or api_key))
    services_ready = bool(comp_summary["onebot"] and comp_summary["bot"])
    valid_offset_ready = any(bool(x.get("valid")) for x in offsets_list)
    mode_ready = bool(
        str(cfg.get("admin_target") or "").strip()
        or str(cfg.get("copilot_mode") or "off") != "off"
    )

    tutorial_steps = [
        {
            "id": "model",
            "step": 1,
            "title": "连接你的 AI 模型",
            "ok": model_ready,
            "detail": (
                f"已配置 {model_name}（{api_base}）"
                if model_ready
                else "先填好模型名称、接口地址（与 API Key），支持 DeepSeek / 智谱 / OpenAI / 本机 Ollama。"
            ),
            "action": "open_settings:identity",
            "action_label": "去配模型",
        },
        {
            "id": "patch",
            "step": 2,
            "title": "准备补丁微信与 4.2.1 偏移库",
            "ok": bool(patch_ready and valid_offset_ready),
            "detail": (
                f"补丁副本已就绪，本地 {sum(1 for x in offsets_list if x.get('valid'))} 份有效偏移配置。"
                if (patch_ready and valid_offset_ready)
                else "制作独立补丁版微信副本（绝不改动原版微信），确认 wechat_version 偏移库有效。"
            ),
            "action": "navigate:system:deploy",
            "action_label": "去部署补丁",
        },
        {
            "id": "services",
            "step": 3,
            "title": "启动补丁微信、OneBot 与 Bot",
            "ok": services_ready,
            "detail": (
                "核心链路全部在线（OneBot + Bot 运行中）。"
                if services_ready
                else "打开补丁微信扫码登录后，点右侧按钮一键拉起本地 OneBot 与机器人服务。"
            ),
            "action": "start_bot",
            "action_label": "一键启动服务",
        },
        {
            "id": "seed",
            "step": 4,
            "title": "在补丁微信发 1 条消息激活发送通道",
            "ok": seed_ready,
            "detail": (
                "发送通道 seed 已捕获，可以直接代发消息、图片、语音与情报海报。"
                if seed_ready
                else "在补丁微信里给「文件传输助手」随便发 1 句文字，系统捕获发送闭包后这里会自动变绿。"
            ),
            "action": "refresh",
            "action_label": "我发过了，刷新检查",
        },
        {
            "id": "mode",
            "step": 5,
            "title": "选一套场景模式，开始用数字外脑",
            "ok": mode_ready,
            "detail": (
                "已启用工作模式；点右侧按钮可立刻生成今日情报海报，或按 ⌘K 搜索任意功能。"
                if mode_ready
                else "在下方 4 套场景预设中点选一套（推荐「个人数字外脑」），10 秒内即可无痛开跑。"
            ),
            "action": "send_intel",
            "action_label": "试推今日情报海报",
        },
    ]

    modes = [
        {
            "id": "memory_recorder",
            "title": "记忆记录仪 & 撤回抢救",
            "badge": "后台静默",
            "subtitle": "自动归档文字/原图、抢救撤回原话，并持续沉淀人物事实图谱（可与其他模块并行）。",
            "enabled": bool(cfg.get("brain_enabled", True) and cfg.get("facts_enabled", True)),
        },
        {
            "id": "shadow_copilot",
            "title": "影子副驾 · 群聊先审后发",
            "badge": "防社死",
            "subtitle": "群聊回复先起草多语气草稿送进审批箱，你点一下再发出（与群聊助手并行即走审发）。",
            "enabled": str(cfg.get("copilot_mode") or "off") != "off",
        },
        {
            "id": "group_assistant",
            "title": "群聊全能助手",
            "badge": "多模态",
            "subtitle": "被 @ 响应 + 动图表情纠错学习 + 群知识库 + 情商守卫 + 高清卡片图直发。",
            "enabled": bool(cfg.get("reply_group_when_at", False) and cfg.get("evolve_corrections_enabled", True)),
        },
        {
            "id": "privacy_fortress",
            "title": "铁壁隐私防线",
            "badge": "强安全",
            "subtitle": "五层防套话/防注入 + 发模型前脱敏 + 关闭远程运维与高危外部工具（推荐常开）。",
            "enabled": bool(
                cfg.get("guard_enabled", True)
                and cfg.get("privacy_mask", True)
                and not cfg.get("remote_ops_enabled", False)
            ),
        },
    ]

    presets = [
        {
            "id": "quiet",
            "title": "极静记录仪",
            "badge": "零打扰",
            "subtitle": "不主动插话，默默记大脑、抓撤回、沉淀联系人事实与图谱。",
        },
        {
            "id": "lifeos",
            "title": "个人数字外脑",
            "badge": "推荐",
            "subtitle": "群聊走影子副驾草稿审批 + 人物小纸条 + 对话纠错学习 + 五层防线。",
        },
        {
            "id": "group",
            "title": "全能群聊管家",
            "badge": "活跃",
            "subtitle": "@ 必回 + 动图表情/识图 + 群知识库 + 情商守卫 + 卡片图直发。",
        },
        {
            "id": "fortress",
            "title": "铁壁隐私模式",
            "badge": "最高安全",
            "subtitle": "五层防套话 + 全量隐私脱敏 + 关闭远程运维与外部工具调用。",
        },
    ]

    done_count = sum(1 for s in tutorial_steps if s["ok"])

    return {
        "ok": True,
        "copilot_mode": str(cfg.get("copilot_mode") or "off"),
        "drafts": drafts,
        "people": people,
        "approvals": approvals,
        "remote_ops_enabled": bool(cfg.get("remote_ops_enabled", False)),
        "channels": channels_list,
        "mcp": mcp_status,
        "offsets": offsets_list,
        "onboarding": onboarding,
        "components": comp_summary,
        "muted": bool(muted),
        "mute_remain": int(mute_remain or 0),
        "tutorial": {
            "steps": tutorial_steps,
            "completed": done_count,
            "total": len(tutorial_steps),
            "all_ready": done_count == len(tutorial_steps),
        },
        "modes": modes,
        "presets": presets,
        "firewall": {
            "guard_enabled": bool(cfg.get("guard_enabled", True)),
            "privacy_mask": bool(cfg.get("privacy_mask", True)),
            "evolve_corrections_enabled": bool(cfg.get("evolve_corrections_enabled", True)),
        },
    }


def lifeos_action(payload):
    """处理原生 App「数字外脑」面板与菜单栏 Copilot 的快捷动作。"""
    from botlib import copilot as copilot_mod
    from botlib import offsets as offsets_mod
    from botlib import remote_ops as remote_ops_mod

    action = str((payload or {}).get("action") or "").strip().lower()
    sdir = state_dir()

    if action == "copilot_approve":
        draft_id = str(payload.get("id") or "").strip()
        if not draft_id:
            return {"ok": False, "error": "缺少草稿 id"}
        res = _post_bot_control(
            "/control/copilot",
            {
                "action": "approve",
                "id": draft_id,
                "variant_index": int(payload.get("variant_index") or 0),
                "text": str(payload.get("text") or ""),
            },
        )
        if res.get("ok"):
            res.setdefault("message", f"已发送草稿 #{draft_id}")
        return res

    if action == "copilot_reject":
        draft_id = str(payload.get("id") or "").strip()
        if not draft_id:
            return {"ok": False, "error": "缺少草稿 id"}
        res = _post_bot_control("/control/copilot", {"action": "reject", "id": draft_id})
        if not res.get("ok"):
            res = copilot_mod.CopilotBook(
                os.path.join(sdir, "copilot_drafts.json")
            ).reject(draft_id)
        if res.get("ok"):
            res.setdefault("message", f"已忽略草稿 #{draft_id}")
        return res

    if action == "remote_confirm":
        ticket_id = str(payload.get("id") or "").strip()
        if not ticket_id:
            return {"ok": False, "error": "缺少工单 id"}
        res = _post_bot_control(
            "/control/remote", {"action": "confirm", "id": ticket_id, "actor": "gui"}
        )
        if res.get("ok"):
            res.setdefault("message", f"已确认放行工单 #{ticket_id}")
        return res

    if action == "remote_cancel":
        ticket_id = str(payload.get("id") or "").strip()
        if not ticket_id:
            return {"ok": False, "error": "缺少工单 id"}
        res = _post_bot_control("/control/remote", {"action": "cancel", "id": ticket_id})
        if not res.get("ok"):
            res = remote_ops_mod.ApprovalBook(
                os.path.join(sdir, "remote_approvals.json")
            ).cancel(ticket_id)
        if res.get("ok"):
            res.setdefault("message", f"已取消工单 #{ticket_id}")
        return res

    if action == "send_intel":
        res = _post_bot_control(
            "/control/intel",
            {"action": "send", "target": str(payload.get("target") or "")},
            timeout=25,
        )
        if res.get("ok"):
            res.setdefault("message", "已推送今日情报海报卡片")
        return res

    if action == "check_offsets":
        cfg = read_config()
        local = offsets_mod.local_configs(ROOT)
        url = str(payload.get("manifest_url") or cfg.get("offset_manifest_url") or "").strip()
        remote = offsets_mod.check_manifest(url, repo_root=ROOT) if url else None
        msg = f"本地共 {len(local)} 份偏移配置（有效 {sum(1 for x in local if x.get('valid'))} 份）"
        if remote:
            if remote.get("ok"):
                msg += f" · 远端检查完成（{len(remote.get('updates') or [])} 个更新）"
            else:
                msg += f" · 远端检查失败：{remote.get('error')}"
        return {"ok": True, "offsets": local, "remote": remote, "message": msg}

    if action == "apply_preset":
        preset_id = str(payload.get("preset") or "").strip().lower()
        presets_map = {
            "quiet": (
                "极静记录仪",
                {
                    "reply_private": False,
                    "reply_group_when_at": False,
                    "brain_enabled": True,
                    "brain_archive_media": True,
                    "facts_enabled": True,
                    "recall_alert": True,
                    "copilot_mode": "off",
                },
            ),
            "lifeos": (
                "个人数字外脑",
                {
                    "reply_private": True,
                    "reply_group_when_at": True,
                    "copilot_mode": "groups",
                    "copilot_notify_admin": True,
                    "crm_whisper_enabled": True,
                    "evolve_corrections_enabled": True,
                    "guard_enabled": True,
                    "privacy_mask": True,
                    "brain_enabled": True,
                    "facts_enabled": True,
                },
            ),
            "group": (
                "全能群聊管家",
                {
                    "reply_private": True,
                    "reply_group_when_at": True,
                    "copilot_mode": "off",
                    "card_reply_enabled": True,
                    "social_eq_enabled": True,
                    "evolve_corrections_enabled": True,
                    "kb_enabled": True,
                    "digest_enabled": True,
                    "guard_enabled": True,
                },
            ),
            "fortress": (
                "铁壁隐私模式",
                {
                    "guard_enabled": True,
                    "privacy_mask": True,
                    "remote_ops_enabled": False,
                    "copilot_mode": "groups",
                    "reply_group_when_at": True,
                    "agent_tools_enabled": False,
                },
            ),
        }
        if preset_id not in presets_map:
            return {"ok": False, "error": f"未知场景预设：{preset_id}"}
        title, patch = presets_map[preset_id]
        updated = apply_config(patch)
        return {
            "ok": True,
            "preset": preset_id,
            "config": updated,
            "message": f"已切换为「{title}」模式（已自动保存配置）",
        }

    if action == "toggle_mode":
        mode_id = str(payload.get("mode") or "").strip().lower()
        cfg = read_config()
        current_map = {
            "memory_recorder": bool(cfg.get("brain_enabled", True) and cfg.get("facts_enabled", True)),
            "shadow_copilot": str(cfg.get("copilot_mode") or "off") != "off",
            "group_assistant": bool(cfg.get("reply_group_when_at", False) and cfg.get("evolve_corrections_enabled", True)),
            "privacy_fortress": bool(
                cfg.get("guard_enabled", True)
                and cfg.get("privacy_mask", True)
                and not cfg.get("remote_ops_enabled", False)
            ),
        }
        if mode_id not in current_map:
            return {"ok": False, "error": f"未知能力模块：{mode_id}"}
        if "enabled" in payload and payload.get("enabled") is not None:
            want = bool(payload.get("enabled"))
        else:
            want = not current_map[mode_id]

        mode_patches = {
            "memory_recorder": (
                "记忆记录仪 & 撤回抢救",
                {
                    "brain_enabled": True,
                    "brain_archive_media": True,
                    "facts_enabled": True,
                    "recall_alert": True,
                } if want else {
                    "recall_alert": False,
                    "facts_enabled": False,
                },
            ),
            "shadow_copilot": (
                "影子副驾 · 群聊先审后发",
                {
                    "copilot_mode": "groups",
                    "copilot_notify_admin": True,
                    "crm_whisper_enabled": True,
                } if want else {
                    "copilot_mode": "off",
                },
            ),
            "group_assistant": (
                "群聊全能助手",
                {
                    "reply_group_when_at": True,
                    "evolve_corrections_enabled": True,
                    "card_reply_enabled": True,
                    "social_eq_enabled": True,
                    "kb_enabled": True,
                } if want else {
                    "reply_group_when_at": False,
                },
            ),
            "privacy_fortress": (
                "铁壁隐私防线",
                {
                    "guard_enabled": True,
                    "privacy_mask": True,
                    "remote_ops_enabled": False,
                    "agent_tools_enabled": False,
                } if want else {
                    "privacy_mask": False,
                },
            ),
        }
        title, patch = mode_patches[mode_id]
        updated = apply_config(patch)
        verb = "开启" if want else "关闭"
        return {
            "ok": True,
            "mode": mode_id,
            "enabled": want,
            "config": updated,
            "message": f"已{verb}「{title}」（可与其他模块自由并行）",
        }

    if action == "toggle_mute":
        from botlib import commands as commands_mod

        book = commands_mod.MuteBook(os.path.join(sdir, "mute.json"))
        currently_muted, _ = book.muted()
        if currently_muted:
            book.unmute()
            return {"ok": True, "muted": False, "remain": 0, "message": "已取消全局静音，恢复正常响应"}
        secs = max(60, min(86400, int(payload.get("seconds") or 3600)))
        book.mute(secs)
        return {
            "ok": True,
            "muted": True,
            "remain": secs,
            "message": f"已开启全局静音 {secs // 60} 分钟（@ 我与私聊不受影响）",
        }

    return {"ok": False, "error": f"未知动作：{action}"}


DEFAULT_QUICK_REPLIES = [
    {"id": "qr_1", "title": "马上看", "text": "收到，我马上看下。"},
    {"id": "qr_2", "title": "稍等回复", "text": "好的没问题，稍等我一会儿回复你。"},
    {"id": "qr_3", "title": "在开会", "text": "我现在在开会，散会后第一时间联系你。"},
    {"id": "qr_4", "title": "已安排", "text": "收到，这边已经安排处理了，有进展同步你。"},
    {"id": "qr_5", "title": "抱歉久等", "text": "抱歉久等了，刚看到消息。"},
    {"id": "qr_6", "title": "先确认", "text": "这个我先核对一下细节，确认完立刻回你。"},
]


def _quick_replies_path():
    return os.path.join(state_dir(), "quick_replies.json")


def _load_quick_replies():
    path = _quick_replies_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list) and data:
            return [
                {
                    "id": str(item.get("id") or f"qr_{i}"),
                    "title": str(item.get("title") or item.get("text") or "")[:16],
                    "text": str(item.get("text") or "")[:500],
                }
                for i, item in enumerate(data)
                if isinstance(item, dict) and str(item.get("text") or "").strip()
            ]
    except (OSError, ValueError):
        pass
    return [dict(item) for item in DEFAULT_QUICK_REPLIES]


def _save_quick_replies(items):
    path = _quick_replies_path()
    os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(items, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def read_takeover():
    """读取人工介入与快捷回复工作台状态：会话清单、各会话接管倒计时、快捷回复与专属语感库状态。"""
    from botlib import commands as commands_mod
    from botlib import draft_persona as persona_mod

    book = commands_mod.MuteBook(os.path.join(state_dir(), "mute.json"))
    active = book.active_takeovers()
    chats = []
    for item in _chat_index():
        row = dict(item)
        key = str(row.get("key") or "")
        remain = int(active.get(key) or 0)
        row["takeover"] = remain > 0
        row["takeover_remain"] = remain
        chats.append(row)
    # 人工接管中的会话置顶，方便一眼找到
    chats.sort(key=lambda r: (0 if r["takeover"] else 1, -(r.get("last_ts") or 0)))
    return {
        "ok": True,
        "chats": chats,
        "active_count": len(active),
        "quick_replies": _load_quick_replies(),
        "persona": persona_mod.persona_summary(state_dir()),
    }


def takeover_action(payload):
    """处理人工介入与快捷回复动作：send / takeover / release / add_quick / delete_quick。"""
    from botlib import commands as commands_mod

    action = str((payload or {}).get("action") or "").strip().lower()
    mute_book = commands_mod.MuteBook(os.path.join(state_dir(), "mute.json"))

    if action == "takeover":
        chat_key = str(payload.get("chat_key") or "").strip()
        if not chat_key:
            return {"ok": False, "error": "请先选择一个会话"}
        secs = max(60, min(86400, int(payload.get("seconds") or 1800)))
        mute_book.mute(secs, chat_key=chat_key)
        return {
            "ok": True,
            "chat_key": chat_key,
            "takeover": True,
            "remain": secs,
            "message": f"已人工接管该会话 {secs // 60} 分钟（AI 暂不自动回复）",
        }

    if action == "release":
        chat_key = str(payload.get("chat_key") or "").strip()
        if not chat_key:
            return {"ok": False, "error": "请先选择一个会话"}
        mute_book.unmute(chat_key=chat_key)
        return {
            "ok": True,
            "chat_key": chat_key,
            "takeover": False,
            "remain": 0,
            "message": "已交还给 AI 自动托管",
        }

    if action == "send":
        chat_key = str(payload.get("chat_key") or "").strip()
        text = str(payload.get("text") or "").strip()
        if not chat_key:
            return {"ok": False, "error": "请先在左侧选择一个会话"}
        if not text:
            return {"ok": False, "error": "回复内容不能为空"}
        target = chat_key.split(":", 1)[1].strip() if chat_key.startswith(("group:", "user:")) else chat_key
        res = _post_bot_control("/control/send", {"target": target, "text": text}, timeout=20)
        if not res.get("ok"):
            return res
        auto_takeover = bool(payload.get("auto_takeover", True))
        remain = 0
        if auto_takeover:
            secs = max(60, min(86400, int(payload.get("seconds") or 1800)))
            mute_book.mute(secs, chat_key=chat_key)
            remain = secs
        res["chat_key"] = chat_key
        res["takeover"] = auto_takeover
        res["remain"] = remain
        res["message"] = (
            f"已人工发出并暂停 AI {remain // 60} 分钟"
            if auto_takeover
            else "已人工直接发出"
        )
        return res

    if action == "add_quick":
        text = str(payload.get("text") or "").strip()
        title = str(payload.get("title") or "").strip() or text[:8]
        if not text:
            return {"ok": False, "error": "快捷回复内容不能为空"}
        with _write_lock:
            items = _load_quick_replies()
            new_item = {
                "id": "qr_" + uuid.uuid4().hex[:8],
                "title": title[:16],
                "text": text[:500],
            }
            items.append(new_item)
            _save_quick_replies(items)
        return {"ok": True, "item": new_item, "quick_replies": items, "message": f"已添加快捷回复「{new_item['title']}」"}

    if action == "delete_quick":
        qid = str(payload.get("id") or "").strip()
        if not qid:
            return {"ok": False, "error": "缺少快捷回复 id"}
        with _write_lock:
            items = [x for x in _load_quick_replies() if x.get("id") != qid]
            _save_quick_replies(items)
        return {"ok": True, "quick_replies": items, "message": "已删除快捷回复"}

    if action == "release_all":
        active = mute_book.active_takeovers()
        for ck in list(active.keys()):
            mute_book.unmute(chat_key=ck)
        return {
            "ok": True,
            "released": len(active),
            "message": f"已将全部 {len(active)} 个接管会话交还给 AI" if active else "当前没有接管中的会话",
        }

    if action == "draft":
        from botlib import draft as draft_mod

        chat_key = str(payload.get("chat_key") or "").strip()
        if not chat_key:
            return {"ok": False, "error": "请先在左侧选择一个会话"}
        tone = str(payload.get("tone") or "self").strip().lower()
        hint = str(payload.get("hint") or "").strip()
        avoid = payload.get("avoid") if isinstance(payload.get("avoid"), list) else []

        # 读取最近对话（优先 transcript，空时回落 brain）
        sdir = state_dir()
        rows = [
            r for r in transcript_mod.read(sdir, chat_key, 60)
            if str(r.get("role") or "") != "skip"
        ]
        if not rows:
            try:
                brows = brain().recent(chat_key, limit=30)
                rows = [
                    {
                        "ts": r.get("ts"),
                        "role": r.get("role") or "user",
                        "sender": r.get("sender") or "",
                        "text": r.get("text") or "",
                    }
                    for r in brows
                    if str(r.get("role") or "") != "skip"
                ]
            except Exception:
                rows = []

        # 查找会话显示名
        chat_name = str(payload.get("chat_name") or "").strip()
        if not chat_name:
            for item in _chat_index():
                if str(item.get("key") or "") == chat_key:
                    chat_name = str(item.get("name") or "")
                    break

        cfg_obj = config_mod.normalize(read_config(), base_dir=ROOT)
        return draft_mod.generate_drafts(
            cfg=cfg_obj,
            state_dir=sdir,
            chat_key=chat_key,
            chat_name=chat_name,
            recent_rows=rows,
            tone=tone,
            hint=hint,
            avoid=avoid,
        )

    if action == "train_persona":
        from botlib import draft_persona as persona_mod

        src_path = str(payload.get("path") or "").strip()
        if not src_path:
            return {"ok": False, "error": "请指定蒸馏数据目录或 .jsonl 文件路径"}
        cfg_obj = config_mod.normalize(read_config(), base_dir=ROOT)
        res = persona_mod.train_from_dataset(
            source_path=src_path,
            state_dir=state_dir(),
            cfg=cfg_obj,
            use_llm_distill=bool(payload.get("use_llm_distill", True)),
        )
        res["persona"] = persona_mod.persona_summary(state_dir())
        res["message"] = (
            f"语感训练完成：索引 {res['indexed_pairs']} 轮对话"
            f"（均长 {res['avg_len']} 字，耗时 {res['elapsed_ms']}ms）"
        )
        return res

    return {"ok": False, "error": f"不支持的 takeover action：{action}"}


def _windows_restart_stack():
    """Windows 链路：wcferry_bridge.py 注入并转发，bot.py 处理消息。

    wcferry 自己负责启动/注入微信，所以这里不能像 macOS 那样去杀微信：
    杀掉会让它重新扫码。只重启桥和 bot，顺序固定为「桥先、bot 后」，
    否则 bot 一启动就连不上 OneBot 接口。
    """
    missing = _missing_windows_dep()
    if missing:
        return {"ok": False, "message": missing}
    notes = []
    # 守护会立刻把 bot 拉回来，必须先停它；否则「重启链路」等于什么都没做。
    if stop_supervisor():
        notes.append("已停守护")
    bot = _pid("-f", "bot.py")
    if bot:
        result = _windows_kill(bot, "bot.py")
        notes.append("停止 bot：%s" % result.get("message", ""))
    # 桥放在 bot 之后停：先断 bot 的入站，再摘注入，顺序反了 bot 会把
    # 桥退出时的连接错误当成一次发送失败重试。
    if bridge_pid():
        result = _windows_stop_bridge()
        notes.append("停止桥：%s" % result.get("message", ""))
    time.sleep(0.5)
    path = stdout_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "ab") as log_handle:
        bridge = subprocess.Popen(
            # 和「启动」按钮用同一套参数：同一份配置、同一个 token，
            # 否则手动重启后桥拿的是默认 MuseBot，而 bot 配的是别的一串。
            _windows_bridge_args(),
            cwd=ROOT,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=_windows_bridge_env(),
            creationflags=_windows_hidden_flags(),
        )
    time.sleep(3.0)
    if bridge.poll() is not None:
        notes.append("桥启动后立即退出（退出码 %s），检查是否已装微信 3.9.12.51"
                     % bridge.returncode)
        return {"ok": False, "message": "；".join(notes)}
    notes.append("桥已启动 PID %s" % bridge.pid)
    started = start_bot()
    notes.append(started.get("message") or "")
    return {"ok": bool(started.get("ok")), "message": "；".join(n for n in notes if n)}


def read_log(lines=200):
    # 和 bot.py 写日志用同一个函数，不各自实现一遍规则。
    path = logpath_mod.log_path(ROOT, CONFIG_PATH)
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            if size > MAX_LOG_BYTES:
                handle.seek(size - MAX_LOG_BYTES)
            text = handle.read().decode("utf-8", "ignore")
    except FileNotFoundError:
        return {"text": "", "lines": 0, "path": path}
    rows = text.splitlines()[-max(1, lines):]
    return {"text": "\n".join(rows), "lines": len(rows), "path": path}


# ---------------------------------------------------------------- 记忆


def memory_path():
    return os.path.join(state_dir(), "MEMORY.md")


def read_memory():
    path = memory_path()
    store = MemoryStore(path)
    digest, entries = store.parse()
    return {
        "path": path,
        "digest": digest,
        "entries": entries[:30],
        "count": len(entries),
        "text": store.read(),
    }


def brain_summary():
    """界面上的「记忆大脑」：规模统计 + 最近撤回的原话。

    撤回内容是这块最独有的价值：微信客户端里已经看不到了，这里还能翻出来。
    """
    store = brain()
    try:
        stats = store.stats()
        recent = store.search("", kind="recalled", limit=8, max_chars=160)
    except Exception as error:
        return {"ok": False, "error": str(error), "stats": {}, "recalled": []}
    return {"ok": True, "stats": stats, "recalled": recent}


# ---------------------------------------------------------------- 了解这个人


def profile_book():
    raw = read_config()
    # 和台账、记忆面板用同一个 state_dir()，否则用 WXBOT_STATE_DIR
    # 起隔离界面时，这一块会读正式目录，看着像"没学到东西"。
    state = state_dir()
    return profile_mod.ProfileBook(
        state,
        min_samples=int(raw.get("profile_min_samples") or 15),
        enabled=bool(raw.get("profile_learning", True)),
    )


def name_book():
    return names_mod.NameBook(state_dir())


def read_names():
    """谁是谁：微信 4.x 的入站事件只有 wxid，名字靠引用消息里学。

    这里把「已知的名字」和「对话里出现过、但还没有名字的 wxid」一起列出来，
    否则面板只会显示已经学到的那几个，剩下的人要人肉去翻开记录找。
    """
    book = name_book()
    known = {item["wxid"]: item for item in book.stats()}
    unknown, seen = [], set()
    for key, value in profile_book().stats().items():
        uid = key[5:] if key.startswith("user:") else ""
        if not uid or uid in known or uid in seen:
            continue
        seen.add(uid)
        unknown.append({"wxid": uid, "name": "", "src": "", "ts": value.get("updated") or 0})
    rows = sorted(known.values(), key=lambda i: i.get("ts") or 0, reverse=True) + unknown
    return {
        "path": book.path,
        "count": len(known),
        "missing": len(unknown),
        "items": rows,
    }


def save_name(payload):
    action = str(payload.get("action") or "save")
    wxid = str(payload.get("wxid") or "").strip()
    if action == "forget":
        if not wxid:
            raise ValueError("缺少 wxid")
        name_book().forget(wxid)
        return read_names()
    if not wxid:
        raise ValueError("缺少 wxid")
    if not name_book().set_manual(wxid, str(payload.get("name") or "")):
        raise ValueError("名字为空或没写进去")
    return read_names()


def sync_names_from_contacts(payload):
    """从微信本地通讯录导入名字（含群昵称）。

    界面上的按钮会走到这里：让脚本导出一次 contact.db，再把结果写进
    names.json。微信没登录 / 脚本还没抓到 DB key 时给出明确原因，别假装成功。
    """
    raw = read_config()
    cfg = config_mod.normalize(raw, base_dir=ROOT)
    if sys.platform.startswith("win"):
        # Windows 没有容器和 DB key：通讯录由 wcferry 桥在登录后导出到
        # state_dir（也可以手动跑 wcferry_bridge.py --contacts 指定路径）。
        data, source = contacts_mod.load_export(
            max_age=0, extra_dirs=(state_dir(), ROOT)
        )
        if not data:
            raise ValueError(
                "还没有通讯录导出：先启动 wcferry_bridge.py 并登录微信，"
                "桥会自动写 contacts_export.json"
            )
        book = name_book()
        added, total, _ = contacts_mod.import_into(book, data)
        result = read_names()
        result["imported"] = added
        result["found"] = total
        result["source"] = source
        return result
    dirs = []
    for root in media_mod.wx_roots(cfg):
        path = os.path.join(str(root).rstrip("/"), "db_storage")
        if os.path.isdir(path) and path not in dirs:
            dirs.append(path)
    if not dirs:
        raise ValueError("没有配置微信数据目录（wechat_files_dir），无法读通讯录")
    timeout = float(payload.get("timeout") or 25)
    data, source = contacts_mod.request_export(dirs, timeout=max(3.0, min(60.0, timeout)))
    if not data:
        raise ValueError(source)
    book = name_book()
    added, total, _ = contacts_mod.import_into(book, data)
    names_mod.sync_to_hooks(book)
    result = read_names()
    result["imported"] = added
    result["found"] = total
    result["source"] = source
    return result


def profile_key(raw):
    """GUI 传进来的 key 统一成"人"的 key。

    新版按人存（user:<wxid>）；界面上的会话列表还是群/私聊两种，
    所以 group:xxx@chatroom 这种旧写法要能落到群里某个具体的人，
    找不到就原样返回，由调用方判断。
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("user:"):
        return text
    return prompts_mod.normalize_key(text)


def read_profile():
    book = profile_book()
    names_book = name_book()
    data = book.stats()
    raw = read_config()
    min_samples = int(raw.get("profile_min_samples") or 15)
    chats = {item["key"]: item for item in _chat_index()}
    rows = []
    for key, value in data.items():
        # 键是 user:<wxid>，会话索引里也是同一个 key；群里的人显示 wxid，
        # 名字从 profile.json 里学到的那份拿（写入时记了 name）。
        meta = chats.get(key) or {}
        statements, feedback, mute = [], [], []
        try:
            with open(book.profile_path, encoding="utf-8") as handle:
                entry = (json.load(handle) or {}).get(key) or {}
            statements = [
                {"text": s.get("text", ""), "key": s.get("key", ""), "conf": s.get("conf", 0)}
                for s in entry.get("statements") or []
            ]
            feedback = entry.get("feedback") or []
            mute = entry.get("mute") or []
        except (OSError, ValueError):
            pass
        rows.append(
            {
                "key": key,
                "name": (names_book.resolve(key[5:]) if key.startswith("user:") else "")
                        or value.get("name") or meta.get("name") or key,
                "statements": statements,
                "feedback": feedback,
                "mute": mute,
                "note": value.get("note") or "",
                "updated": value.get("updated"),
            }
        )
    # 有内容的排前面，空样本（只有 note）垫底，免得面板一打开全是"还不够了解"。
    rows.sort(key=lambda item: (bool(item["statements"]), item.get("updated") or 0), reverse=True)
    return {
        "path": book.profile_path,
        "events_path": book.events_path,
        "min_samples": min_samples,
        "enabled": bool(raw.get("profile_learning", True)),
        "count": sum(1 for item in rows if item["statements"]),
        "chats": _chat_index(),
        "people": _people_index(),
        "items": rows,
    }


def profile_feedback(payload):
    book = profile_book()
    key = profile_key(str(payload.get("key") or ""))
    text = str(payload.get("text") or "").strip()
    if not key or not text:
        raise ValueError("要说明是哪条会话、补充什么")
    book.feedback(key, text, mute=str(payload.get("mute") or ""))
    book.refresh(key)
    return read_profile()


def forget_profile(payload):
    """删掉某条会话的了解，不动原始事件。"""
    key = profile_key(str(payload.get("key") or ""))
    if not key:
        raise ValueError("缺少会话 key")
    book = profile_book()
    try:
        with open(book.profile_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if key in data:
        data.pop(key, None)
        book._save(data)
    return read_profile()


def clear_memory():
    path = memory_path()
    with _write_lock:
        MemoryStore(path).clear()
    return read_memory()


# ---------------------------------------------------------------- 控制端提醒与媒体


def normalized_config():
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    # WXBOT_STATE_DIR 是 GUI 的隔离开关；默认媒体目录也要跟着它走，
    # 否则临时验证会偷偷列正式目录下的 control_inbox。
    state = state_dir()
    cfg["state_dir"] = state if os.path.isabs(state) else os.path.join(ROOT, state)
    return cfg


def _schedule_book():
    return ScheduleBook(os.path.join(state_dir(), "schedules.json"))


def _inside_path(root, path):
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:
        return False


def read_schedule(include_done=True, limit=MAX_SCHEDULE_ITEMS):
    """读取提醒列表，按到期时间排序并限制返回数量。

    提醒由 bot.py 的后台线程执行。面板只读写同一个 schedules.json，
    不启动第二套执行器，也不会把 pending 改成 claimed。
    """
    book = _schedule_book()
    all_items = book.list(include_done=True)
    pending = sum(
        1 for row in all_items if row.get("status") in ("pending", "claimed")
    )
    items = all_items
    if not include_done:
        items = [row for row in items if row.get("status") in ("pending", "claimed")]
    # 待发送的排前面（按到期时间），已结束的按最近更新倒序。
    active = sorted(
        (row for row in items if row.get("status") in ("pending", "claimed")),
        key=lambda row: row.get("due") or 0,
    )
    done = sorted(
        (row for row in items if row.get("status") not in ("pending", "claimed")),
        key=lambda row: row.get("updated") or row.get("due") or 0,
        reverse=True,
    )
    items = active + done
    limit = max(1, min(MAX_SCHEDULE_ITEMS, int(limit or MAX_SCHEDULE_ITEMS)))
    total = len(items)
    items = items[:limit]
    return {
        "ok": True,
        "path": os.path.join(state_dir(), "schedules.json"),
        "items": items,
        "count": len(items),
        "total": total,
        "pending": pending,
        "limited": total > limit,
    }


def read_media():
    """只列控制媒体根目录的直接文件；不递归、不跟出根目录。"""
    cfg = normalized_config()
    root = control_mod.media_root(cfg)
    real_root = os.path.realpath(root)
    files = []
    error = ""
    try:
        with os.scandir(real_root) as entries:
            for entry in entries:
                if len(files) >= MAX_MEDIA_FILES:
                    break
                try:
                    # 不跟随符号链接：目录内一个指向外部的链接也不能把外部路径列出来。
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    path = os.path.realpath(entry.path)
                    if not _inside_path(real_root, path) or not os.path.isfile(path):
                        continue
                    stat = os.stat(path)
                    name = os.path.basename(path)
                    if not name:
                        continue
                    files.append({
                        "name": name,
                        "bytes": int(stat.st_size),
                        "ext": os.path.splitext(name)[1].lower(),
                        "mtime": int(stat.st_mtime),
                    })
                except (OSError, ValueError):
                    continue
    except OSError as exc:
        error = str(exc)
    files.sort(key=lambda item: (-item["mtime"], item["name"].lower()))
    return {
        "ok": not error,
        "dir": real_root,
        "files": files,
        "count": len(files),
        "bytes": sum(item["bytes"] for item in files),
        "max_image_mb": cfg["control_max_image_mb"],
        "max_file_mb": cfg["control_max_file_mb"],
        "limited": len(files) >= MAX_MEDIA_FILES,
        "error": error,
    }


def schedule_action(payload):
    """GUI 的提醒写操作；参数校验复用 ScheduleBook 的边界。"""
    action = str(payload.get("action") or "list").strip().lower()
    if action == "list":
        return read_schedule(include_done=bool(payload.get("all", True)))
    book = _schedule_book()
    if action == "add":
        targets = payload.get("targets")
        if isinstance(targets, str):
            targets = [targets]
        if not isinstance(targets, list):
            raise ValueError("targets 必须是数组")
        try:
            item = book.add(
                targets,
                payload.get("text"),
                payload.get("when"),
                source="gui",
            )
        except ScheduleError as error:
            raise ValueError(str(error)) from error
        result = read_schedule()
        result["item"] = item
        return result
    if action == "cancel":
        task_id = str(payload.get("id") or "").strip()
        try:
            cancelled = book.cancel(task_id)
        except ScheduleError as error:
            raise ValueError(str(error)) from error
        if not cancelled:
            raise ValueError("没有找到可取消的提醒（只有 pending/claimed 能取消）")
        result = read_schedule()
        result["id"] = task_id
        return result
    raise ValueError("action 只能是 list、add 或 cancel")


def schedule_summary():
    data = read_schedule()
    return {
        "pending": data["pending"],
        "count": data["count"],
        "path": data["path"],
    }


def media_summary():
    data = read_media()
    return {
        "dir": data["dir"],
        "count": data["count"],
        "bytes": data["bytes"],
        "max_image_mb": data["max_image_mb"],
        "max_file_mb": data["max_file_mb"],
    }


# ---------------------------------------------------------------- 后台任务


def read_tasks(include_all=True):
    """Read the queue shared with dsh-onebot-control; GUI never executes it."""
    if include_all:
        return tasks_mod.summary(state_dir())
    items = tasks_mod.list_tasks(state_dir(), include_all=False)
    return {
        "ok": True,
        "items": items,
        "active": sum(
            1 for task in items if task.get("state") in tasks_mod.ACTIVE_STATES
        ),
        "total": len(items),
        "root": tasks_mod.task_root(state_dir()),
    }


def read_task(task_id):
    return {"ok": True, "task": tasks_mod.detail(state_dir(), task_id)}


def task_action(payload):
    action = str((payload or {}).get("action") or "").strip().lower()
    if action == "dispatch":
        task = tasks_mod.dispatch(
            state_dir(),
            payload.get("title"),
            payload.get("instructions"),
        )
        return {"ok": True, "task": task, "message": "已加入共享队列，由 DSH 插件执行"}
    if action == "cancel":
        task = tasks_mod.cancel(state_dir(), payload.get("id"))
        return {"ok": True, "task": task, "message": "已请求取消"}
    raise ValueError("action 只能是 dispatch 或 cancel")


def _admin_transport():
    """构造只用于管理员通知的发送器；测试可替换这个函数。"""
    cfg = normalized_config()
    return OneBotTransport(
        cfg["onebot"],
        cfg["token"],
        timeout_seconds=min(12, cfg["send_timeout_seconds"]),
    )


def notify_admin(payload):
    """向配置里的 admin_target 发一条测试通知。

    目标永远来自 bot_config.json，浏览器只能提供正文。这样即使页面被
    跨站脚本诱导，也不能把通知改发到别的会话。
    """
    text = str((payload or {}).get("text") or "").strip()
    if not text:
        raise ValueError("通知内容不能为空")
    if "\n" in text or "\r" in text:
        raise ValueError("通知必须是一行")
    if len(text) > control_mod.MAX_TEXT_CHARS:
        raise ValueError(f"通知超过 {control_mod.MAX_TEXT_CHARS} 字上限")
    cfg = normalized_config()
    target = str(cfg.get("admin_target") or "").strip()
    if target.startswith(("group:", "user:")):
        target = target.split(":", 1)[1].strip()
    if not target:
        raise ValueError("管理员目标未配置（admin_target）")
    outcome = _admin_transport().send(
        target,
        text,
        confirm_seconds=min(8.0, cfg["echo_confirm_seconds"]),
    )
    result = outcome.as_dict()
    result.update({"ok": bool(outcome.ok), "target": target, "text": text[:80]})
    return result


# ---------------------------------------------------------------- 表情包词典


def sticker_book_path():
    return os.path.join(state_dir(), "sticker_book.json")


def read_stickers():
    from botlib.stickers import StickerBook

    path = sticker_book_path()
    book = StickerBook(path)
    rows = book.entries()
    # 最新的在前更好看；book.entries 按写入顺序，这里反向。
    rows.reverse()
    return {"ok": True, "path": path, "count": book.count(), "entries": rows}


def correct_sticker(payload):
    from botlib.stickers import StickerBook

    key = str((payload or {}).get("key") or "").strip()
    description = str((payload or {}).get("description") or "").strip()
    if not key or not description:
        raise ValueError("key 与 description 不能为空")
    with _write_lock:
        book = StickerBook(sticker_book_path())
        entry = book.correct(key, description)
    out = read_stickers()
    out["entry"] = entry
    out["message"] = f"已更新并锁定表情包说明（{description[:24]}）"
    return out


# ---------------------------------------------------------------- 分群组提示词


def prompts_path():
    return os.path.join(state_dir(), "group_prompts.json")


def _chat_index():
    """会话清单，带上群名，给提示词面板做下拉。

    把台账里出现过的会话直接搬过来，省得用户手抄 19 位的群 id。
    """
    book = name_book()
    items = []
    seen = set()
    for item in transcript_mod.index(state_dir()):
        # 私聊的 key 是 user:<wxid>：台账里记的名字可能是几天前写的 wxid，
        # 现在学到了名字就换成名字，界面和提示词面板才一致。
        name = item.get("name") or item["key"]
        key = item["key"]
        if key.startswith("user:"):
            name = book.resolve(key[5:], name)
        items.append(
            {
                "key": key,
                "name": name,
                "chat_type": item.get("chat_type") or "private",
                "last_ts": item.get("last_ts") or 0,
            }
        )
        seen.add(key)
    # 台账只记「触发过回复」的窗口；群里没 @ bot 的消息、撤回原文和导入的
    # 历史都只在档案里。不把档案里的会话补进来，界面会显示「还没有对话」，
    # 关系图/话题/导出也跟着选不到会话。
    try:
        for row in brain().chat_index(limit=200):
            key = str(row.get("key") or "")
            if not key or key in seen:
                continue
            name = str(row.get("name") or key)
            if key.startswith("user:"):
                name = book.resolve(key[5:], name)
            items.append({
                "key": key,
                "name": name,
                "chat_type": "group" if key.startswith("group:") else "private",
                "last_ts": row.get("last_ts") or 0,
            })
            seen.add(key)
    except Exception:
        pass
    items.sort(key=lambda item: item.get("last_ts") or 0, reverse=True)
    return items


def _people_index():
    """人名清单，给"补充一条了解"做下拉。

    了解是按人存的（user:<wxid>），和会话不是一回事：一个群里两个人
    就有两份了解。名单从 events.jsonl 里扫出来，带上学到的最新昵称。
    """
    people, seen = [], set()
    book = profile_book()
    names_book = name_book()
    names = {}
    for key, value in book.stats().items():
        if value.get("name"):
            names[key] = value["name"]
    try:
        with open(book.events_path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                key = row.get("p") or ""
                if not key or key in seen:
                    continue
                seen.add(key)
                names.setdefault(key, row.get("s") or key)
                people.append({"key": key, "name": names[key], "last_ts": row.get("t") or 0})
    except OSError:
        pass
    # 只有了解、没有原始记录时（被 purge 过）也要能选到。
    for key, name in names.items():
        if key not in seen:
            people.append({"key": key, "name": name, "last_ts": 0})
    # 名字以 names.json 为准（可能刚在「谁是谁」里手动补过）。
    for person in people:
        key = person["key"]
        if key.startswith("user:"):
            person["name"] = names_book.resolve(key[5:], person["name"] or key)
    people.sort(key=lambda item: item["last_ts"], reverse=True)
    return people


def read_prompts():
    book = prompts_mod.PromptBook(prompts_path())
    entries = book.items()
    raw = read_config()
    default_persona = config_mod.normalize(raw, base_dir=ROOT).get("persona") or ""
    return {
        "path": prompts_path(),
        "count": len(entries),
        "entries": entries,
        "chats": _chat_index(),
        "default_persona": default_persona,
    }


def save_prompt(payload):
    key = str(payload.get("key") or "").strip()
    if not key:
        raise ValueError("先选一个群或私聊")
    book = prompts_mod.PromptBook(prompts_path())
    saved = book.save(
        key,
        persona=str(payload.get("persona") or ""),
        extra=str(payload.get("extra") or ""),
    )
    result = read_prompts()
    result["saved"] = saved
    result["saved_key"] = prompts_mod.normalize_key(key)
    return result


def delete_prompt(payload):
    key = str(payload.get("key") or "").strip()
    if not key:
        raise ValueError("先选一个群或私聊")
    book = prompts_mod.PromptBook(prompts_path())
    removed = book.delete(key)
    result = read_prompts()
    result["removed"] = removed
    return result


# ---------------------------------------------------------------- 试发


def test_send(target, text, is_group, at_self, media=None, parts=None):
    """把一条消息真正发到微信。档案回放和「连通测试」共用这一条路径。"""
    raw = read_config()
    cfg = config_mod.normalize(raw, base_dir=ROOT)
    from botlib.transport import OneBotTransport

    # 界面上等 40 秒会被当成卡死；试发只用来确认链路，超时收窄。
    transport = OneBotTransport(
        cfg["onebot"], cfg["token"], timeout_seconds=min(12, cfg["send_timeout_seconds"])
    )
    at_list = [cfg["bot_wxid"]] if (is_group and at_self and cfg["bot_wxid"]) else []
    # 媒体和组合发送走控制层：它已经有"只读 control_media_dir、校验扩展名大小"
    # 那套边界，GUI 不该另写一份。
    if media or parts:
        from botlib import control as control_mod

        headers = {"Authorization": "Bearer " + str(cfg.get("control_token") or "")}
        payload = {"target": target}
        if parts:
            payload["parts"] = parts
        else:
            payload.update(media or {})
            if text:
                payload["text"] = text
        raw_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            return control_mod.send(cfg, headers, raw_body, transport)
        except control_mod.ControlError as error:
            return {"ok": False, "state": "failed", "detail": str(error)}
    outcome = transport.send(
        target,
        text,
        at_list=at_list,
        confirm_seconds=min(8.0, cfg["echo_confirm_seconds"]),
    )
    return outcome.as_dict()


def resend_archived(payload):
    """把档案里的一条消息重新发回原会话。媒体走 base64，避免暴露任意路径。"""
    try:
        event_id = int(payload.get("id") or 0)
    except (TypeError, ValueError):
        event_id = 0
    if not event_id:
        return {"ok": False, "error": "缺少档案 id"}
    store = brain()
    item = store.event(event_id)
    if not item:
        return {"ok": False, "error": "这条档案不存在"}
    chat_key = item.get("chat_key") or ""
    chat_type = item.get("chat_type") or ""
    text = item.get("text") or ""
    media_kind = item.get("media_kind") or ""
    key = str(chat_key or "")
    is_group = key.startswith("group:") or chat_type == "group"
    target = key.split(":", 1)[1] if ":" in key else key
    if not target:
        return {"ok": False, "error": "档案里没有可发送的会话"}
    if media_kind in ("image", "sticker"):
        path = store.blob_path(event_id)
        if not path:
            return {"ok": False, "error": "这条消息没有可回发的原图"}
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError as error:
            return {"ok": False, "error": f"读原图失败：{error}"}
        cfg = config_mod.normalize(read_config(), base_dir=ROOT)
        transport = OneBotTransport(cfg["onebot"], cfg["token"], timeout_seconds=12)
        outcome = transport.send_media(
            target, image_base64=base64.b64encode(data).decode("ascii")
        )
        return outcome.as_dict()
    body = str(text or "").strip()
    if not body:
        return {"ok": False, "error": "这条档案没有正文"}
    return test_send(target, body[:2000], is_group, False)


def probe_model():
    raw = read_config()
    cfg = config_mod.normalize(raw, base_dir=ROOT)
    from botlib import llm

    started = time.time()
    reply = llm.complete(
        cfg=cfg,
        messages=[
            {"role": "system", "content": "只回复两个字：收到"},
            {"role": "user", "content": "连通测试"},
        ],
        timeout=20,
    )
    return {"ok": True, "ms": int((time.time() - started) * 1000), "reply": reply[:120]}


def probe_local_model():
    """检测本机 Ollama / LM Studio：服务是否在线、有哪些模型。

    不调用模型，只打 /models，避免在 7B 模型上白等 30 秒。
    """
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    base = str(cfg.get("local_api_base") or "http://127.0.0.1:11434/v1").rstrip("/")
    url = base + "/models"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": "Bearer " + str(cfg.get("local_api_key") or "local"),
            "Accept": "application/json",
        },
    )
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        return {
            "ok": False,
            "error": f"本机服务返回 {error.code}，可能不是 OpenAI 兼容模式",
            "api_base": base,
        }
    except Exception as error:
        return {
            "ok": False,
            "error": f"连不上 {base}：{error}",
            "api_base": base,
            "hint": "Ollama 用 `ollama serve` 启动；LM Studio 要打开 Local Server。",
        }
    models = []
    for row in payload.get("data") or []:
        if isinstance(row, dict):
            name = str(row.get("id") or "").strip()
            if name:
                models.append(name)
    return {
        "ok": True,
        "api_base": base,
        "models": models[:40],
        "current": str(cfg.get("local_model") or ""),
        "ms": int((time.time() - started) * 1000),
    }


def read_voices(payload=None):
    """列出 TTS 音色。payload 可以覆盖未保存的表单值，方便边改边试。"""
    cfg = _config_with_overrides(payload)
    from botlib import voiceout

    try:
        voices = voiceout.list_voices(cfg)
    except voiceout.VoiceError as error:
        return {"ok": False, "error": str(error), "available": _tts_state(cfg)}
    return {"ok": True, "voices": voices, "available": _tts_state(cfg)}


def test_voice(payload=None):
    """合成一段示例语音，返回时长与后端，不发送到微信。"""
    payload = payload or {}
    cfg = _config_with_overrides(payload)
    from botlib import voiceout

    text = str(payload.get("text") or "这是一条语音测试，听得到我吗？").strip()
    try:
        audio = voiceout.synthesize(text, cfg)
    except voiceout.VoiceError as error:
        return {"ok": False, "error": str(error), "available": _tts_state(cfg)}
    # 直接把 wav 给浏览器：<audio> 能原生播 pcm 包装后的 wav。
    import base64 as _b64

    wav = voiceout.wav_header(_b64.b64decode(audio["base64"]))
    return {
        "ok": True,
        "seconds": audio["seconds"],
        "backend": audio["backend"],
        "truncated": audio["truncated"],
        "spoken": audio["spoken"],
        "wav_base64": _b64.b64encode(wav).decode("ascii"),
    }


def clone_from_request(handler, payload):
    """处理一次克隆请求：上传文件优先，否则用服务端已有的微信语音。

    GUI 只允许本机访问，但上传内容仍然当成不可信输入：大小、扩展名、能否
    解码都在 voiceclone 里过一遍，绝不用客户端给的文件名拼路径。
    """
    from botlib import voiceclone

    cfg = _config_with_overrides(payload)
    name = str(payload.get("name") or "").strip()
    language = str(payload.get("language") or "zh").strip() or "zh"
    source = str(payload.get("source") or "upload").strip().lower()

    tempfile_path = ""
    try:
        if source == "wechat":
            # 只接受列表里真实存在的文件，不接受客户端提交任意路径。
            wanted = str(payload.get("file") or "").strip()
            matches = [
                item for item in voiceclone.wechat_voice_samples(limit=500, root=ROOT)
                if item["name"] == wanted
            ]
            if not matches:
                return {"ok": False, "error": "找不到这条微信语音，可能已被清理"}
            path = matches[0]["path"]
        else:
            upload = payload.get("file")
            if not isinstance(upload, dict) or not upload.get("data"):
                return {"ok": False, "error": "没有收到音频文件"}
            suffix = os.path.splitext(str(upload.get("filename") or ""))[1].lower()
            if suffix not in voiceclone.ALLOWED_SUFFIXES:
                return {
                    "ok": False,
                    "error": "不支持的格式 %s，用 wav/mp3/m4a/ogg/amr 等" % (suffix or "（无扩展名）"),
                }
            data = upload["data"]
            if len(data) > voiceclone.MAX_UPLOAD_BYTES:
                return {"ok": False, "error": "文件超过 40MB，先剪一段 10–30 秒的"}
            handle, tempfile_path = tempfile.mkstemp(prefix="wxbot-upload-", suffix=suffix)
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            path = tempfile_path

        result = voiceclone.clone_voice(cfg, path, name, language=language)
        result["ok"] = True
        return result
    except voiceclone.CloneError as error:
        return {"ok": False, "error": str(error)}
    finally:
        if tempfile_path:
            try:
                os.unlink(tempfile_path)
            except OSError:
                pass


def _config_with_overrides(payload):
    """把界面里还没保存的 TTS 字段合并进来，避免"改完要先存才能试"。"""
    raw = dict(read_config())
    if isinstance(payload, dict):
        # 按 payload 遍历，不是按已存配置遍历：新装的 bot_config.json 往往只写了
        # 几个键，按 raw 遍历会让界面上填的 TTS 参数一个都传不进来。
        for key, value in payload.items():
            if key.startswith("tts_") and value not in (None, ""):
                raw[key] = value
        for key in ("voice_reply", "voice_reply_mode"):
            if payload.get(key) is not None:
                raw[key] = payload[key]
    return config_mod.normalize(raw, base_dir=ROOT)


def _tts_state(cfg):
    from botlib import voiceout

    ok, detail = voiceout.tts_available(cfg)
    return {"ok": ok, "detail": detail}


def voice_profiles_path():
    return os.path.join(state_dir(), "voice_profiles.json")


def read_voice_profiles():
    """会话 ↔ 音色绑定，附带会话列表方便界面直接选。"""
    from botlib import voiceprofiles as voiceprofiles_mod

    book = voiceprofiles_mod.VoiceBook(voice_profiles_path())
    entries = []
    chats = {item["key"]: item for item in _chat_index()}
    for key, value in sorted(book.items().items()):
        chat = chats.get(key) or {}
        entries.append({
            "key": key,
            "name": chat.get("name") or key,
            "voice_id": value.get("voice_id"),
            "voice_name": value.get("name") or "",
        })
    return {
        "ok": True,
        "path": voice_profiles_path(),
        "entries": entries,
        "chats": list(chats.values()),
    }


def save_voice_profile(payload):
    from botlib import voiceprofiles as voiceprofiles_mod

    book = voiceprofiles_mod.VoiceBook(voice_profiles_path())
    action = str(payload.get("action") or "save")
    key = str(payload.get("key") or "").strip()
    if action == "read":
        return read_voice_profiles()
    if action == "remove":
        book.remove(key)
        return read_voice_profiles()
    try:
        book.save(key, payload.get("voice_id"), payload.get("voice_name") or "")
    except ValueError as error:
        return {"ok": False, "error": str(error)}
    return read_voice_profiles()


def list_wechat_voices(payload=None):
    """列微信里收到的语音，作为克隆样本候选。"""
    from botlib import voiceclone

    limit = 50
    if isinstance(payload, dict):
        try:
            limit = max(1, min(200, int(payload.get("limit") or 50)))
        except (TypeError, ValueError):
            pass
    items = voiceclone.wechat_voice_samples(limit=limit, root=ROOT)
    out = []
    for item in items:
        row = dict(item)
        try:
            row["info"] = voiceclone.inspect_audio(item["path"])
            row["usable"] = not voiceclone._judge(row["info"])
        except Exception as error:
            row["info"] = None
            row["usable"] = False
            row["error"] = str(error)
        # 路径是本地绝对路径，界面只需要名字和指标；不能把整条路径写进页面。
        row.pop("path", None)
        out.append(row)
    return {"ok": True, "items": out, "dir": os.path.join(ROOT, "onebot_release", "onebot", "audio")}


def preview_wechat_voice(payload):
    """把一条微信语音转成 WAV 给浏览器试听（不发送、不克隆）。"""
    from botlib import voiceclone

    wanted = str((payload or {}).get("file") or "").strip()
    if not wanted:
        return {"ok": False, "error": "缺少文件名"}
    matches = [
        item for item in voiceclone.wechat_voice_samples(limit=500, root=ROOT)
        if item["name"] == wanted
    ]
    if not matches:
        return {"ok": False, "error": "找不到这条语音，可能已被清理"}
    try:
        data = voiceclone.preview_wav(matches[0]["path"])
    except voiceclone.CloneError as error:
        return {"ok": False, "error": str(error)}
    import base64 as _b64

    return {"ok": True, "wav_base64": _b64.b64encode(data).decode("ascii")}


def voice_weekly(payload=None):
    """语音周报：最近 N 天的语音使用量。"""
    from botlib import weekly

    days = 7
    if isinstance(payload, dict):
        try:
            days = max(1, min(30, int(payload.get("days") or 7)))
        except (TypeError, ValueError):
            pass
    report = weekly.collect(state_dir(), days=days)
    names = {item["key"]: item.get("name") or item["key"] for item in _chat_index()}
    report["text"] = weekly.render_text(report, names)
    return {"ok": True, "report": report}


def voiceprints_path():
    return os.path.join(state_dir(), "voiceprints.json")


def read_voiceprints():
    from botlib import voiceprint

    book = voiceprint.VoiceBook(voiceprints_path())
    return {
        "ok": True,
        "available": voiceprint.available(ROOT),
        "model_url": voiceprint.MODEL_URL,
        "items": [
            {
                "name": name,
                "wxid": (value.get("wxid") or ""),
                "updated": value.get("updated") or 0,
            }
            for name, value in sorted(book.items().items())
        ],
    }


def voiceprint_action(payload):
    """声纹注册/删除/下载模型。注册只接受微信语音列表里的文件。"""
    from botlib import voiceprint
    from botlib import voiceclone

    action = str((payload or {}).get("action") or "read")
    if action == "read":
        return read_voiceprints()
    if action == "download":
        try:
            voiceprint.download_model(ROOT, log=print)
        except voiceprint.VoiceprintError as error:
            return {"ok": False, "error": str(error)}
        return read_voiceprints()

    book = voiceprint.VoiceBook(voiceprints_path())
    if action == "remove":
        book.remove(payload.get("name"))
        return read_voiceprints()
    if action == "enroll":
        name = str(payload.get("name") or "").strip()
        wanted = str(payload.get("file") or "").strip()
        if not name:
            return {"ok": False, "error": "先给这个声音起个名字"}
        matches = [
            item for item in voiceclone.wechat_voice_samples(limit=500, root=ROOT)
            if item["name"] == wanted
        ]
        if not matches:
            return {"ok": False, "error": "找不到这条语音，可能已被清理"}
        try:
            cfg = _config_with_overrides(payload)
            vector = voiceprint.embed(cfg, matches[0]["path"], ROOT)
            book.enroll(name, vector, payload.get("wxid") or "")
        except (voiceprint.VoiceprintError, ValueError) as error:
            return {"ok": False, "error": str(error)}
        return read_voiceprints()
    return {"ok": False, "error": "未知操作 " + action}


# ---------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = "wxbot-gui/" + version_mod.read()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_file(INDEX_PATH, "text/html; charset=utf-8")
        elif path == "/app.css":
            # 控制台外壳样式单独一个文件：改版式时不用碰那 7000 行的旧样式，
            # 也方便桌面壳按版本号做缓存校验。
            self._send_file(APP_CSS_PATH, "text/css; charset=utf-8")
        elif path == "/shell.js":
            self._send_file(APP_JS_PATH, "text/javascript; charset=utf-8")
        elif path == "/overview":
            self._json(read_overview())
        elif path.startswith("/api/") and not self._trusted():
            self._json({"ok": False, "error": "forbidden origin"}, 403)
        elif path == "/api/state":
            # 只探一次健康：config_view 和 probe 都要它，重复请求会让本地接口
            # 在高频刷新时白白多打一轮。
            probed = dict(probe.collect(read_config()), mute=read_mute())
            health = ((probed.get("components") or {}).get("bot") or {}).get("health")
            self._json(
                {
                    "config": config_view(health),
                    "probe": probed,
                    "memory": read_memory(),
                    "brain": brain_summary(),
                    "followups": read_followups(),
                    "watches": read_watches(),
                    "facts": read_facts(),
                    "profile": read_profile(),
                    "names": read_names(),
                    "stickers": read_stickers(),
                    "prompts": read_prompts(),
                    "schedule": schedule_summary(),
                    "media": media_summary(),
                    "runtime": runtime_view(),
                    "autostart": _autostart_enabled(),
                    "updates": updates_mod.status(),
                }
            )
        elif path == "/api/schedule":
            self._json(read_schedule())
        elif path == "/api/brain":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            text = str((query.get("q") or [""])[0])[:300]
            chat = str((query.get("chat") or [""])[0])[:200]
            kind = str((query.get("kind") or [""])[0])[:20]
            try:
                limit = int((query.get("limit") or ["40"])[0])
            except ValueError:
                limit = 40
            if kind == "voice":
                items = insight_mod.voice_search(
                    brain(), text, chat_key=chat, limit=max(1, min(200, limit))
                )
            elif kind == "sticker":
                items = insight_mod.sticker_search(
                    brain(), text, chat_key=chat, limit=max(1, min(200, limit))
                )
            else:
                items = brain().search(
                    text, chat_key=chat, kind=kind, limit=max(1, min(200, limit)),
                    max_chars=600,
                )
            self._json(
                {
                    "ok": True,
                    "stats": brain().stats(),
                    "items": items,
                }
            )
        elif path == "/api/brain/image":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                event_id = int((query.get("id") or ["0"])[0])
            except ValueError:
                event_id = 0
            path = brain().blob_path(event_id) if event_id else ""
            if not path:
                self._json({"ok": False, "error": "没有这张存档图"}, 404)
            else:
                kind = "image/png" if path.endswith(".png") else (
                    "image/gif" if path.endswith(".gif") else (
                        "image/webp" if path.endswith(".webp") else "image/jpeg"
                    )
                )
                self._send_file(path, kind)
        elif path == "/api/followups":
            self._json(read_followups())
        elif path == "/api/insights":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                days = int((query.get("days") or ["7"])[0])
            except ValueError:
                days = 7
            self._json(read_insights(days))
        elif path == "/api/brain/person":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            name = str((query.get("name") or [""])[0]).strip()[:60]
            use_model = str((query.get("model") or ["0"])[0]) == "1"
            if not name:
                self._json({"ok": False, "error": "缺少姓名"}, 400)
            else:
                self._json(read_person(name, use_model=use_model))
        elif path == "/api/brain/timeline":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                event_id = int((query.get("id") or ["0"])[0])
            except ValueError:
                event_id = 0
            self._json(read_timeline(event_id) if event_id else {
                "ok": False, "error": "缺少档案 id"
            })
        elif path == "/api/watches":
            self._json(read_watches())
        elif path == "/api/facts":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            subject = str((query.get("name") or [""])[0]).strip()[:40]
            self._json(read_facts(subject))
        elif path == "/api/morning":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            use_model = str((query.get("model") or ["0"])[0]) == "1"
            try:
                self._json(build_morning_preview(use_model))
            except Exception as error:
                self._json({"ok": False, "error": str(error)[:200]}, 500)
        elif path == "/api/radar":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                hours = int((query.get("hours") or ["24"])[0])
            except ValueError:
                hours = 24
            self._json(read_radar(hours))
        elif path == "/api/inbox":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                hours = int((query.get("hours") or ["48"])[0])
            except ValueError:
                hours = 48
            self._json(read_inbox(hours))
        elif path == "/api/graph":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                days = int((query.get("days") or ["14"])[0])
            except ValueError:
                days = 14
            self._json(read_graph(chat_key, days))
        elif path == "/api/export":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                days = int((query.get("days") or ["7"])[0])
            except ValueError:
                days = 7
            redact = str((query.get("redact") or ["1"])[0]) != "0"
            fmt = str((query.get("format") or ["md"])[0])
            self._json(export_chat(chat_key, days=days, redact=redact, fmt=fmt))
        elif path == "/api/calendar.ics":
            body, count = ics_mod.build(
                read_followups(200).get("items") or [],
                read_schedule(include_done=False).get("items") or [],
                now=time.time(),
            )
            payload = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/calendar; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header(
                "Content-Disposition",
                'attachment; filename="wxbot-calendar.ics"',
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Event-Count", str(count))
            self._security_headers()
            self.end_headers()
            self.wfile.write(payload)
        elif path == "/api/threads":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                hours = int((query.get("hours") or ["6"])[0])
            except ValueError:
                hours = 6
            self._json(read_threads(chat_key, hours))
        elif path == "/api/links":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                days = int((query.get("days") or ["30"])[0])
            except ValueError:
                days = 30
            self._json(read_links(days, chat_key))
        elif path == "/api/decisions":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            keyword = str((query.get("q") or [""])[0]).strip()[:40]
            try:
                days = int((query.get("days") or ["90"])[0])
            except ValueError:
                days = 90
            self._json(read_decisions(days, chat_key, keyword))
        elif path == "/api/faq":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                days = int((query.get("days") or ["180"])[0])
            except ValueError:
                days = 180
            self._json(read_faq(days, chat_key))
        elif path == "/api/kb":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            self._json(read_kb(chat_key))
        elif path == "/api/docs":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                limit = int((query.get("limit") or ["60"])[0])
            except ValueError:
                limit = 60
            self._json(read_docs(limit))
        elif path == "/api/trace":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                limit = int((query.get("limit") or ["40"])[0])
            except ValueError:
                limit = 40
            self._json(read_trace(limit))
        elif path == "/api/polls":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                days = int((query.get("days") or ["7"])[0])
            except ValueError:
                days = 7
            self._json(read_polls(chat_key, days))
        elif path == "/api/minutes":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                hours = int((query.get("hours") or ["3"])[0])
            except ValueError:
                hours = 3
            use_model = str((query.get("model") or ["0"])[0]) == "1"
            self._json(build_minutes(chat_key, max(1, min(168, hours)), use_model))
        elif path == "/api/replay":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                hours = int((query.get("hours") or ["0"])[0])
            except ValueError:
                hours = 0
            self._json(read_replay(chat_key, max(0, min(168, hours))))
        elif path == "/api/timeline/bounds":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            self._json(read_timeline_bounds(chat_key))
        elif path == "/api/timeline/window":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                center = int((query.get("center") or ["0"])[0])
            except ValueError:
                center = 0
            try:
                before = int((query.get("before") or ["12"])[0])
            except ValueError:
                before = 12
            try:
                after = int((query.get("after") or ["12"])[0])
            except ValueError:
                after = 12
            self._json(read_timeline_window(
                chat_key,
                center=max(0, center),
                before=max(0, min(100, before)),
                after=max(0, min(100, after)),
            ))
        elif path == "/api/weekly":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            self._json(read_group_weekly(chat_key))
        elif path == "/api/guide":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            self._json(read_guide(chat_key))
        elif path == "/api/agenda":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                days = int((query.get("days") or ["7"])[0])
            except ValueError:
                days = 7
            self._json(read_agenda(chat_key, days))
        elif path == "/api/bulletin":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            try:
                days = int((query.get("days") or ["7"])[0])
            except ValueError:
                days = 7
            try:
                self._json(read_bulletin(chat_key, days))
            except Exception as error:
                self._json({"ok": False, "error": str(error)[:200]}, 500)
        elif path == "/api/slang":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            self._json(read_slang(chat_key))
        elif path == "/api/live-poll":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            self._json(read_live_poll(chat_key))
        elif path == "/api/live-roster":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat_key = str((query.get("key") or [""])[0])[:200]
            self._json(read_live_roster(chat_key))
        elif path == "/api/health":
            self._json(read_health())
        elif path == "/api/usage":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                days = int((query.get("days") or ["14"])[0])
            except ValueError:
                days = 14
            try:
                self._json(read_usage(days))
            except Exception as error:
                self._json({"ok": False, "error": str(error)[:200]}, 500)
        elif path == "/api/usage.csv":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                days = int((query.get("days") or ["90"])[0])
            except ValueError:
                days = 90
            payload = usage_csv(days).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header(
                "Content-Disposition", 'attachment; filename="wxbot-usage.csv"'
            )
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(payload)
        elif path == "/api/mute":
            self._json(read_mute())
        elif path == "/api/doctor":
            self._json(read_doctor())
        elif path == "/api/selftest":
            self._json(run_selftest())
        elif path == "/api/why":
            self._json(read_why())
        elif path == "/api/backups":
            self._json(read_backups())
        elif path == "/api/journal":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            day = str((query.get("day") or [""])[0]).strip()
            if day:
                self._json(read_journal_day(day))
            else:
                self._json(read_journal())
        elif path == "/api/digest":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            use_model = str((query.get("model") or ["0"])[0]) == "1"
            try:
                self._json(build_digest_preview(use_model))
            except Exception as error:
                self._json({"ok": False, "error": str(error)[:200]}, 500)
        elif path == "/api/media":
            self._json(read_media())
        elif path == "/api/tasks":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            task_id = str((query.get("id") or [""])[0]).strip()
            try:
                self._json(read_task(task_id) if task_id else read_tasks())
            except tasks_mod.TaskNotFound as error:
                self._json({"ok": False, "error": str(error)}, 404)
            except ValueError as error:
                self._json({"ok": False, "error": str(error)}, 400)
        elif path == "/api/log":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                lines = int((query.get("lines") or ["200"])[0])
            except ValueError:
                lines = 200
            self._json(read_log(max(20, min(2000, lines))))
        elif path == "/api/deploy":
            self._json(deploy.patch_status())
        elif path == "/api/send-status":
            # 只读探针：发送通道有没有 seed、下一步该做什么。
            # 不在这里真的发消息，避免刷新页面变成对好友的打扰。
            probed = probe.collect(read_config())
            platform = (probed or {}).get("platform") or ("windows" if IS_WINDOWS else "macos")
            self._json(probe.seed_guide(ROOT, platform))
        elif path == "/api/upgrade/plan":
            # 只读检查：是否干净、是不是 git 仓库、当前分支。
            # 真正的升级是 POST，并且必须带 confirm。
            self._json(updates_mod.upgrade_plan(ROOT))
        elif path == "/api/lifeos":
            self._json(read_lifeos())
        elif path == "/api/takeover":
            self._json(read_takeover())
        elif path == "/api/stickers":
            self._json(read_stickers())
        elif path == "/api/chats":
            # 带上实际读取的目录：界面直接显示出来，省得"这数据是哪来的"靠猜。
            # 验界面请用 WXBOT_STATE_DIR 指到临时目录，别往正式目录写测试数据。
            self._json(
                {
                    "ok": True,
                    "state_dir": state_dir(),
                    "override": bool(os.environ.get("WXBOT_STATE_DIR")),
                    # 走 _chat_index 而不是裸的 index()：它会把 user:<wxid>
                    # 换成学到的名字，否则这里永远显示 wxid。
                    "items": _chat_index(),
                }
            )
        elif path == "/api/chat":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            key = str((query.get("key") or [""])[0])
            try:
                limit = int((query.get("limit") or ["200"])[0])
            except ValueError:
                limit = 200
            if not key:
                self._json({"ok": False, "error": "缺少 key"}, 400)
            else:
                cap = max(20, min(1000, limit))
                rows = [
                    r for r in transcript_mod.read(state_dir(), key, cap * 2)
                    if str(r.get("role") or "") != "skip"
                ][-cap:]
                if not rows:
                    try:
                        brows = brain().recent(key, limit=cap)
                        rows = [
                            {
                                "ts": r.get("ts"),
                                "role": r.get("role") or "user",
                                "sender": r.get("sender") or "",
                                "text": r.get("text") or "",
                                "source": "brain",
                            }
                            for r in brows
                            if str(r.get("role") or "") != "skip"
                        ]
                    except Exception:
                        rows = []
                self._json(
                    {
                        "ok": True,
                        "key": key,
                        "items": rows,
                    }
                )
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        if not self._trusted():
            self._json({"ok": False, "error": "forbidden origin"}, 403)
            return
        path = urllib.parse.urlparse(self.path).path
        try:
            # 音色克隆需要一个真实的音频文件，走 multipart；其余接口都是 JSON。
            if path == "/api/voices/clone":
                payload = self._read_multipart()
            else:
                payload = self._read_json()
        except ValueError as error:
            self._json({"ok": False, "error": str(error)}, 400)
            return

        try:
            if path == "/api/config":
                self._json({"ok": True, "config": apply_config(payload)})
            elif path == "/api/control":
                action = str(payload.get("action") or "")
                handler = {
                    "start": start_bot,
                    "stop": stop_bot,
                    "restart": restart_bot,
                    "restart-stack": restart_stack,
                }.get(action)
                if handler is None:
                    self._json({"ok": False, "error": "未知操作 " + action}, 400)
                else:
                    self._json(handler())
            elif path == "/api/outbox/flush":
                self._json(flush_outbox())
            elif path == "/api/upgrade":
                if not bool(payload.get("confirm")):
                    self._json({
                        "ok": False,
                        "error": "升级会改动源码目录，需要二次确认",
                    }, 400)
                    return
                result = updates_mod.upgrade(ROOT, target="main")
                if result.get("ok") and not result.get("up_to_date"):
                    # 新代码只有在 bot 重启后才生效；这里不自动重启整条链路，
                    # 避免升级瞬间把微信/Gadget 一起打断。
                    result["restart"] = restart_bot()
                self._json(result)
            elif path == "/api/memory":
                action = str(payload.get("action") or "read")
                self._json(clear_memory() if action == "clear" else read_memory())
            elif path == "/api/brain":
                action = str(payload.get("action") or "")
                store = brain()
                if action == "import":
                    count = store.import_transcripts(state_dir(), log=print)
                    self._json({"ok": True, "imported": count, "stats": store.stats()})
                elif action == "prune":
                    raw = read_config()
                    count = store.prune(
                        ttl_days=raw.get("brain_ttl_days", 180),
                        max_mb=raw.get("brain_max_mb", 2000),
                        log=print,
                    )
                    self._json({"ok": True, "removed": count, "stats": store.stats()})
                elif action == "clear":
                    self._json({"ok": store.clear(), "stats": store.stats()})
                elif action == "resend":
                    self._json(resend_archived(payload))
                else:
                    self._json({"ok": False, "error": "未知操作"}, 400)
            elif path == "/api/docs":
                action = str(payload.get("action") or "")
                cache = _doc_cache()
                if action == "clear":
                    self._json({"ok": True, "removed": cache.clear(), "docs": read_docs()})
                elif action == "read":
                    self._json(read_doc_text(payload.get("key")))
                else:
                    self._json({"ok": False, "error": "未知操作"}, 400)
            elif path == "/api/followups":
                action = str(payload.get("action") or "")
                book = followups()
                item_id = str(payload.get("id") or "")
                if action == "forget":
                    self._json({"ok": book.forget(item_id), "followups": read_followups()})
                elif action == "done":
                    self._json({"ok": book.mark(item_id, "done"), "followups": read_followups()})
                elif action == "ask":
                    self._json(ask_followup_now(item_id))
                else:
                    self._json({"ok": False, "error": "未知操作"}, 400)
            elif path == "/api/watches":
                action = str(payload.get("action") or "list")
                book = watches()
                if action == "add":
                    terms = payload.get("terms")
                    if isinstance(terms, str):
                        terms = re.split(r"[,，\n]", terms)
                    if not isinstance(terms, list):
                        self._json({"ok": False, "error": "关键词必须是数组"}, 400)
                        return
                    entry = book.add(
                        str(payload.get("name") or ""),
                        terms,
                        chat_key=str(payload.get("chat_key") or ""),
                    )
                    if not entry:
                        self._json({"ok": False, "error": "至少填一个关键词"}, 400)
                    else:
                        self._json({"ok": True, "item": entry, "watches": read_watches()})
                elif action == "remove":
                    self._json({
                        "ok": book.remove(str(payload.get("id") or "")),
                        "watches": read_watches(),
                    })
                else:
                    self._json(read_watches())
            elif path == "/api/facts":
                action = str(payload.get("action") or "list")
                book = facts()
                if action == "forget":
                    self._json({
                        "ok": book.forget(str(payload.get("id") or "")),
                        "facts": read_facts(),
                    })
                elif action == "clear":
                    self._json({"ok": book.clear(), "facts": read_facts()})
                elif action == "add":
                    fact = {
                        "predicate": str(payload.get("predicate") or "备注")[:12],
                        "object": str(payload.get("object") or "").strip()[:40],
                        "confidence": 1.0,
                    }
                    if not fact["object"]:
                        self._json({"ok": False, "error": "内容不能为空"}, 400)
                    else:
                        entry = book.learn(
                            str(payload.get("subject") or "")[:40],
                            str(payload.get("chat_key") or ""),
                            fact,
                            source="手动添加",
                        )
                        self._json({
                            "ok": bool(entry),
                            "facts": read_facts(),
                        })
                else:
                    self._json(read_facts())
            elif path == "/api/backups":
                action = str(payload.get("action") or "list")
                if action == "restore":
                    self._json(restore_backup(payload.get("name")))
                else:
                    self._json(read_backups())
            elif path == "/api/faq":
                action = str(payload.get("action") or "")
                key = str(payload.get("key") or "").strip()
                state = faq_state()
                if action == "block" and key:
                    state.block(key)
                    self._json({"ok": True, "faq": read_faq()})
                elif action == "unblock" and key:
                    state.unblock(key)
                    self._json({"ok": True, "faq": read_faq()})
                elif action == "pin" and key:
                    state.pin(key, str(payload.get("answer") or ""))
                    self._json({"ok": True, "faq": read_faq()})
                else:
                    self._json({"ok": False, "error": "未知操作"}, 400)
            elif path == "/api/send-generated":
                chat_key = str(payload.get("chat_key") or "")[:200]
                text = str(payload.get("text") or "")
                kind = str(payload.get("kind") or "weekly")[:20]
                self._json(send_generated(chat_key, text, kind))
            elif path == "/api/slang":
                action = str(payload.get("action") or "")
                book = slangs()
                chat_key = str(payload.get("chat_key") or "")[:200]
                if action == "add":
                    term = str(payload.get("term") or "").strip()
                    body = str(payload.get("body") or "").strip()
                    item = book.learn(term, body, chat_key=chat_key, by="手动添加")
                    self._json({"ok": bool(item), "slang": read_slang(chat_key)})
                elif action == "forget":
                    self._json({
                        "ok": book.forget(str(payload.get("id") or "")),
                        "slang": read_slang(chat_key),
                    })
                else:
                    self._json({"ok": False, "error": "未知操作"}, 400)
            elif path == "/api/kb":
                action = str(payload.get("action") or "")
                book = knowledge()
                chat_key = str(payload.get("chat_key") or "")[:200]
                if action == "add":
                    title = str(payload.get("title") or "").strip()
                    body = str(payload.get("body") or "").strip()
                    if not body:
                        self._json({"ok": False, "error": "内容不能为空"}, 400)
                    else:
                        item = book.learn(title, body, chat_key=chat_key)
                        self._json({"ok": bool(item), "kb": read_kb(chat_key)})
                elif action == "forget":
                    self._json({
                        "ok": book.forget(str(payload.get("id") or "")),
                        "kb": read_kb(chat_key),
                    })
                elif action == "import":
                    raw = str(payload.get("text") or "")
                    rows = kb_mod.parse_announcement(raw)
                    if not rows:
                        self._json({"ok": False, "error": "没识别出条目"}, 400)
                    else:
                        count, _items = book.learn_many(rows, chat_key=chat_key)
                        self._json({
                            "ok": True,
                            "count": count,
                            "kb": read_kb(chat_key),
                        })
                else:
                    self._json({"ok": False, "error": "未知操作"}, 400)
            elif path == "/api/mute":
                action = str(payload.get("action") or "")
                book = commands_mod.MuteBook(os.path.join(state_dir(), "mute.json"))
                if action == "mute":
                    try:
                        minutes = int(payload.get("minutes") or 60)
                    except (TypeError, ValueError):
                        minutes = 60
                    book.mute(max(1, min(30 * 24 * 60, minutes)) * 60)
                elif action == "unmute":
                    book.unmute()
                self._json(read_mute())
            elif path == "/api/schedule":
                self._json(schedule_action(payload))
            elif path == "/api/tasks":
                self._json(task_action(payload))
            elif path == "/api/notify":
                result = notify_admin(payload)
                if not result.get("ok"):
                    result["error"] = result.get("detail") or "通知未送达"
                    self._json(result, 502)
                else:
                    self._json(result)
            elif path == "/api/profile":
                action = str(payload.get("action") or "read")
                if action == "feedback":
                    self._json({"ok": True, "profile": profile_feedback(payload)})
                elif action == "forget":
                    self._json({"ok": True, "profile": forget_profile(payload)})
                else:
                    self._json(read_profile())
            elif path == "/api/names":
                if str(payload.get("action") or "") == "contacts":
                    self._json({"ok": True, "names": sync_names_from_contacts(payload)})
                else:
                    self._json({"ok": True, "names": save_name(payload)})
            elif path == "/api/deploy":
                action = str(payload.get("action") or "")
                if action == "autostart":
                    from botlib import autostart as autostart_mod

                    enabled = bool(payload.get("enabled"))
                    ok, detail = (
                        autostart_mod.install() if enabled
                        else autostart_mod.uninstall()
                    )
                    self._json({"ok": ok, "enabled": autostart_mod.status(),
                                "detail": detail})
                    return
                if action == "autostart-status":
                    from botlib import autostart as autostart_mod

                    self._json({"ok": True, "enabled": autostart_mod.status()})
                    return
                if action == "patch":
                    self._json(deploy.make_patched_app(
                        source=str(payload.get("source") or ""),
                        name=str(payload.get("name") or "WeChat-Bot"),
                        bundle_id=str(payload.get("bundle_id") or ""),
                    ))
                elif action == "bundle":
                    self._json(deploy.build_bundle(
                        str(payload.get("target") or ""),
                        include_installer=bool(payload.get("installer", True)),
                    ))
                elif action == "all":
                    self._json(deploy.deploy_all())
                else:
                    self._json(deploy.patch_status())
            elif path == "/api/stickers":
                action = str(payload.get("action") or "read")
                if action == "clear":
                    with _write_lock:
                        try:
                            os.unlink(sticker_book_path())
                        except FileNotFoundError:
                            pass
                    self._json(read_stickers())
                elif action == "correct":
                    self._json(correct_sticker(payload))
                else:
                    self._json(read_stickers())
            elif path == "/api/prompts":
                action = str(payload.get("action") or "read")
                if action == "save":
                    self._json({"ok": True, "prompts": save_prompt(payload)})
                elif action == "delete":
                    self._json({"ok": True, "prompts": delete_prompt(payload)})
                else:
                    self._json({"ok": True, "prompts": read_prompts()})
            elif path == "/api/test-send":
                target = str(payload.get("target") or "").strip()
                text = str(payload.get("text") or "").strip()
                if not target or not text:
                    self._json({"ok": False, "error": "目标和内容都不能为空"}, 400)
                else:
                    self._json(
                        test_send(
                            target,
                            text,
                            bool(payload.get("is_group")),
                            bool(payload.get("at_self")),
                            media=payload.get("media") if isinstance(payload.get("media"), dict) else None,
                            parts=payload.get("parts") if isinstance(payload.get("parts"), list) else None,
                        )
                    )
            elif path == "/api/test-model":
                self._json(probe_model())
            elif path == "/api/local-model":
                self._json(probe_local_model())
            elif path == "/api/voices":
                self._json(read_voices(payload))
            elif path == "/api/test-voice":
                result = test_voice(payload)
                self._json(result, 200 if result.get("ok") else 409)
            elif path == "/api/voices/wechat":
                self._json(list_wechat_voices(payload))
            elif path == "/api/voices/preview":
                result = preview_wechat_voice(payload)
                self._json(result, 200 if result.get("ok") else 409)
            elif path == "/api/voices/clone":
                result = clone_from_request(self, payload)
                self._json(result, 200 if result.get("ok") else 409)
            elif path == "/api/voices/bind":
                self._json(save_voice_profile(payload))
            elif path == "/api/voices/weekly":
                self._json(voice_weekly(payload))
            elif path == "/api/voiceprints":
                self._json(voiceprint_action(payload))
            elif path == "/api/lifeos/action":
                result = lifeos_action(payload)
                self._json(result, 200 if result.get("ok") else 400)
            elif path == "/api/takeover":
                result = takeover_action(payload)
                self._json(result, 200 if result.get("ok") else 400)
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except ValueError as error:
            self._json({"ok": False, "error": str(error)}, 400)
        except Exception as error:  # 界面要看到真实原因，而不是空白
            self._json({"ok": False, "error": f"{type(error).__name__}: {error}"}, 500)

    def _trusted(self):
        host = str(self.headers.get("Host") or "")
        if not re.match(r"^(127\.0\.0\.1|localhost)(:\d+)?$", host):
            return False
        # Browsers send Sec-Fetch-Site on cross-origin requests.  Reject the
        # browser-generated cross-site values even when Origin is stripped.
        fetch_site = str(self.headers.get("Sec-Fetch-Site") or "").lower()
        if fetch_site in ("cross-site", "same-site"):
            return False
        origin = self.headers.get("Origin")
        if origin and not re.match(
            r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", str(origin)
        ):
            return False
        return True

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Content-Length 无效")
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ValueError("请求太大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("请求不是合法 JSON")
        return data if isinstance(data, dict) else {}

    def _read_multipart(self):
        """解析音色克隆的 multipart：文本字段 + 一个音频文件。

        只支持这一种形态，不做通用的 multipart 实现——省得为了上传 40MB
        音频引一个解析库。长度在解析前就按上限卡死，避免一个恶意请求把
        进程内存吃光。
        """
        from botlib import voiceclone

        content_type = str(self.headers.get("Content-Type") or "")
        match = re.search(r'boundary="?([^";]+)"?', content_type, re.I)
        if "multipart/form-data" not in content_type.lower() or not match:
            raise ValueError("上传接口需要 multipart/form-data")
        boundary = match.group(1).encode("utf-8")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Content-Length 无效")
        # 文件上限之外再留 1MB 给表单字段和 multipart 头。
        if length <= 0:
            return {}
        if length > voiceclone.MAX_UPLOAD_BYTES + 1_000_000:
            raise ValueError("上传内容超过 40MB 上限")
        raw = self.rfile.read(length)

        fields = {}
        files = {}
        delimiter = b"--" + boundary
        for part in raw.split(delimiter):
            part = part.strip(b"\r\n")
            if not part or part == b"--":
                continue
            head, _, body = part.partition(b"\r\n\r\n")
            if not _:
                continue
            text = head.decode("utf-8", "ignore")
            name_match = re.search(r'name="([^"]*)"', text)
            if not name_match:
                continue
            field = name_match.group(1)
            filename_match = re.search(r'filename="([^"]*)"', text)
            if filename_match is not None:
                # 文件名只用来判断扩展名，绝不拼进本地路径。
                files[field] = {
                    "filename": os.path.basename(filename_match.group(1)),
                    "data": body,
                }
            else:
                fields[field] = body.decode("utf-8", "ignore")
        if len(files) > 1:
            raise ValueError("一次只能上传一个音频文件")
        payload = dict(fields)
        if files:
            payload["file"] = next(iter(files.values()))
        return payload

    def _send_file(self, path, content_type):
        try:
            with open(path, "rb") as handle:
                body = handle.read()
        except FileNotFoundError:
            self._json({"ok": False, "error": "index.html 缺失"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _security_headers(self):
        """本地页面只允许加载自己的资源，且不允许被别的页面嵌套。"""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )

    def log_message(self, *args):
        pass


def main():
    host = os.environ.get("WXBOT_GUI_HOST", "127.0.0.1")
    port = instance_mod.gui_port()
    # Windows 的 SO_REUSEADDR 允许两个 GUI 绑同一端口，表现成「界面时好时坏」。
    class Server(netutil.WindowsExclusiveBind, ThreadingHTTPServer):
        allow_reuse_address = netutil.reuse_address()

    try:
        server = Server((host, port), Handler)
    except OSError as error:
        print(netutil.bind_error(port, error), file=sys.stderr, flush=True)
        return 1
    server.daemon_threads = True
    print(f"管理界面 http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    main()
