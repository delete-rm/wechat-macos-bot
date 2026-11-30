"""配置表单的字段定义：一份 schema 同时驱动前端表单和后端校验。

加字段只需要改这里，前端会自动渲染，不用两头改。
"""

from __future__ import annotations

GROUPS = [
    {
        "id": "identity",
        "title": "身份与模型",
        "hint": "机器人用哪个账号说话、用哪个模型思考。",
        "fields": [
            {
                "key": "bot_wxid",
                "label": "机器人 wxid",
                "type": "text",
                "help": "你自己的微信 id。事件里 user_id 与它相同就当作自己发的，不回复。",
            },
            {"key": "bot_name", "label": "机器人名字", "type": "text", "help": "群友怎么称呼它。"},
            {
                "key": "model",
                "label": "模型",
                "type": "text",
                "help": "传给 /chat/completions 的 model 字段，例如 glm-5.3-flash、deepseek-chat。",
            },
            {
                "key": "api_base",
                "label": "接口地址",
                "type": "text",
                "help": "OpenAI 兼容端点，结尾是 /v1。",
            },
            {
                "key": "api_key",
                "label": "API Key",
                "type": "password",
                "help": "保存在本地 bot_config.json，不会上传。留空表示不修改。",
            },
            {
                "key": "temperature",
                "label": "温度",
                "type": "number",
                "min": 0,
                "max": 2,
                "step": 0.05,
                "help": "越高越放飞，聊天建议 0.7–0.9。",
            },
            {
                "key": "max_tokens",
                "label": "单条上限 tokens",
                "type": "number",
                "min": 50,
                "max": 4000,
                "step": 50,
                "help": "微信聊天不需要长回复，400 左右够用。",
            },
            {
                "key": "persona",
                "label": "人设",
                "type": "textarea",
                "rows": 6,
                "help": "每轮作为 system 发给模型。写清身份、语气、长度和禁止项。",
            },
        ],
    },
    {
        "id": "trigger",
        "title": "触发规则",
        "hint": "什么时候该说话。",
        "fields": [
            {
                "key": "reply_private",
                "label": "回复私聊",
                "type": "boolean",
                "help": "私聊每条都回。关掉就只处理群。",
            },
            {
                "key": "reply_group_when_at",
                "label": "群聊只回 @",
                "type": "boolean",
                "help": "打开后不主动接话，只在被 @ 或被叫名字时回。",
            },
            {
                "key": "at_keywords",
                "label": "召唤词",
                "type": "array",
                "help": "@ 昵称之外的文本召唤词。单独出现才算，句中出现不算。",
            },
            {
                "key": "group_whitelist",
                "label": "群白名单",
                "type": "array",
                "help": "留空 = 所有群。填了群 id（xxx@chatroom）就只处理这些群。",
            },
            {
                "key": "group_proactive_probability",
                "label": "主动接话概率",
                "type": "number",
                "min": 0,
                "max": 1,
                "step": 0.05,
                "help": "1 = 每条都接，0.3 = 三成。太密可以调低。",
            },
        ],
    },
    {
        "id": "rate",
        "title": "限流",
        "hint": "防止刷屏和被封。@ 的回复不受冷却限制。",
        "fields": [
            {
                "key": "cooldown_seconds",
                "label": "私聊冷却（秒）",
                "type": "number",
                "min": 0,
                "max": 600,
                "help": "同一个人两次回复的最小间隔。",
            },
            {
                "key": "group_cooldown_seconds",
                "label": "群冷却（秒）",
                "type": "number",
                "min": 0,
                "max": 3600,
                "help": "同一个群两次发言的最小间隔。",
            },
            {
                "key": "max_replies_per_minute",
                "label": "每分钟上限",
                "type": "number",
                "min": 0,
                "max": 100,
                "help": "所有会话合计。0 = 不限。",
            },
        ],
    },
    {
        "id": "session",
        "title": "会话与记忆",
        "hint": "一段聊天共享一份上下文，静默后收尾进记忆。",
        "fields": [
            {
                "key": "reuse_window_seconds",
                "label": "窗口复用（秒）",
                "type": "number",
                "min": 30,
                "max": 21600,
                "help": "静默不超过这个时间，新消息继续用同一份上下文。",
            },
            {
                "key": "archive_after_seconds",
                "label": "归档静默（秒）",
                "type": "number",
                "min": 60,
                "max": 86400,
                "help": "静默超过这个时间，总结成一条记忆并清空上下文。",
            },
            {
                "key": "coalesce_seconds",
                "label": "消息合并（秒）",
                "type": "number",
                "min": 0,
                "max": 30,
                "step": 0.1,
                "help": "连发的几条消息合成一轮，更像人在回一段话。",
            },
            {
                "key": "window_max_lines",
                "label": "窗口最大行数",
                "type": "number",
                "min": 8,
                "max": 200,
                "help": "超出后从最老的开始丢。",
            },
            {
                "key": "memory_max_entries",
                "label": "记忆保留条数",
                "type": "number",
                "min": 5,
                "max": 500,
                "help": "超过后最老的折进长期摘要。",
            },
            {
                "key": "memory_prompt_entries",
                "label": "每轮带几条记忆",
                "type": "number",
                "min": 0,
                "max": 20,
                "help": "0 = 不注入记忆。",
            },
            {
                "key": "memory_prompt_chars",
                "label": "记忆字数上限",
                "type": "number",
                "min": 200,
                "max": 8000,
                "help": "注入记忆的最大字符数。",
            },
            {
                "key": "profile_learning",
                "label": "从聊天里了解对方",
                "type": "boolean",
                "help": "学他的处境、关注点、忌讳和状态变化——不是学他怎么打字。和记忆分开，判错了不影响记忆。",
            },
            {
                "key": "profile_min_samples",
                "label": "了解所需最少消息",
                "type": "number",
                "min": 5,
                "max": 200,
                "help": "少于这个条数不下结论。样本太少时任何「了解」都是编的。",
            },
            {
                "key": "profile_prompt_lines",
                "label": "每轮带几条了解",
                "type": "number",
                "min": 0,
                "max": 12,
                "help": "0 = 只学不用。带太多会让模型刻意演出来。",
            },
            {
                "key": "night_targets",
                "label": "晚安发给谁",
                "type": "text",
                "help": "群填 xxx@chatroom，私聊填 wxid_xxx，多个用逗号分隔。留空 = 不发晚安。",
            },
            {
                "key": "night_time",
                "label": "晚安时间",
                "type": "text",
                "help": "24 小时制，例如 23:30。写错会退回 23:30，不会把整条功能关掉。",
            },
            {
                "key": "night_grace_minutes",
                "label": "晚安容差（分钟）",
                "type": "number",
                "min": 0,
                "max": 240,
                "help": "过点多久之内还算到点。超过就放弃今天——凌晨两点开机补一句晚安是错的。",
            },
            {
                "key": "max_prompt_chars",
                "label": "整轮字数上限",
                "type": "number",
                "min": 2000,
                "max": 200000,
                "help": "人设 + 记忆 + 历史的硬上限，超了先丢最老的历史。",
            },
        ],
    },
    {
        "id": "vision",
        "title": "图片与表情包",
        "hint": "群友发图或表情包时让模型直接看懂；必要时用 macOS Vision 补一份逐字文字。",
        "fields": [
            {
                "key": "image_understanding",
                "label": "把图片发给模型",
                "type": "boolean",
                "help": "关闭后只靠 OCR 文字，模型看不到图。需要模型支持视觉输入。",
            },
            {
                "key": "image_ocr",
                "label": "附带 Vision OCR 文字",
                "type": "boolean",
                "help": "图片里有报错、代码、金额时，逐字识别比模型更稳，作为对照一起发。",
            },
            {
                "key": "image_max_width",
                "label": "压缩后最大宽度",
                "type": "number",
                "min": 320,
                "max": 2000,
                "step": 40,
                "help": "越大越清晰也越费 token。1000 适合看清截图里的字。",
            },
            {
                "key": "image_ip_hint",
                "label": "先认卡通 IP 名字",
                "type": "boolean",
                "help": "要求模型先用正式名字认奶龙、皮卡丘这类形象，别用「小章鱼」顶替；认不出时明确说认不出。"
                        "关掉只描述外形，省几十个 token。",
            },
            {
                "key": "sticker_understanding",
                "label": "理解表情包",
                "type": "boolean",
                "help": "梗图/动图当图片看。关掉后只留下「[表情包]」占位符。",
            },
            {
                "key": "sticker_learn",
                "label": "记住表情包含义",
                "type": "boolean",
                "help": "第一次见到某张表情时让模型写一句说明存起来，之后同一张只发文字，省 token 也更稳。",
            },
            {
                "key": "max_images_per_turn",
                "label": "每轮最多几张图",
                "type": "number",
                "min": 1,
                "max": 8,
                "help": "一次贴十几张图时只取前几张。表情包首次出现也占一个名额。",
            },
            {
                "key": "cdn_dump_dir",
                "label": "CDN 密文目录",
                "type": "text",
                "help": "script.js 把下载到的图片密文写到这个目录，bot 自己解密。"
                        "留空用 onebot_release/onebot/cdn_dump。改成别的路径时两边都要改。",
            },
            {
                "key": "onebot_image_dir",
                "label": "onebot 明文图目录",
                "type": "text",
                "help": "onebot 主动下载原图后直接写成的 JPEG/PNG（文件名 <消息ID>_2.tmp）。"
                        "这条比 CDN 解密更可靠，优先读它。留空 = 微信容器里的 app_data/img_tmp。",
            },
            {
                "key": "voice_understanding",
                "label": "语音转文字",
                "type": "boolean",
                "help": "本地离线转写（sherpa-onnx），音频不会上传。关掉只留「[语音 4秒]」占位符。",
            },
            {
                "key": "video_understanding",
                "label": "视频抽帧理解",
                "type": "boolean",
                "help": "从视频里抽一帧当图片给模型看，一个视频约等于一张图的开销。",
            },
            {
                "key": "file_understanding",
                "label": "文件与链接",
                "type": "boolean",
                "help": "把文件名、大小、链接标题告诉模型。不读取文件内容。",
            },
        ],
    },
    {
        "id": "search",
        "title": "联网与时效",
        "hint": "模型的知识有截止时间。遇到黑话、热梗这种查一下再答，比硬编一个意思强。",
        "fields": [
            {
                "key": "web_search",
                "label": "联网查黑话/热梗",
                "type": "boolean",
                "help": "只在「这是什么梗 / 什么意思 / 什么来头」这类问句时搜一次，"
                        "闲聊、表情包、日常寒暄都不搜。结果只取前三条摘要塞进 prompt。",
            },
            {
                "key": "web_search_honest",
                "label": "查不到就承认不懂",
                "type": "boolean",
                "help": "搜索结果可能过时或是不相关的 SEO 垃圾。开着时模型拿不准会说"
                        "「不确定，你解释下」，而不是硬编一个意思。",
            },
            {
                "key": "web_search_timeout",
                "label": "搜索超时（秒）",
                "type": "number",
                "min": 3,
                "max": 30,
                "help": "超时就当没查到，静默继续回复，不会让聊天卡住。",
            },
        ],
    },
    {
        "id": "send",
        "title": "发送与通道",
        "hint": "onebot 地址、令牌，以及「消息到底发出去没有」的确认方式。",
        "fields": [
            {
                "key": "onebot",
                "label": "onebot 地址",
                "type": "text",
                "help": "默认 http://127.0.0.1:58080。",
            },
            {
                "key": "token",
                "label": "onebot 令牌",
                "type": "password",
                "help": "启动 onebot 时用的 token。留空表示不修改。",
            },
            {
                "key": "event_token",
                "label": "入站事件签名令牌",
                "type": "password",
                "help": "onebot 回调事件用 HMAC-SHA1 签名；留空自动继承上面的 onebot 令牌。"
                        "只有上游改成另一个密钥时才需要单独填写。",
            },
            {
                "key": "echo_confirm_seconds",
                "label": "回声确认（秒）",
                "type": "number",
                "min": 0,
                "max": 60,
                "step": 0.5,
                "help": "接口超时后，等自己的消息从事件流回来确认。0 = 不等。",
            },
            {
                "key": "send_timeout_seconds",
                "label": "发送超时（秒）",
                "type": "number",
                "min": 5,
                "max": 120,
                "help": "onebot 接口的 HTTP 超时。",
            },
            {
                "key": "control_token",
                "label": "控制端令牌",
                "type": "password",
                "help": "本机 DSH/控制端调用 /control/* 的独立令牌，和 onebot 令牌分开；"
                        "至少 24 个字符，留空表示不修改。只保存在本地配置里，面板只显示掩码。",
            },
            {
                "key": "control_media_dir",
                "label": "控制媒体目录",
                "type": "text",
                "help": "控制端唯一允许读取的图片/文件根目录。模型只能传这个目录内的相对路径；"
                        "留空 = 数据目录下的 control_inbox。不要指向整个主目录或含私密文件的目录。",
            },
            {
                "key": "control_max_image_mb",
                "label": "控制图片上限（MB）",
                "type": "number",
                "min": 1,
                "max": 25,
                "help": "单张图片的上限，1–25 MB。超过会被控制端拒绝，不会读取或发送。",
            },
            {
                "key": "control_max_file_mb",
                "label": "控制文件上限（MB）",
                "type": "number",
                "min": 1,
                "max": 25,
                "help": "单个普通文件的上限，1–25 MB。只允许发送登记过的扩展名。",
            },
            {
                "key": "control_max_bubbles",
                "label": "单次最多气泡数",
                "type": "number",
                "min": 1,
                "max": 10,
                "help": "一次控制发送最多拆成几个气泡，1–10。防止一次工具调用刷屏。",
            },
            {
                "key": "admin_target",
                "label": "管理员通知目标",
                "type": "text",
                "help": "管理员通知的固定目标：wxid_xxx 或 xxx@chatroom。留空 = 关闭通知；"
                        "浏览器不能指定任意目标。",
            },
            {
                "key": "schedule_poll_seconds",
                "label": "提醒巡检间隔（秒）",
                "type": "number",
                "min": 5,
                "max": 300,
                "help": "bot 后台检查一次到期提醒的间隔，5–300 秒；改后重启 bot 生效。",
            },
        ],
    },
    {
        "id": "advanced",
        "title": "高级",
        "fields": [
            {
                "key": "state_dir",
                "label": "数据目录",
                "type": "text",
                "help": "MEMORY.md 存在这里。留空 = 程序所在目录。",
            },
            {
                "key": "wechat_files_dir",
                "label": "微信数据目录（可多个）",
                "type": "text",
                "help": "填 xwechat_files 下账号那一层目录，多个用逗号分隔。建议大号小号都填上。图片先找点开过的全尺寸明文，没有就用缩略图（Thumb），所以没点开的图也能看个大概。",
            },
        ],
    },
]

SECRET_KEYS = {"api_key", "token", "event_token", "control_token"}


def all_fields():
    for group in GROUPS:
        for field in group["fields"]:
            yield field


def keys():
    return {field["key"] for field in all_fields()}
