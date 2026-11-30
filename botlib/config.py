"""配置加载：默认值 + 轻量校验。

新增配置项全部有默认值，旧的 bot_config.json 不改也能直接跑。
"""

from __future__ import annotations

import json
import os

DEFAULT_PERSONA = (
    "你是这个微信号本人，名字叫小号。说话自然、简短，像真人微信聊天，"
    "一般 1-3 句，不用 Markdown，不列条目，不解释自己是 AI。遇到不懂的就直说不知道。"
)

DEFAULTS = {
    "bot_wxid": "",
    "bot_name": "小号",
    "model": "glm-5.3-flash",
    "onebot": "http://127.0.0.1:58080",
    "token": "MuseBot",
    # 给本机 DSH/GUI 之类的控制端用的独立令牌。和 onebot 的 token 分开：
    # 泄露一个不会顺带暴露另一个，也方便单独轮换。留空 = 关闭 /control/send。
    "control_token": "",
    # onebot posts events with X-Signature: sha1=HMAC_SHA1(body, token).
    # Empty = inherit the onebot ``token`` below.  This keeps old configs
    # protected and still rejects unsigned or tampered events.
    "event_token": "",
    # 控制端的媒体目录。只允许从这里读取要发送的图片/文件，
    # 不接受任意绝对路径，避免模型被诱导去发 ~/.ssh 之类的文件。
    "control_media_dir": "",
    # 控制端媒体上限。图片通常远小于此；文件按 onebot uploadappattach 的
    # 实际能力留 25MiB。0 = 关闭对应的控制端媒体发送。
    "control_max_image_mb": 10,
    "control_max_file_mb": 25,
    # 每轮控制端多气泡上限，防止一次工具调用刷屏。
    "control_max_bubbles": 5,
    # 显式管理员目标（wxid 或 group@chatroom）。留空 = 不提供一键通知。
    "admin_target": "",
    # 定时任务巡检间隔（秒）。控制端创建提醒后由 bot 自己的线程执行。
    "schedule_poll_seconds": 15,
    "persona": DEFAULT_PERSONA,
    "api_base": "http://127.0.0.1:8788/v1",
    "api_key": "",
    "temperature": 0.8,
    "max_tokens": 400,
    # 触发
    "reply_private": True,
    "reply_group_when_at": False,
    "at_keywords": ["@豆包", "豆包"],
    "group_whitelist": [],
    "group_proactive_probability": 1.0,
    # 限流
    "cooldown_seconds": 3,
    "group_cooldown_seconds": 20,
    "max_replies_per_minute": 8,
    # 会话窗口
    "reuse_window_seconds": 180,
    "archive_after_seconds": 300,
    "coalesce_seconds": 1.2,
    "window_max_lines": 0,
    # 记忆
    "memory_max_entries": 40,
    "memory_prompt_entries": 3,
    "memory_prompt_chars": 1200,
    # 了解一个人：学他的处境和关注点（不是说话方式），和长期记忆分开注入。
    "profile_learning": True,
    # 少于这个条数不下结论。样本太少时任何"了解"都是编的。
    "profile_min_samples": 15,
    # 每轮最多注入几条了解。多了会挤占历史，也容易让模型刻意演出来。
    "profile_prompt_lines": 4,
    # 晚安定时：到点主动发一句，一天一次。留空 = 不发。
    # 目标写 "群:xxx@chatroom" 或 wxid，多个用逗号分隔。
    "night_targets": "",
    "night_time": "23:30",
    # 过目标时间多久之内还算"到点"。超时不补发：凌晨两点开机补一句晚安是错的。
    "night_grace_minutes": 25,
    "max_prompt_chars": 12000,
    # 发送
    "echo_confirm_seconds": 6.0,
    "send_timeout_seconds": 40,
    # 图片理解
    "image_understanding": True,
    "image_ocr": True,
    "image_max_width": 1000,
    # 看图时先要求模型认有名的 IP/吉祥物（奶龙、皮卡丘…），别用"小章鱼"顶替。
    # 关掉 = 只描述外形，省几十个 token。
    "image_ip_hint": True,
    # 遇到黑话/热梗/刚发生的事，先联网查一次再回答。
    # 只有「这是什么梗/什么意思」这类问句才触发，闲聊不搜（每条都搜会慢 3~8 秒）。
    "web_search": True,
    "web_search_timeout": 8,
    # 搜到资料也拿不准时，让模型直接说不懂，而不是硬编一个解释。
    "web_search_honest": True,
    "sticker_understanding": True,
    "sticker_learn": True,
    "max_images_per_turn": 3,
    # 微信本地缓存目录（xwechat_files/<wxid_xxx>），只用来补 onebot 拿不到的图
    "wechat_files_dir": "",
    # hook 落盘的 CDN 密文目录。留空 = onebot_release/onebot/cdn_dump。
    # 这是「没点开过的图也能读」的唯一来源：密文由 script.js 写，这边 AES 解开。
    "cdn_dump_dir": "",
    # onebot 主动下载的**明文**图目录（文件名 `<消息ID>_2.tmp`）。
    # 比 CDN 密文更可靠：文件本身就是完整 JPEG，不用解密也不用转码。
    # 留空 = 微信容器里的 app_data/img_tmp。
    "onebot_image_dir": "",
    # 缓存图按「会话 + 时间」匹配的容差。默认 75s：文件名时间戳和消息时间实测
    # 中位数只差 1 秒，窗口开太大反而会串到同一分钟里的别的图。
    "image_match_window": 75,
    # 图片还没落盘时最多等多久（秒）。主动下载是异步的，实测 CDN 建连 + 分片
    # 回调能拖 40s；等太短就会对着刚到的图回"图挂了"。0 = 不等（旧行为）。
    "image_wait_seconds": 25,
    # 秒传兜底用的持久图片仓库：同一张图重发时微信不再下载，
    # 只能靠 XML 的 md5 认出"这张我见过"，复用上次的副本。
    # 留空 = <state_dir>/image_store
    "image_store_dir": "",
    "image_index_ttl_days": 30,
    "image_store_max_mb": 500,
    # onebot 日志。启动时从里面回填历史 message_id -> md5，让升级前的图也能复用。
    # 留空 = <state_dir>/onebot_release/onebot/log/macos.log
    "onebot_log": "",
    # 语音/视频/文件
    "voice_understanding": True,
    "voice_num_threads": 2,
    "video_understanding": True,
    "video_frame_position": 0.25,
    "file_understanding": True,
    "state_dir": "",
}


def load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        raise SystemExit(f"找不到配置文件：{path}")
    except json.JSONDecodeError as error:
        raise SystemExit(f"配置文件不是合法 JSON：{error}")
    return normalize(raw, base_dir=os.path.dirname(os.path.abspath(path)))


def normalize(raw, base_dir="."):
    cfg = dict(DEFAULTS)
    cfg.update({key: value for key, value in raw.items() if value is not None})

    if not cfg["state_dir"]:
        cfg["state_dir"] = base_dir

    # 旧字段 max_history 按“轮”计，一轮通常是一问一答，折算成行数。
    if not raw.get("window_max_lines"):
        legacy = _as_int(raw.get("max_history"), 8)
        cfg["window_max_lines"] = _clamp(legacy * 2, 8, 200)
    cfg["window_max_lines"] = _clamp(_as_int(cfg.get("window_max_lines"), 16), 8, 200)

    cfg["reuse_window_seconds"] = _clamp(_as_int(cfg.get("reuse_window_seconds"), 180), 30, 6 * 3600)
    cfg["archive_after_seconds"] = _clamp(_as_int(cfg.get("archive_after_seconds"), 300), 60, 24 * 3600)
    cfg["coalesce_seconds"] = _clamp(_as_float(cfg.get("coalesce_seconds"), 1.2), 0.0, 30.0)
    cfg["group_proactive_probability"] = _clamp(
        _as_float(cfg.get("group_proactive_probability"), 1.0), 0.0, 1.0
    )
    cfg["max_replies_per_minute"] = max(0, _as_int(cfg.get("max_replies_per_minute"), 8))
    cfg["max_prompt_chars"] = _clamp(_as_int(cfg.get("max_prompt_chars"), 12000), 2000, 200000)
    cfg["memory_max_entries"] = _clamp(_as_int(cfg.get("memory_max_entries"), 40), 5, 500)
    cfg["memory_prompt_entries"] = _clamp(_as_int(cfg.get("memory_prompt_entries"), 3), 0, 20)
    cfg["profile_learning"] = bool(cfg.get("profile_learning", True))
    cfg["profile_min_samples"] = _clamp(_as_int(cfg.get("profile_min_samples"), 15), 5, 200)
    cfg["profile_prompt_lines"] = _clamp(_as_int(cfg.get("profile_prompt_lines"), 4), 0, 12)
    # 晚安：只做形式校验，具体时间解析在 botlib/night.py（写错退回 23:30）。
    if isinstance(cfg.get("night_targets"), (list, tuple)):
        cfg["night_targets"] = ",".join(str(x) for x in cfg["night_targets"] if str(x).strip())
    cfg["night_targets"] = str(cfg.get("night_targets") or "").strip()
    cfg["night_time"] = str(cfg.get("night_time") or "23:30").strip()
    cfg["night_grace_minutes"] = _clamp(
        _as_int(cfg.get("night_grace_minutes"), 25), 0, 240
    )
    cfg["echo_confirm_seconds"] = max(0.0, _as_float(cfg.get("echo_confirm_seconds"), 6.0))
    cfg["send_timeout_seconds"] = _clamp(_as_int(cfg.get("send_timeout_seconds"), 40), 5, 120)
    cfg["control_token"] = str(cfg.get("control_token") or "").strip()
    if cfg["control_token"] and len(cfg["control_token"]) < 24:
        raise ValueError("control_token 至少 24 个字符；留空表示关闭 /control/send")
    cfg["event_token"] = str(cfg.get("event_token") or cfg.get("token") or "").strip()
    cfg["control_media_dir"] = str(cfg.get("control_media_dir") or "").strip()
    cfg["control_max_image_mb"] = _clamp(
        _as_int(cfg.get("control_max_image_mb"), 10), 1, 25
    )
    cfg["control_max_file_mb"] = _clamp(
        _as_int(cfg.get("control_max_file_mb"), 25), 1, 25
    )
    cfg["control_max_bubbles"] = _clamp(
        _as_int(cfg.get("control_max_bubbles"), 5), 1, 10
    )
    cfg["admin_target"] = str(cfg.get("admin_target") or "").strip()
    cfg["schedule_poll_seconds"] = _clamp(
        _as_int(cfg.get("schedule_poll_seconds"), 15), 5, 300
    )
    cfg["image_max_width"] = _clamp(_as_int(cfg.get("image_max_width"), 1000), 320, 2000)
    cfg["image_index_ttl_days"] = _clamp(_as_int(cfg.get("image_index_ttl_days"), 30), 0, 3650)
    cfg["image_store_max_mb"] = _clamp(_as_int(cfg.get("image_store_max_mb"), 500), 20, 20000)
    cfg["sticker_understanding"] = bool(cfg.get("sticker_understanding", True))
    cfg["sticker_learn"] = bool(cfg.get("sticker_learn", True))
    cfg["max_images_per_turn"] = _clamp(_as_int(cfg.get("max_images_per_turn"), 3), 1, 8)
    cfg["voice_understanding"] = bool(cfg.get("voice_understanding", True))
    cfg["voice_num_threads"] = _clamp(_as_int(cfg.get("voice_num_threads"), 2), 1, 8)
    cfg["video_understanding"] = bool(cfg.get("video_understanding", True))
    cfg["video_frame_position"] = _clamp(
        _as_float(cfg.get("video_frame_position"), 0.25), 0.0, 0.9
    )
    cfg["file_understanding"] = bool(cfg.get("file_understanding", True))
    # 联网查词：宁可少搜。开关关掉就完全不发网络请求。
    cfg["web_search"] = bool(cfg.get("web_search", True))
    cfg["web_search_honest"] = bool(cfg.get("web_search_honest", True))
    cfg["web_search_timeout"] = _clamp(_as_float(cfg.get("web_search_timeout"), 8), 3, 30)

    if cfg.get("group_whitelist") is None:
        cfg["group_whitelist"] = []
    cfg["group_whitelist"] = [str(item) for item in cfg["group_whitelist"] if str(item).strip()]

    return cfg


def _as_int(value, fallback):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return fallback


def _as_float(value, fallback):
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _clamp(value, low, high):
    return max(low, min(high, value))
