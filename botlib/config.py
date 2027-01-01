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
    # 用量与预算：单价按「每百万 token」计，币种只是展示文案。
    # 0 = 不限制；设了之后当天额度用完会直接拒答，避免刷屏把账单打爆。
    "usage_daily_budget": 0,
    "usage_chat_daily_budget": 0,
    # 预算用到这个比例后，聊天自动换成 background_model（便宜模型）。
    # 0 = 不降级，只有到 100% 才硬停。
    "usage_soft_ratio": 0,
    "usage_input_price": 0,
    "usage_output_price": 0,
    "usage_prices": {},
    # 备用模型：主模型连不上/被限流/网关 5xx 时按顺序接管。
    # 每项写 `model`、`model|api_base` 或 `model|api_base|api_key`。
    "llm_fallbacks": [],
    "llm_fallback_enabled": True,
    "llm_alert_enabled": True,
    # 发往第三方模型前，本地把手机号/身份证/银行卡/邮箱换成占位符，
    # 回复里带回占位符再还原。默认开，不影响窗口历史和台账。
    "privacy_mask": True,
    # 本机模型兜底：云端全挂时用 Ollama / LM Studio 继续回复。
    # 留空 = 不启用。
    "local_fallback_enabled": True,
    "local_model": "",
    "local_api_base": "http://127.0.0.1:11434/v1",
    "local_api_key": "local",
    # 像真人分条发：一段长回复拆成 1–3 个短气泡，中间按字数停顿。
    # 关掉就恢复「一次发一整段」。
    "bubble_split": True,
    "bubble_max": 3,
    "bubble_chars": 60,
    "typing_cps": 5.0,
    "typing_max_delay": 2.5,
    # 同一窗口里刚说过的内容不再重复（同一句被两次 @ 时很常见）。
    "dedupe_reply": True,
    # 后台任务（摘要、纪要、画像、雷达）单独指定更便宜的模型；
    # 留空 = 和聊天用同一个。
    "background_model": "",
    "background_api_base": "",
    "background_api_key": "",
    "background_fallbacks": [],
    # 触发
    "reply_private": True,
    "reply_group_when_at": False,
    "at_keywords": ["@豆包", "豆包"],
    "group_whitelist": [],
    "group_proactive_probability": 1.0,
    # 群聊夜间静默：`23-8` 表示 23:00 到次日 08:00 不主动接话。
    # 被 @ 和私聊不受影响；留空 = 不静默。
    "quiet_hours": "",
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
    # 本地第二大脑：跨会话检索 + 撤回原话/原图归档。纯本地 SQLite，不联网。
    "brain_enabled": True,
    "brain_prompt_entries": 4,
    "brain_prompt_chars": 900,
    "brain_ttl_days": 180,
    "brain_max_mb": 2000,
    "brain_resend_image": True,
    # 图片一解析出来就复制进档案。「找回上次那张图」必须在微信清缓存前留住，
    # 而且是按内容 sha1 去重，同一张表情反复发不会膨胀。
    "brain_archive_media": True,
    # 撤回即时告警：有人撤回时私聊告诉你撤了什么。目标只认配置，不接受外部指定。
    "recall_alert": False,
    "recall_alert_target": "",
    # 关键词订阅：群里提到「报价」「招聘」等词时私聊提醒。只提醒管理员，
    # 不在群里说话，也不触发模型回复。
    "watch_enabled": False,
    "watch_target": "",
    # 未完成话题跟进：识别「明天发你」「下周三搬家」，到期主动问一句。
    "followup_enabled": False,
    "followup_grace_days": 2,
    # 群聊日报：每天固定时间把当天的事压成一条私聊摘要。默认关闭，按需开启。
    "digest_enabled": False,
    "digest_time": "22:30",
    # 摘要**包含哪些会话**。留空 = 全部；和收件人分开，避免填了自己的 wxid
    # 之后摘要里反而一条记录都没有。
    "digest_chats": "",
    # 摘要**发给谁**。留空 = admin_target。
    "digest_targets": "",
    "digest_use_model": True,
    # 每日归档：把当天摘要留成 Markdown，微信清缓存也不会丢。
    # 和 digest_enabled 独立，不发消息也能每天留档。
    "journal_enabled": True,
    "journal_keep_days": 365,
    # 晨间简报：醒来时告诉你「睡着之后发生了什么」。和日报互补：
    # 日报是入睡前看今天，晨报是醒来后补夜间。
    "morning_enabled": False,
    "morning_time": "08:00",
    "morning_start_hour": 23,
    "morning_chats": "",
    "morning_targets": "",
    "morning_use_model": True,
    # 重要消息雷达：只挑高分消息，实时私聊提醒。默认关闭。
    "radar_enabled": False,
    "radar_target": "",
    "radar_min_score": 4,
    "radar_cooldown_minutes": 30,
    # 结构化事实记忆：从第一人称原话里抽「住哪/做什么/养什么」。
    "facts_enabled": True,
    "facts_prompt_lines": 3,
    # 重复问题库：同一个问题被问过 N 次后，下次直接答以前的答案。
    # 默认关闭；答案来自群里的原话，可拉黑、可置顶。
    "faq_enabled": False,
    "faq_min_asks": 3,
    "faq_cooldown_hours": 12,
    # 群聊纪要：问「记一下刚才聊的」时生成。关掉只给本地骨架，不花 token。
    "minutes_use_model": True,
    # 图片文字问答：问「截图里金额多少」时先跑本地 OCR。
    # 关掉则直接让模型看图。
    "ocr_qa": True,
    # OCR 结果按文件内容缓存，同一张图不重复识别。关掉后每次都重新跑。
    "ocr_cache": True,
    # 群知识库：人工记住的固定答案（群规、报名方式、发版节奏）。
    "kb_enabled": True,
    # 被 @ 时顺带接手「还没人回的问题」。只提醒一次，不主动插话。
    "handoff_enabled": True,
    "handoff_hours": 12,
    "handoff_max_items": 5,
    # 定时群周报：每周固定时间把本周统计发到指定群。默认关闭。
    "weekly_push_enabled": False,
    "weekly_push_weekday": "周日",
    "weekly_push_time": "18:00",
    "weekly_push_chats": "",
    "weekly_push_grace_minutes": 180,
    # 「往年今天」往回看几年。纯本地查询，不花 token。
    "onthisday_enabled": True,
    "onthisday_years": 3,
    # 新人指南：用群知识库 + 高频问题 + 最近结论拼一页，纯本地。
    "guide_enabled": True,
    "guide_days": 180,
    # 群内黑话：从「X 就是 Y」里学，问「X 是什么」时本地作答。
    "slang_enabled": True,
    # 微信内自然语言提醒：「提醒我明天下午三点开会」直接建定时任务。
    "chat_remind_enabled": True,
    # 群公告版本追踪：长公告按版本存，问「公告改了什么」时做行级对比。
    "notice_track_enabled": True,
    # 新版本公告自动拆条目进知识库。之后「怎么报名」这类问题能直接答上。
    "notice_to_kb": True,
    # bot 自己发起投票：群里说「发起投票 A / B」就建一个，按编号收票。
    "poll_create_enabled": True,
    # 评评理：只摊开双方原话和共同/分歧点，不判对错。
    "arbitrate_enabled": True,
    # 群内接龙：报名名单，按群独立，3 天过期。
    "roster_enabled": True,
    # 周会准备：把结论、断线约定、没人接的问题排成议程。纯本地。
    "agenda_enabled": True,
    "agenda_days": 7,
    # 群规考试：把知识库/公告变成选择题，答完给分。纯本地。
    "quiz_enabled": True,
    "quiz_questions": 3,
    # 公告草稿：用本周结论和改过的规则起草，先给草稿不直接发。
    "bulletin_enabled": True,
    "bulletin_days": 7,
    # 定时重发群规：默认关闭，只发显式配置的群。
    "repush_enabled": False,
    "repush_chats": "",
    "repush_time": "10:00",
    "repush_days": 7,
    "repush_grace_minutes": 180,
    # 沉默成员盘点：按本地档案统计谁很久没说话，不 @ 人。
    "silent_enabled": True,
    "silent_days": 30,
    # 公告变更私聊管理员：默认关闭，目标只认 admin_target。
    "notice_alert_enabled": False,
    # 速览卡：把最新公告、群知识库、最近结论压成一小段，每轮跟着 system 走。
    # 关掉之后只有被明确问到才检索，省 token 但模型容易对群规/约定没概念。
    "glance_enabled": True,
    "glance_max_chars": 600,
    # 约定兑现核查：定了日期的事，后来有没有下文。
    "ontrack_enabled": True,
    "ontrack_days": 60,
    # 高危请求拦截：群里让 bot 发文件/转账/给密码时，明确拒绝而不是照做。
    "guard_enabled": True,
    # 微信合并转发聊天记录解析（appmsg type=19）：还原记录给模型总结/提待办。
    "forward_parse_enabled": True,
    # 按需网页/公众号正文抓取：只在用户明确要求看/总结链接时抓取（带 SSRF 防护）。
    "url_read_enabled": True,
    # 语义混合记忆检索：零依赖离线概念向量 + 可选 /embeddings，与 Brain 做 RRF 融合。
    "semantic_memory_enabled": True,
    "embedding_model": "",
    "embedding_api_base": "",
    "embedding_api_key": "",
    # 受控 Tool Calling 智能体工具循环（默认关；开启后允许模型自主查记忆/联网/读网页/设提醒/画卡片）。
    "agent_tools_enabled": False,
    "agent_tools_max_steps": 3,
    # 群聊情商守卫与卡片图直发：避开冲突/敏感话题主动插嘴，并支持按需生成高清摘要卡片图。
    "social_eq_enabled": True,
    "card_reply_enabled": True,
    # 个人数字外脑（Life OS）：影子副驾草稿审批、人物记忆小纸条与随身 Mac 远程指挥台。
    "copilot_mode": "off",
    "copilot_chats": "",
    "copilot_notify_admin": True,
    "crm_whisper_enabled": True,
    "remote_ops_enabled": False,
    "remote_ops_roots": "",
    # v0.13.0 进化与生态：自然对话纠错自我学习、每日情报海报、原生 MCP 客户端与偏移热订阅。
    "evolve_corrections_enabled": True,
    "intel_daily_enabled": False,
    "intel_daily_time": "08:30",
    "mcp_servers": "",
    "offset_manifest_url": "",
    # 微信事件 → DSH 自动唤醒触发器（dsh-onebot-control 2.0）
    "dsh_trigger_enabled": False,
    "dsh_trigger_vips": [],
    "dsh_trigger_keywords": [],
    "dsh_trigger_on_file": True,
    "dsh_trigger_cooldown_seconds": 180,
    "dsh_trigger_auto_draft": True,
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
    # 图片里的文字也写进档案，之后能用一句话搜到那张图。
    "image_ocr_archive": True,
    "image_ocr_archive_chars": 400,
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
    # 出站语音（bot 用语音条说话）。默认关闭：不是所有场景都适合突然开口。
    "voice_reply": False,
    "voice_reply_mode": "command",
    "voice_reply_probability": 0.2,
    # 对方发语音时我也回语音（镜像）。和 voice_reply_mode 正交，单独开关。
    "voice_reply_mirror": False,
    # 按对方语速微调自己回语音的语速，更像同一个人。
    "voice_reply_adapt_speed": False,
    # 声纹：认出群里的语音是谁说的。模型 38MB，首次用到时下载。
    "voiceprint": True,
    "voiceprint_threshold": 0.68,
    "voiceprint_auto_enroll": True,
    # 情绪驱动语气：对方开心/低落时，自己回语音的语速跟着变。
    "voice_reply_emotion": False,
    # 情绪关怀：连续多条低落时主动问一句。
    "care_mode": False,
    "care_min_hits": 2,
    "care_window_minutes": 30,
    "care_style": "gentle",
    "tts_backend": "auto",
    "tts_voice": "",
    "tts_model": "",
    "tts_speed": 1.0,
    "tts_rate": 180,
    "tts_say_voice": "",
    "tts_voicestudio_base": "",
    "tts_voicestudio_auto": True,
    "tts_api_base": "",
    "tts_api_key": "",
    "video_understanding": True,
    "video_frame_position": 0.25,
    "file_understanding": True,
    # 文档正文读取：PDF/Word/Excel/PPT 抽字进 prompt。依赖可选，缺库时只提示。
    "doc_understanding": True,
    "doc_cache_dir": "",
    # 窗口外的历史压成摘要继续跟着 prompt 走，避免长群聊丢结论。
    "earlier_context": True,
    # 回复挂在原消息下面：群里人多时能明确看出在回哪一句。
    "quote_reply": True,
    # 文件里的字段问题本地直接答（金额/单号/负责人），不调模型。
    "doc_qa": True,
    # 只发表情时用同款表情接住。默认关，避免斗图刷屏。
    "sticker_reply": False,
    # 被拍一拍时的反应：默认开（这是明确指向自己的交互），但只回一句短的。
    "pat_reply": True,
    "pat_style": "playful",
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
    cfg["quiet_hours"] = str(cfg.get("quiet_hours") or "").strip()
    cfg["max_replies_per_minute"] = max(0, _as_int(cfg.get("max_replies_per_minute"), 8))
    cfg["max_prompt_chars"] = _clamp(_as_int(cfg.get("max_prompt_chars"), 12000), 2000, 200000)
    cfg["usage_daily_budget"] = _clamp(
        _as_float(cfg.get("usage_daily_budget"), 0), 0, 1_000_000
    )
    cfg["usage_chat_daily_budget"] = _clamp(
        _as_float(cfg.get("usage_chat_daily_budget"), 0), 0, 1_000_000
    )
    cfg["usage_soft_ratio"] = _clamp(
        _as_float(cfg.get("usage_soft_ratio"), 0), 0, 1.0
    )
    cfg["usage_input_price"] = _clamp(
        _as_float(cfg.get("usage_input_price"), 0), 0, 100_000
    )
    cfg["usage_output_price"] = _clamp(
        _as_float(cfg.get("usage_output_price"), 0), 0, 100_000
    )
    prices = cfg.get("usage_prices")
    cfg["usage_prices"] = prices if isinstance(prices, dict) else {}
    fallbacks = cfg.get("llm_fallbacks")
    if not isinstance(fallbacks, list):
        fallbacks = []
    clean = []
    for item in fallbacks:
        if isinstance(item, dict):
            item = str(item.get("model") or "").strip()
        item = str(item or "").strip()
        if item and item not in clean:
            clean.append(item[:300])
    cfg["llm_fallbacks"] = clean[:5]
    cfg["llm_fallback_enabled"] = bool(cfg.get("llm_fallback_enabled", True))
    cfg["llm_alert_enabled"] = bool(cfg.get("llm_alert_enabled", True))
    cfg["privacy_mask"] = bool(cfg.get("privacy_mask", True))
    cfg["local_fallback_enabled"] = bool(cfg.get("local_fallback_enabled", True))
    cfg["local_model"] = str(cfg.get("local_model") or "").strip()[:120]
    cfg["local_api_base"] = (
        str(cfg.get("local_api_base") or "").strip()
        or "http://127.0.0.1:11434/v1"
    )[:300]
    cfg["local_api_key"] = str(cfg.get("local_api_key") or "local")
    cfg["bubble_split"] = bool(cfg.get("bubble_split", True))
    cfg["bubble_max"] = _clamp(_as_int(cfg.get("bubble_max"), 3), 1, 5)
    cfg["bubble_chars"] = _clamp(_as_int(cfg.get("bubble_chars"), 60), 20, 300)
    cfg["typing_cps"] = _clamp(_as_float(cfg.get("typing_cps"), 5.0), 1.0, 40.0)
    cfg["typing_max_delay"] = _clamp(
        _as_float(cfg.get("typing_max_delay"), 2.5), 0.0, 10.0
    )
    cfg["dedupe_reply"] = bool(cfg.get("dedupe_reply", True))
    cfg["background_model"] = str(cfg.get("background_model") or "").strip()[:100]
    cfg["background_api_base"] = str(cfg.get("background_api_base") or "").strip()[:300]
    cfg["background_api_key"] = str(cfg.get("background_api_key") or "").strip()
    bg_fallbacks = cfg.get("background_fallbacks")
    if not isinstance(bg_fallbacks, list):
        bg_fallbacks = []
    cfg["background_fallbacks"] = [
        str(item).strip()[:300] for item in bg_fallbacks if str(item or "").strip()
    ][:5]
    cfg["memory_max_entries"] = _clamp(_as_int(cfg.get("memory_max_entries"), 40), 5, 500)
    cfg["memory_prompt_entries"] = _clamp(_as_int(cfg.get("memory_prompt_entries"), 3), 0, 20)
    cfg["profile_learning"] = bool(cfg.get("profile_learning", True))
    cfg["brain_enabled"] = bool(cfg.get("brain_enabled", True))
    cfg["brain_prompt_entries"] = _clamp(
        _as_int(cfg.get("brain_prompt_entries"), 4), 0, 12
    )
    cfg["brain_prompt_chars"] = _clamp(
        _as_int(cfg.get("brain_prompt_chars"), 900), 200, 6000
    )
    cfg["brain_ttl_days"] = _clamp(_as_int(cfg.get("brain_ttl_days"), 180), 0, 3650)
    cfg["brain_max_mb"] = _clamp(_as_int(cfg.get("brain_max_mb"), 2000), 50, 50000)
    cfg["brain_resend_image"] = bool(cfg.get("brain_resend_image", True))
    cfg["brain_archive_media"] = bool(cfg.get("brain_archive_media", True))
    cfg["recall_alert"] = bool(cfg.get("recall_alert", False))
    cfg["recall_alert_target"] = str(cfg.get("recall_alert_target") or "").strip()
    cfg["watch_enabled"] = bool(cfg.get("watch_enabled", False))
    cfg["watch_target"] = str(cfg.get("watch_target") or "").strip()
    cfg["followup_enabled"] = bool(cfg.get("followup_enabled", False))
    cfg["followup_grace_days"] = _clamp(
        _as_int(cfg.get("followup_grace_days"), 2), 0, 30
    )
    cfg["digest_enabled"] = bool(cfg.get("digest_enabled", False))
    cfg["digest_time"] = str(cfg.get("digest_time") or "22:30").strip()
    cfg["digest_chats"] = str(cfg.get("digest_chats") or "").strip()
    cfg["digest_targets"] = str(cfg.get("digest_targets") or "").strip()
    cfg["digest_use_model"] = bool(cfg.get("digest_use_model", True))
    cfg["journal_enabled"] = bool(cfg.get("journal_enabled", True))
    cfg["journal_keep_days"] = _clamp(
        _as_int(cfg.get("journal_keep_days"), 365), 7, 3650
    )
    cfg["morning_enabled"] = bool(cfg.get("morning_enabled", False))
    cfg["morning_time"] = str(cfg.get("morning_time") or "08:00").strip()
    cfg["morning_start_hour"] = _clamp(
        _as_int(cfg.get("morning_start_hour"), 23), 18, 23
    )
    cfg["morning_chats"] = str(cfg.get("morning_chats") or "").strip()
    cfg["morning_targets"] = str(cfg.get("morning_targets") or "").strip()
    cfg["morning_use_model"] = bool(cfg.get("morning_use_model", True))
    cfg["radar_enabled"] = bool(cfg.get("radar_enabled", False))
    cfg["radar_target"] = str(cfg.get("radar_target") or "").strip()
    cfg["radar_min_score"] = _clamp(_as_int(cfg.get("radar_min_score"), 4), 2, 12)
    cfg["radar_cooldown_minutes"] = _clamp(
        _as_int(cfg.get("radar_cooldown_minutes"), 30), 5, 720
    )
    cfg["facts_enabled"] = bool(cfg.get("facts_enabled", True))
    cfg["facts_prompt_lines"] = _clamp(
        _as_int(cfg.get("facts_prompt_lines"), 3), 0, 10
    )
    cfg["faq_enabled"] = bool(cfg.get("faq_enabled", False))
    cfg["faq_min_asks"] = _clamp(_as_int(cfg.get("faq_min_asks"), 3), 2, 20)
    cfg["faq_cooldown_hours"] = _clamp(
        _as_int(cfg.get("faq_cooldown_hours"), 12), 1, 720
    )
    cfg["minutes_use_model"] = bool(cfg.get("minutes_use_model", True))
    cfg["ocr_qa"] = bool(cfg.get("ocr_qa", True))
    cfg["ocr_cache"] = bool(cfg.get("ocr_cache", True))
    cfg["kb_enabled"] = bool(cfg.get("kb_enabled", True))
    cfg["handoff_enabled"] = bool(cfg.get("handoff_enabled", True))
    cfg["handoff_hours"] = _clamp(_as_int(cfg.get("handoff_hours"), 12), 1, 72)
    cfg["handoff_max_items"] = _clamp(
        _as_int(cfg.get("handoff_max_items"), 5), 1, 10
    )
    cfg["weekly_push_enabled"] = bool(cfg.get("weekly_push_enabled", False))
    cfg["weekly_push_weekday"] = str(
        cfg.get("weekly_push_weekday") or "周日"
    ).strip()
    cfg["weekly_push_time"] = str(cfg.get("weekly_push_time") or "18:00").strip()
    if isinstance(cfg.get("weekly_push_chats"), (list, tuple)):
        cfg["weekly_push_chats"] = ",".join(
            str(item) for item in cfg["weekly_push_chats"] if str(item).strip()
        )
    cfg["weekly_push_chats"] = str(cfg.get("weekly_push_chats") or "").strip()
    cfg["weekly_push_grace_minutes"] = _clamp(
        _as_int(cfg.get("weekly_push_grace_minutes"), 180), 0, 720
    )
    cfg["onthisday_enabled"] = bool(cfg.get("onthisday_enabled", True))
    cfg["onthisday_years"] = _clamp(_as_int(cfg.get("onthisday_years"), 3), 1, 10)
    cfg["guide_enabled"] = bool(cfg.get("guide_enabled", True))
    cfg["guide_days"] = _clamp(_as_int(cfg.get("guide_days"), 180), 7, 3650)
    cfg["slang_enabled"] = bool(cfg.get("slang_enabled", True))
    cfg["chat_remind_enabled"] = bool(cfg.get("chat_remind_enabled", True))
    cfg["notice_track_enabled"] = bool(cfg.get("notice_track_enabled", True))
    cfg["notice_to_kb"] = bool(cfg.get("notice_to_kb", True))
    cfg["poll_create_enabled"] = bool(cfg.get("poll_create_enabled", True))
    cfg["arbitrate_enabled"] = bool(cfg.get("arbitrate_enabled", True))
    cfg["roster_enabled"] = bool(cfg.get("roster_enabled", True))
    cfg["agenda_enabled"] = bool(cfg.get("agenda_enabled", True))
    cfg["agenda_days"] = _clamp(_as_int(cfg.get("agenda_days"), 7), 1, 60)
    cfg["quiz_enabled"] = bool(cfg.get("quiz_enabled", True))
    cfg["quiz_questions"] = _clamp(_as_int(cfg.get("quiz_questions"), 3), 2, 8)
    cfg["bulletin_enabled"] = bool(cfg.get("bulletin_enabled", True))
    cfg["bulletin_days"] = _clamp(_as_int(cfg.get("bulletin_days"), 7), 1, 60)
    cfg["repush_enabled"] = bool(cfg.get("repush_enabled", False))
    if isinstance(cfg.get("repush_chats"), (list, tuple)):
        cfg["repush_chats"] = ",".join(
            str(item) for item in cfg["repush_chats"] if str(item).strip()
        )
    cfg["repush_chats"] = str(cfg.get("repush_chats") or "").strip()
    cfg["repush_time"] = str(cfg.get("repush_time") or "10:00").strip()
    cfg["repush_days"] = _clamp(_as_int(cfg.get("repush_days"), 7), 1, 365)
    cfg["repush_grace_minutes"] = _clamp(
        _as_int(cfg.get("repush_grace_minutes"), 180), 0, 720
    )
    cfg["silent_enabled"] = bool(cfg.get("silent_enabled", True))
    cfg["silent_days"] = _clamp(_as_int(cfg.get("silent_days"), 30), 7, 365)
    cfg["notice_alert_enabled"] = bool(cfg.get("notice_alert_enabled", False))
    cfg["glance_enabled"] = bool(cfg.get("glance_enabled", True))
    cfg["glance_max_chars"] = _clamp(
        _as_int(cfg.get("glance_max_chars"), 600), 120, 3000
    )
    cfg["ontrack_enabled"] = bool(cfg.get("ontrack_enabled", True))
    cfg["ontrack_days"] = _clamp(_as_int(cfg.get("ontrack_days"), 60), 7, 365)
    cfg["guard_enabled"] = bool(cfg.get("guard_enabled", True))
    cfg["forward_parse_enabled"] = bool(cfg.get("forward_parse_enabled", True))
    cfg["url_read_enabled"] = bool(cfg.get("url_read_enabled", True))
    cfg["semantic_memory_enabled"] = bool(cfg.get("semantic_memory_enabled", True))
    cfg["embedding_model"] = str(cfg.get("embedding_model") or "").strip()
    cfg["embedding_api_base"] = str(cfg.get("embedding_api_base") or "").strip()
    cfg["embedding_api_key"] = str(cfg.get("embedding_api_key") or "").strip()
    cfg["agent_tools_enabled"] = bool(cfg.get("agent_tools_enabled", False))
    cfg["agent_tools_max_steps"] = _clamp(_as_int(cfg.get("agent_tools_max_steps"), 3), 1, 5)
    cfg["social_eq_enabled"] = bool(cfg.get("social_eq_enabled", True))
    cfg["card_reply_enabled"] = bool(cfg.get("card_reply_enabled", True))
    cmode = str(cfg.get("copilot_mode") or "off").strip().lower()
    if cmode not in ("off", "all", "groups", "private", "list"):
        cmode = "off"
    cfg["copilot_mode"] = cmode
    if isinstance(cfg.get("copilot_chats"), (list, tuple)):
        cfg["copilot_chats"] = ",".join(str(x) for x in cfg["copilot_chats"] if str(x).strip())
    cfg["copilot_chats"] = str(cfg.get("copilot_chats") or "").strip()
    cfg["copilot_notify_admin"] = bool(cfg.get("copilot_notify_admin", True))
    cfg["crm_whisper_enabled"] = bool(cfg.get("crm_whisper_enabled", True))
    cfg["remote_ops_enabled"] = bool(cfg.get("remote_ops_enabled", False))
    if isinstance(cfg.get("remote_ops_roots"), (list, tuple)):
        cfg["remote_ops_roots"] = ",".join(str(x) for x in cfg["remote_ops_roots"] if str(x).strip())
    cfg["remote_ops_roots"] = str(cfg.get("remote_ops_roots") or "").strip()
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
    cfg["image_ocr_archive"] = bool(cfg.get("image_ocr_archive", True))
    cfg["image_ocr_archive_chars"] = _clamp(
        _as_int(cfg.get("image_ocr_archive_chars"), 400), 80, 2000
    )
    cfg["image_index_ttl_days"] = _clamp(_as_int(cfg.get("image_index_ttl_days"), 30), 0, 3650)
    cfg["image_store_max_mb"] = _clamp(_as_int(cfg.get("image_store_max_mb"), 500), 20, 20000)
    cfg["sticker_understanding"] = bool(cfg.get("sticker_understanding", True))
    cfg["sticker_learn"] = bool(cfg.get("sticker_learn", True))
    cfg["max_images_per_turn"] = _clamp(_as_int(cfg.get("max_images_per_turn"), 3), 1, 8)
    cfg["voice_understanding"] = bool(cfg.get("voice_understanding", True))
    cfg["voice_num_threads"] = _clamp(_as_int(cfg.get("voice_num_threads"), 2), 1, 8)
    cfg["voice_reply"] = bool(cfg.get("voice_reply", False))
    mode = str(cfg.get("voice_reply_mode") or "command").strip().lower()
    cfg["voice_reply_mode"] = mode if mode in ("command", "always", "random") else "command"
    cfg["voice_reply_probability"] = _clamp(
        _as_float(cfg.get("voice_reply_probability"), 0.2), 0.0, 1.0
    )
    cfg["voice_reply_mirror"] = bool(cfg.get("voice_reply_mirror", False))
    cfg["voice_reply_adapt_speed"] = bool(cfg.get("voice_reply_adapt_speed", False))
    cfg["voiceprint"] = bool(cfg.get("voiceprint", True))
    cfg["voiceprint_threshold"] = _clamp(
        _as_float(cfg.get("voiceprint_threshold"), 0.68), 0.5, 0.95
    )
    cfg["voiceprint_auto_enroll"] = bool(cfg.get("voiceprint_auto_enroll", True))
    cfg["voice_reply_emotion"] = bool(cfg.get("voice_reply_emotion", False))
    cfg["care_mode"] = bool(cfg.get("care_mode", False))
    cfg["care_min_hits"] = _clamp(_as_int(cfg.get("care_min_hits"), 2), 1, 5)
    cfg["care_window_minutes"] = _clamp(
        _as_int(cfg.get("care_window_minutes"), 30), 5, 240
    )
    style = str(cfg.get("care_style") or "gentle").strip().lower()
    cfg["care_style"] = style if style in ("gentle", "playful", "direct") else "gentle"
    cfg["tts_backend"] = str(cfg.get("tts_backend") or "auto").strip().lower()
    if cfg["tts_backend"] not in ("auto", "voicestudio", "say", "api"):
        cfg["tts_backend"] = "auto"
    for key in ("tts_voice", "tts_model", "tts_say_voice", "tts_voicestudio_base",
                "tts_api_base", "tts_api_key"):
        cfg[key] = str(cfg.get(key) or "").strip()
    cfg["tts_voicestudio_auto"] = bool(cfg.get("tts_voicestudio_auto", True))
    cfg["tts_rate"] = _clamp(_as_int(cfg.get("tts_rate"), 180), 90, 400)
    cfg["tts_speed"] = _clamp(_as_float(cfg.get("tts_speed"), 1.0), 0.7, 1.2)
    cfg["video_understanding"] = bool(cfg.get("video_understanding", True))
    cfg["video_frame_position"] = _clamp(
        _as_float(cfg.get("video_frame_position"), 0.25), 0.0, 0.9
    )
    cfg["file_understanding"] = bool(cfg.get("file_understanding", True))
    cfg["doc_understanding"] = bool(cfg.get("doc_understanding", True))
    cfg["earlier_context"] = bool(cfg.get("earlier_context", True))
    cfg["quote_reply"] = bool(cfg.get("quote_reply", True))
    cfg["doc_qa"] = bool(cfg.get("doc_qa", True))
    cfg["sticker_reply"] = bool(cfg.get("sticker_reply", False))
    cfg["pat_reply"] = bool(cfg.get("pat_reply", True))
    style = str(cfg.get("pat_style") or "playful").strip().lower()
    cfg["pat_style"] = style if style in ("playful", "gentle", "quiet") else "playful"
    # 不在这里落成绝对路径：双开时 bot.py 会用 WXBOT_STATE_DIR 覆盖 state_dir，
    # 提前算好的缓存目录会指向仓库根目录，两个实例共用一份。
    cfg["doc_cache_dir"] = str(cfg.get("doc_cache_dir") or "")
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
