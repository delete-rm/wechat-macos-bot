"""配置体检：在真正发消息之前，先指出哪些设置会静默失效。

这些检查都对应踩过的坑：

  - `bot_wxid` 为空 → bot 会反问自己，进入自问自答；
  - 告警/晨报收件人写成群 id → 私密内容发到群里；
  - 晨报时间写成 8:00 / 25:00 → 永远不触发；
  - `morning_start_hour` 晚于发送时间 → 夜里窗口倒挂，统计为 0；
  - API 地址没写 /v1 → 404，但日志里只看到「模型失败」；
  - 关键词订阅开了但没配收件人 → 永远不提醒。

只读配置，不发网络请求，不改任何东西。每条都带修复建议。
"""

from __future__ import annotations

import os
import re

TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
GROUP = re.compile(r"^[0-9A-Za-z_-]+@chatroom$")


def _level(ok, warn=False):
    return "ok" if ok else ("warn" if warn else "error")


def check(cfg):
    """返回 {items: [{level, key, title, detail, fix}], score}。"""
    items = []

    def add(level, key, title, detail, fix=""):
        items.append({
            "level": level, "key": key, "title": title,
            "detail": detail, "fix": fix,
        })

    wxid = str(cfg.get("bot_wxid") or "").strip()
    if not wxid:
        add("error", "bot_wxid", "没有填机器人 wxid",
            "事件里认不出哪条是自己发的，模型可能自问自答。",
            "在微信「我」的页面查 wxid，或看一次日志里的 user_id。")
    elif not wxid.startswith("wxid_"):
        add("warn", "bot_wxid", "wxid 格式可疑",
            f"当前是 {wxid[:16]}…，常见做法是 wxid_ 开头。", "确认没有把昵称填进来。")

    base = str(cfg.get("api_base") or "").strip()
    if not base:
        add("error", "api_base", "没有接口地址", "所有回复都会失败。", "填 OpenAI 兼容端点，通常以 /v1 结尾。")
    elif not re.search(r"/v\d+/?$", base):
        add("warn", "api_base", "接口地址可能少了版本段",
            f"当前是 {base}", "多数网关需要以 /v1 结尾。")
    if not str(cfg.get("model") or "").strip():
        add("error", "model", "没有填模型名", "请求会 400。", "填网关要求的 model 字段。")

    for key, label in (
        ("morning_time", "晨报时间"),
        ("digest_time", "日报时间"),
        ("night_time", "晚安时间"),
    ):
        value = str(cfg.get(key) or "").strip()
        if value and not TIME.match(value):
            add("error", key, f"{label}格式不对",
                f"当前是 {value!r}，必须是 HH:MM。", "例如 08:00、22:30。")

    quiet = str(cfg.get("quiet_hours") or "").strip()
    if quiet:
        parts = re.split(r"\s*[-~～]\s*", quiet)
        ok = len(parts) == 2 and all(
            re.match(r"^(?:[01]?\d|2[0-4])$", part) for part in parts
        )
        if ok:
            ok = all(0 <= int(part) <= 24 for part in parts)
        if not ok:
            add("warn", "quiet_hours", "夜间静默格式不对",
                f"当前是 {quiet!r}，应为 23-8 或 0-24。",
                "格式错了不会生效，群聊仍会照常插话。")

    if not isinstance(cfg.get("journal_keep_days"), int) or not (
        7 <= int(cfg.get("journal_keep_days") or 0) <= 3650
    ):
        add("warn", "journal_keep_days", "归档保留天数越界",
            f"当前是 {cfg.get('journal_keep_days')!r}，会在 7–3650 之间夹紧。",
            "一般填 365 即可。")

    if cfg.get("morning_enabled"):
        start = int(cfg.get("morning_start_hour") or 23)
        hour_text = str(cfg.get("morning_time") or "08:00")
        if TIME.match(hour_text):
            hour = int(hour_text.split(":")[0])
            if start <= hour:
                add("warn", "morning_start_hour", "夜间窗口可能倒挂",
                    f"起点 {start} 点，发送时间 {hour_text}，夜里可能统计不到消息。",
                    "起点通常设 22–23，发送时间设 7–9。")
        if not str(cfg.get("morning_targets") or cfg.get("admin_target") or "").strip():
            add("error", "morning_targets", "晨报没有收件人",
                "生成了也发不出去。", "填 wxid，或先填管理员通知目标。")

    if cfg.get("radar_enabled"):
        if not str(cfg.get("radar_target") or cfg.get("admin_target") or "").strip():
            add("error", "radar_target", "雷达没有收件人", "不会推送。", "填 wxid。")
        if int(cfg.get("radar_min_score") or 4) < 3:
            add("warn", "radar_min_score", "雷达门槛很低",
                "会把普通聊天也推过来。", "建议 4–6。")

    for key, label in (
        ("recall_alert_target", "撤回告警"),
        ("watch_target", "关键词订阅"),
        ("digest_targets", "日报"),
        ("morning_targets", "晨报"),
        ("radar_target", "重要消息雷达"),
    ):
        value = str(cfg.get(key) or "").strip()
        if value and GROUP.match(value) and key != "digest_targets":
            add("warn", key, f"{label}收件人像群 id",
                "私密提醒会发到这个群里。", "这里应填你自己的 wxid。")

    if cfg.get("watch_enabled") and not str(cfg.get("watch_target") or cfg.get("admin_target") or "").strip():
        add("error", "watch_target", "订阅开了但没有收件人", "命中也不会提醒。", "填 wxid。")

    if cfg.get("voice_reply") and cfg.get("tts_backend") == "auto":
        # 只提示，不算错误：auto 在 macOS 上通常能找到 say。
        add("ok", "tts_backend", "语音回复使用 auto",
            "会按平台挑后端；首次使用请先试听。")

    # 预算填了但价格全是 0，是产品上最容易踩的坑：用户以为设了「每天 5 块」，
    # 实际账本永远算出 0，预算闸门也就永远不触发。
    budget = float(cfg.get("usage_daily_budget") or 0)
    chat_budget = float(cfg.get("usage_chat_daily_budget") or 0)
    priced = bool(
        float(cfg.get("usage_input_price") or 0)
        or float(cfg.get("usage_output_price") or 0)
        or cfg.get("usage_prices")
    )
    if (budget > 0 or chat_budget > 0) and not priced:
        add("error", "usage_input_price", "设了预算但没填单价",
            "花费会永远算成 0，预算闸门不会生效。",
            "按网关账单填「输入/输出单价（每百万 token）」。")
    if priced and not (budget > 0 or chat_budget > 0):
        add("warn", "usage_daily_budget", "记了花费但没设预算",
            "能看到每天花多少，但刷屏时不会自动止损。",
            "建议设一个每日预算，例如 5。")

    # 备用模型写错（例如只剩一个 model 名但对不上网关）不会报错，只会在
    # 主模型挂掉那一刻才发现没人接班。这里提前指出来。
    fallbacks = cfg.get("llm_fallbacks")
    if cfg.get("llm_fallback_enabled", True) and not fallbacks:
        if str(cfg.get("local_model") or "").strip():
            add("ok", "llm_fallbacks", "用本机模型兜底",
                "云端挂了会切到本机模型；质量取决于本机模型大小。")
        else:
            add("ok", "llm_fallbacks", "没有备用模型",
                "主网关抖动时只能等它恢复。", "可加一个同网关的其他模型兜底。")
    elif isinstance(fallbacks, list):
        for item in fallbacks:
            text = str(item or "").strip()
            if text.count("|") >= 1 and "://" not in text:
                add("warn", "llm_fallbacks", "备用模型接口地址可疑",
                    f"当前是 {text[:40]}", "写成 model|http://host/v1 或只写 model。")

    bg = str(cfg.get("background_model") or "").strip()
    if bg and bg == str(cfg.get("model") or "").strip():
        add("ok", "background_model", "后台任务与聊天用同一模型",
            "不会额外降本，但也不会出错。")

    errors = sum(1 for item in items if item["level"] == "error")
    warns = sum(1 for item in items if item["level"] == "warn")
    score = max(0, 100 - errors * 20 - warns * 5)
    return {"items": items, "errors": errors, "warnings": warns, "score": score}


def check_state_dir(path):
    """检查运行目录权限。同机其他用户能读到聊天档案时给一条警告。"""
    items = []
    if not path:
        return items
    try:
        info = os.stat(path)
    except OSError:
        return items
    if hasattr(os, "getuid") and info.st_uid == os.getuid() and info.st_mode & 0o077:
        items.append({
            "level": "warn",
            "key": "state_dir",
            "title": "运行目录对其他用户可读",
            "detail": (
                f"{path} 的权限是 {oct(info.st_mode & 0o777)}，"
                "聊天档案可能被同机其他账号读到。"
            ),
            "fix": f"chmod 700 {path}",
        })
    return items

