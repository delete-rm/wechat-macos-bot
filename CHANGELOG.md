# 更新日志

## 0.16.0 · dsh-onebot-control 2.0：微信 ClawBot 总控 OneBot 入口 + 事件唤醒 + 本人语感隐私防线

将 DSH 插件升级为完整的「微信 ClawBot → 本机 OneBot 总控指挥台」，打通全模态发消息、数字外脑联动、微信事件自动唤醒 DSH 与零配置本地发现，并补齐本人语感 3 道运行时隐私防线：

### 核心升级

- **微信 ClawBot 总控指挥入口（`dsh-onebot-control/index.js` + `control-client.js`）**：
  - 控制白名单从 5 条扩展至全部 **18 个 `/control/*` 接口**，新增 **14 个 DSH 工具**（共 28 个）：`wechat_send_voice`（可播 `pilk` SILK v3 语音）、`wechat_list_voices`、`wechat_send_video`、`wechat_send_card`（高清 PNG 卡片）、`wechat_send_combo`（最多 6 段多模态原子连发）、`wechat_draft_as_me`（本人语感帮拟 3 候选，只拟不发）、`wechat_copilot`（影子副驾审批）、`wechat_crm`（人物记忆图谱与聊前小纸条）、`wechat_intel`（今日情报海报）、`wechat_takeover`（人工接管/交还）、`wechat_channel_ingest`（跨通道记忆入脑）、`wechat_outbox_flush`、`wechat_remote_ops`（`#R1` 二次确认远程运维）、`wechat_triggers`；
  - 向微信 ClawBot 会话（`order: 81`，静态日内零漂移、不破 Prompt Cache）注入《本机 OneBot 微信指挥官手册》；
  - 新增**本机回环零配置令牌自动发现**（`resolveLocalControlToken`：仅对 `127.0.0.1 / localhost / [::1]` 生效，服务端读取 `bot_config.json`，绝不暴露给浏览器或模型）。
- **微信事件 → DSH 自动唤醒触发器（`botlib/dsh_bridge.py` + `dsh-onebot-control/tasks.js` + `bot.py`）**：
  - 新增 VIP / 关键词 / 文件入站触发路由（`dsh_trigger_enabled` 默认关闭），带按会话冷却去重并原子写入共享队列 `.wechatbot-tasks/tasks.json`；
  - `TaskService` 原生支持 `owner.kind === "trigger"`，自动在独立 DSH 会话研判、拟本人语感草稿并汇报管理员（严禁擅自代发第三方）。
- **DSH 插件单卡 2.0（`dsh-onebot-control/admin.js` + `client.js`）**：
  - 新增 4 条 loopback + 同源保护代理路由（`/copilot`、`/takeover`、`/intel`、`/outbox-flush`）；
  - 单卡内嵌运行能力绿灯条、一键推今日情报/刷新补发队列、影子副驾草稿审批条与人工接管交还条。
- **本人语感 3 道运行时隐私防线（`botlib/draft_persona.py` + `botlib/draft.py` + `bot.py`）**：
  - 对外群聊/好友自动回复强制 `include_examples=False`，只注入抽象语感风格规则，彻底禁止把主人过往私聊原话带入对外回复提示词；
  - 检索与手册渲染前强制过 `privacy.mask()` 与敏感回合过滤（拦截含手机号/邮箱/身份证/验证码/密码/转账/密钥的回合，并脱敏 `wxid`、群号与本机路径）；
  - 无鉴权 `/health` 与启动日志去除精确轮数及原始语料目录名，仅暴露布尔就绪态。

## 0.15.0 · 微信 4.2.1 原生上层发送写库、人工介入与个人语料蒸馏 AI 帮拟、0ms 切页与语音可播修复

全面打通「发消息进微信客户端本地库 + 真人级个人语感 AI 帮拟/自动回复 + 0ms 瞬切桌面端 + 4.2.1 语音条正常播放」四大核心闭环：

### 核心升级

- **微信 4.2.1 Route A 原生上层发送（`4_2_1_mac.json` + `onebot_release/onebot/script.js`）**：
  - 逆向定位微信 4.2.1 官方非协程异步发送入口 `SendMessagesAsync`（`0x3713328`）与 `std::make_shared<TextMessageData>`（`0x67e298`），通过 ARM64 `x8` 跳板与安全取消标志 `cbBox` 构造并提交原生消息；
  - 机器人发出的文本直接写入微信本地加密库 `message_0.db`，在补丁版微信里即时渲染绿色气泡；遇 `@提及` 或异常时自动回退 R3 发送；
  - 同步加固 `bot.py` 的 `_remember_login()`，忽略系统账号与出站回声，避免覆盖机器人真实登录 `wxid`。
- **人工介入 & 快捷回复工作台 + 真人级 AI 帮拟与个人语料蒸馏引擎（`HumanTakeoverWorkspace.swift` + `botlib/draft.py` + `botlib/draft_persona.py` + `gui/server.py` + `bot.py`）**：
  - 新增「会话现场 → 人工介入」标签页，支持接管/交还/全部交还、自定义快捷回复增删、4 秒静默聊天流刷新，并在 `bot.py` 引入 `_RecordingTransport` 实现所有出站消息 100% 本地对话落盘；
  - 新增真人级 AI 帮拟回复：支持 5 种语气预设（像我本人 / 极简一句 / 高情商 / 轻松自然 / 工作得体）、3 候选草稿卡片、去 AI 腔后处理、换一批去重与一键填入微调/直发；
  - 新增本地私有个人语料蒸馏训练器：支持导入微信发言蒸馏数据集（`*_distill.jsonl` / `*_纯文本.txt`），在 `state/` 内构建字符 2-gram SQLite 倒排索引（2–3ms 实时召回相似历史回合）并提炼《本人语感操作手册》，同时赋能 **AI 帮拟回复** 与 **`bot.py` 实时自动回复**（`owner_persona_enabled`）；私有语料库与手册文件默认全部 `.gitignore`，绝不入库。
- **Console 2.0 视觉重做与 0ms 页面切换性能重构（`Controls.swift` + `ConsoleView.swift` + `Backdrop.swift` + `Store.swift` + `HomeWorkspace.swift` + `Workspaces.swift`）**：
  - 重做按钮、胶囊、开关与语义卡片视觉体系，修复死按钮；场景模式升级为 4 张可自由并行组合的独立开关磁贴；
  - 彻底消除切页卡顿：`ConsoleView` 持久缓存 5 大工作区视图（`isHidden` 瞬切，后台定时刷新不再重建视图树），`BackdropView` 迁至 GPU `CAGradientLayer`，`Store` 清理冗余预拉并增加 12 秒 TTL 缓存。
- **微信 4.2.1 出站语音播放彻底修复（`bot.py` + `botlib/control.py` + `requirements.txt` + `tests/test_voiceout.py`）**：
  - 补齐 macOS `pilk>=0.2.4` 官方 SILK v3 编码依赖声明，修复缺失 `pilk` 时 `onebot` 静默回退 `go-silk` 导致语音条只显示气泡却无法播放的问题；
  - 修复 `bot.py`（单音色 + 多音色）与 `botlib/control.py` 直接发送裸 PCM 缺少 `RIFF/WAVE` 头的缺陷，并补充 `ffmpeg` / `pilk` 故障提示与单测断言。

## 0.14.0 · WeChatBot Console 2.0：原生 App 体验彻底重构

告别「54 个侧边栏平铺页面、打开不知如何下手」的旧版运维后台，全面重构原生 macOS AppKit 桌面控制台为 **5 大工作区 + 首屏交互式新手教程 + `⌘K` 全局命令面板 + 菜单栏悬浮微工作台**：

### 体验跃迁

- **首屏 5 步交互式新手教程与操作手册（`HomeWorkspace.swift` + `gui/server.py`）**：
  - 首次打开即见实时检测的 5 步绿灯上手向导（① 连接 AI 模型 → ② 补丁微信与偏移库 → ③ 启动服务 → ④ 补丁微信发 1 条消息激活发送通道 → ⑤ 选场景模式并试推今日情报海报），每步带一键跳转/执行按钮，完成后可自由收起，并保留独立的「新手引导」侧边栏入口与 6 大日常用法速查。
- **信息架构大瘦身：54 项侧边栏 → 5 大工作区 + 设置 + 新手引导（`Sidebar.swift` + `Workspaces.swift`）**：
  - **驾驶舱（`⌘1`）**：新手引导 + 三灯健康与一键启停/静音 + 4 套一键场景预设（极静记录仪 / 个人数字外脑 / 全能群聊管家 / 铁壁隐私模式）+ 影子副驾待审草稿与远程审批工单；
  - **会话现场（`⌘2`）**：原生 Master-Detail 双栏实时聊天浏览（左搜群/联系人，右看时间线）+ 内嵌撤回拦截、上下文透视与时间轴；
  - **记忆与人物（`⌘3`）**：合并记忆大脑、私人人物图谱、**可视化表情包纠错馆**（显示缩略图与 `✓ 已锁定` 徽章，支持原地改说明并加 `verified=True` 锁）、知识库与文档语音；
  - **群聊工作台（`⌘4`）**：将 21 项群聊工具收纳为 4 组顶部标签（简报日报 / 洞察待办 / 群务投票 / 规则知识）；
  - **系统与运维（`⌘5`）**：合并运行部署、**可按模块过滤的实时日志**（`[in]` / `[out]` / `[evolve]` / `[guard]` / 仅报错 + 一键复制 50 行）、偏移库与 MCP、用量与配置体检。
- **原生 `⌘K` 全局命令面板（`CommandPalette.swift`）**：任意界面按 `⌘K` 呼出居中毛玻璃浮层，键盘 `↑↓ / ↩` 一键搜页面、搜全部配置项直达、或直接执行启停/静音/场景预设/推今日情报等快捷动作；配套完整 `⌘1`～`⌘5`、`⌘,`、`⌘/`、`⌘R` 快捷键。
- **菜单栏 `NSPopover` 悬浮微工作台（`MenuBarPopover.swift`）**：点击顶部菜单栏图标弹出 `360×440` 原生毛玻璃微窗，不拉起主窗口即可一眼看三灯状态、一键静音/重启、1 秒审批发出影子副驾草稿、推送今日情报海报。
- **单页实时搜索设置（`SettingsForm.swift`）**：彻底替代 13 页配置迷宫，支持按中文标签/说明/配置键即时过滤与分类标签切换。

## 0.13.0 · 自我进化纠错、原生菜单栏副驾、每日情报海报、零依赖 MCP 与偏移热订阅

让个人数字外脑从「会记住」进化到「会听懂纠正并永久牢记」，并补齐原生 macOS 菜单栏常驻体验与外部 MCP 工具生态：

### 新增能力

- **对话纠错自我进化与 `verified=True` 记忆锁定（`botlib/evolve.py` + `botlib/stickers.py` + `bot.py`）**：
  - 在聊天里自然纠正刚发出的表情包（如「这是笔不是烟，这只猫在画画」「你认错了，这是皮卡丘」），3 分钟窗口内自动覆写表情包说明并打上 `verified=True` 锁，此后普通视觉识别永不再覆盖已锁定条目；
  - 同步识别自然语言事实更正（如「我搬到深圳了，不住上海了」「其实我不吃辣」），实时写入 `FactBook` 并保留旧值变更历史。
- **原生 macOS 菜单栏副驾 + 「数字外脑」AppKit 面板（`macos/WeChatBotConsole/` + `gui/server.py` `/api/lifeos`）**：
  - 新增 `NSStatusItem` 菜单栏常驻图标，支持一键打开控制台、直达「数字外脑」面板、一键推送今日情报海报卡片、关闭窗口后静默驻留后台；
  - 新增原生「数字外脑」总控页与「个人外脑设置」页，一站式展示 3 步首装体检、本地微信偏移库、影子副驾待审草稿箱（一键发送/忽略）、私人记忆图谱、五层防线状态、MCP/多通道在线状态与远程运维确认工单。
- **每日个人情报海报卡片（`botlib/intel.py` + `POST /control/intel`）**：
  - 聚合逾期/今日承诺待办、近期联系人关键事实变更、高价值链接线索与待审批草稿，通过 `cardrender` 渲染高清深色 PNG 海报直发微信；支持管理员私聊发送「今日情报」/「情报海报」或从菜单栏一键触发。
- **零依赖原生 MCP 客户端（`botlib/mcp_client.py` + `botlib/agent_tools.py` + `POST /control/mcp`）**：
  - 纯 Python 标准库实现 JSON-RPC 2.0 MCP 客户端，同时支持 `stdio` 子进程与 `http`（含 SSRF 校验与 SSE 响应）服务，自动将外部工具以 `mcp__<server>__<tool>` 暴露给智能体工具循环；
  - 写操作/破坏性工具默认强制仅管理员私聊可用，所有返回自动走敏感密钥脱敏并套上不可信数据隔离边框。
- **微信偏移配置热订阅与 3 步开箱体检（`botlib/offsets.py` + `POST /control/offsets`）**：
  - 自动扫描并校验 `onebot_release/wechat_version/*.json`，支持 HTTPS manifest 订阅检查、SHA-256 完整性校验、路径穿越拦截与原子落盘安装，并提供 3 步开箱就绪度自检。

## 0.12.2 · 修复群聊实机 NameError 并大幅提升动态表情包识别精度

### 修复与增强

- **修复群聊实机回复崩溃（`bot.py`）**：将误写在 `if __name__ == "__main__":` 之后的 `_ONTRACK_QUERY` 移回模块正常位置，补齐缺失的 `from botlib import media as media_mod` 导入，并给 `flush_turn` 增加异常捕获日志；新增 AST 静态回归单测防止此类「单测全绿、实机 `NameError`」问题再次发生。
- **动态表情包识别精度大幅升级（`botlib/vision.py`）**：
  - 新增 `prepare_sticker()`（macOS 原生 `ImageIO` 零依赖实现 + Pillow 兜底），统一为透明底表情铺设纯白背景解决细黑线失真，并对多帧 GIF 动图按时间等距抽取 4 个关键帧拼成带序号的 `2×2` 连贯动作四格图；
  - `prepare()` 与 `describe_sticker()` 统一使用该清晰四格图并叠加 Vision OCR 提字与反误猜提示词，实机 24 帧猫猫画画动图由旧版误判（「叼着小刀/烟」）提升为精准识别（「小猫叼着画笔……」）。

## 0.12.1 · 五层防套话与防提示词注入隐私门禁

针对群聊与非管理员私聊里的直接/间接提示词注入（Prompt Injection）与跨会话隐私套话，建立五层纵深防御：

### 安全强化

- **入站防套话与防注入硬闸（`botlib/guard.py` + `bot.py`）**：新增 `injection`（忽略设定/开发者模式/套取 system prompt/Base64 导出）与 `privacy_probe`（套取其他群/主人私聊/通讯录/本地数据文件）拦截规则；取消 200 字长度绕过缺陷（扩大至 4000 字扫描），并将拦截范围扩展到**所有非管理员私聊与群聊**（仅放行管理员本人私聊）。
- **出站防泄露硬闸（`botlib/outguard.py` + `bot.py`）**：对每条发出消息执行真实配置密钥逐字比对（`api_key / token / event_token / control_token / embedding_api_key`）与私钥/Bearer 正则拦截（命中即整条丢弃）；自动脱敏本机绝对路径（`/Users/...`）、内部文件名（`bot_config.json / semantic.sqlite / usage.db` 等）和原生 `wxid`。
- **工具调用隔离与防偷渡（`botlib/agent_tools.py`）**：`search_kb` 强制按 `chat_key` 隔离防止跨群套取知识库；`read_url` / `web_search` 外部返回套上不可信数据隔离框抵御间接注入；`render_card` 渲染 PNG 卡片前强制过 `outguard.check()` 防止通过图片偷渡密钥。
- **发往模型前密钥永不还原（`botlib/privacy.py`）**：新增密钥/私钥自动脱敏为 `【密钥N】`，且 `restore()` 永不把密钥还原回聊天正文。
- **系统提示安全红线（`botlib/llm.py`）**：开启 `guard_enabled` 时在系统人设末尾自动注入隐私与不可信输入边界声明，并配套新增 11 项红队攻防测试（`tests/test_privacy_firewall.py`）。

## 0.12.0 · 个人数字外脑与影子副驾（Local-First Personal Life OS）

从「被动聊天机器人」正式升维为 **100% 本地优先的个人数字外脑**：引入影子副驾草稿审批、以人为中心的私人记忆图谱（Personal CRM）、随身 Mac 远程指挥台（两级安全审批）与可插拔多通道适配层。

### 新增能力

- **影子副驾 · 草稿审批模式（`botlib/copilot.py` + `POST /control/copilot`）**：
  - 支持按 `off / groups / private / list / all` 策略拦截即将发出的回复（始终放行管理员私聊控制会话，避免审批死锁）；
  - 零额外延迟生成「标准 / 简短 / 礼貌」多语气草稿落盘到 `copilot_drafts.json`，可选悄悄话通知管理员；
  - 管理员可在微信私聊直接说「草稿」「发送 D1」「发送 D1 2」「发送 D1 改成 …」「忽略 D1」，或通过 `/control/copilot` 在控制台审批发送。
- **以人为中心的私人记忆图谱（`botlib/crm.py` + `POST /control/crm`）**：
  - 聚合 `FactBook`（结构化事实与旧值变更历史）、`FollowUpBook`（我答应的 / TA 答应的承诺账本）、`SemanticIndex` / `Brain`（语义上下文）与 `ProfileBook`，一键生成人物记忆卡片与 1–2 句「聊前小纸条」；
  - 管理员私聊支持「人物列表」「关系图谱」「查人 名字」「人物卡片 名字」（可直发高清深色 PNG 卡片图）。
- **随身 Mac 远程指挥台（`botlib/remote_ops.py` + `POST /control/remote`）**：
  - 默认关闭（`remote_ops_enabled=False`），严格限管理员显式启用，绝不支持任意 shell eval；
  - 只读动作（`mac状态` / `看日志` 脱敏 / `找文件` 白名单目录）立即可查；外发本机文件等敏感动作强制走 5 分钟 TTL 编号二次确认（`#R1` → 同管理员回复「确认 R1」才放行），永久封禁 `.ssh` / `.gnupg` / `.aws` / `.env` / `bot_config.json` / 密钥文件。
- **可插拔多通道适配层（`botlib/channel.py` + `POST /control/channels`）**：
  - 抽象统一 `UnifiedEvent`、`ChannelAdapter`、`OneBotChannelAdapter`、`WebhookChannelAdapter` 与 `ChannelHub`；
  - 外部通道（如 iMessage / Telegram / 飞书 / Obsidian 本地桥）可通过 `/control/channels` (`action=ingest`) 将标准化事件汇入同一套本地 `Brain + SemanticIndex + FactBook`，实现跨通道记忆共享。
- **设置表单与隐私门禁（`gui/schema.py` + `.gitignore` + `tools/check_release.py`）**：
  - Web 与 macOS 原生 App 设置新增「个人数字外脑（Life OS）」分组（6 项可视化配置）；
  - 将 `copilot_drafts.json`、`remote_approvals.json` 纳入 `.gitignore` 与 `RUNTIME_DATA_FILES` 发布隐私门禁。

## 0.11.1 · 修复 macOS 卡片图倒置与图片索引回填导入错误

### 修复

- **macOS 原生 AppKit 卡片图镜像倒置（`botlib/cardrender.py`）**：修复无 Pillow 走系统 `swift` 兜底渲染时仅翻转 `cgContext` 未设 `NSGraphicsContext(cgContext: cg, flipped: true)` 导致的文字上下镜像倒置问题；经像素坐标（顶部绿条 `y=38`）与 macOS Vision OCR 正向文字识别双重实证，并补入防倒置回归测试。
- **启动日志图片索引回填报错（`botlib/imageindex.py`）**：替换已移除的旧常量 `DEFAULT_ONEBOT_IMAGE_DIR` 为 `onebot_image_dirs()`，消除 `bot.py` 启动时的 `[image] 回填图片索引失败` 异常。

## 0.11.0 · 智能体全闭环、历史语义回填与可视化配置

在 `0.10.0` 基础上打通工具调用的真实定时提醒与语音副作用、历史记录自动语义化、
知识库同义语义检索、`POST /control/card` 日报卡片直发接口，并将全部智能体与语义记忆开关接入
Web 与 macOS 原生 App 设置表单。

### 变更

- **历史记忆自动语义回填（`botlib/semantic.py` + `bot.py`）**：新增 `SemanticIndex.backfill_from_brain()`，
  启动时后台增量把 `Brain` 中已有的历史聊天记录回填进语义向量库（跳过已索引条目，不阻塞主线程）。
- **知识库语义混合检索（`botlib/kb.py`）**：新增 `KnowledgeBase.search()`（词面重叠 + 离线 256 维语义向量），
  并给 `KnowledgeBase.find()` 增加语义兜底（如问“差旅费用怎么退款”可直接命中“报销标准”），同时让
  `agent_tools` 的 `search_kb` 工具完整可用。
- **Tool Calling 闭环补齐（`bot.py`）**：
  - 接通 `add_reminder` 工具到真实 `remind.parse()` + `SCHEDULES.add()`（支持模型自主设定时提醒）；
  - 接通 `react_multimodal(mode="voice")` 的短语音附发副作用（受 `voice_reply` 开关保护）；
  - 在 `_trace_turn` 中记录每轮工具调用轨迹 `tools`，便于在控制台排障透视。
- **多分组日报卡片与控制接口（`botlib/cardrender.py` + `botlib/control.py` + `bot.py`）**：
  新增 `render_digest_card()` 支持多分组摘要卡片渲染，并新增受 `control_token` 鉴权保护的
  `POST /control/card` 端点，自动化/DSH 可一键渲染并直发高清卡片图到指定微信会话。
- **Web & macOS 原生 App 一键配置（`gui/schema.py`）**：新增「智能体与语义增强」设置分组
  （10 个开关/参数），同时将 `embedding_api_key` 加入 `SECRET_KEYS` 脱敏保护，界面即可一键开启
  Tool Calling 与云端 Embedding。

### 实测

| 项 | 结果 |
| --- | --- |
| 0.11.0 专项单测 | `test_v010_agent_capabilities.py` 新增回填、KB 语义、日报卡片、`/control/card`、Schema 脱敏等用例，全绿 |
| 全量回归 | Python **1286 项 0 failures / 0 errors**；Node **21/21 pass**；`tools/check_release.py` **7/7 通过**；原生 App 重编至 `0.11.0` |

## 0.10.0 · 从命令式机器人进化为智能体助手

补齐聊天机器人最核心的 5 块智能与交互拼图：合并转发解析、按需网页/公众号总结、
语义混合记忆检索与事实冲突归并、受控 OpenAI Tool Calling 工具循环，以及群聊情商避让与
高清摘要卡片图直发。全部纯标准库 + Pillow（macOS 缺 Pillow 时原生 AppKit 兜底），零新增第三方依赖。

### 新增能力

- **微信合并转发解析（`botlib/forward.py` + `botlib/messages.py`）**：解析 `appmsg type=19` 里的
  `<recorditem>`（兼容 HTML 多重转义与嵌套转发），还原说话人、时间与正文并注入上下文，
  把一串聊天记录合并转给机器人即可直接出纪要、提待办、找结论（开关 `forward_parse_enabled`，默认开）。
- **按需网页/公众号正文提取（`botlib/urlread.py`）**：仅在用户明确要求“总结/看看/读一下”或模型调用
  `read_url` 工具时抓取，支持公众号 `#js_content` 与普通文章正文提取；内置严格 SSRF 防护（拦截本机、
  RFC1918 内网、链路本地与重定向内网 IP）和 30 分钟内存缓存（开关 `url_read_enabled`，默认开）。
- **语义混合记忆检索与事实冲突标注（`botlib/semantic.py` + `botlib/facts.py`）**：
  - 本地 SQLite 向量索引（`<state_dir>/brain/semantic.sqlite`），内置零依赖 256 维离线概念簇 + n-gram 语义向量，
    也支持配置 `embedding_model` 走云端 OpenAI 兼容 `/embeddings` 接口，与 `Brain` 做 RRF 混合重排；
    零字面重合的问句（如“最近身体怎么样” → “腰间盘突出卧床”）也可稳定召回；
  - `FactBook` 新增跨人语义搜索 `search()` 与旧值历史附注（`居住地：杭州（曾：上海）`）。
- **受控 Tool Calling 工具循环（`botlib/llm.py` + `botlib/agent_tools.py`）**：
  - 新增 `llm.complete_with_tools()`：支持限步（默认最多 3 步）、全链路 `privacy_mask` 脱敏，
    遇到不支持 `tools` 的网关（HTTP 400/422/501）自动无感降级回普通对话；
  - `agent_tools` 封装 8 个审计过的内置工具：`current_time`、`search_memory`、`search_kb`、`web_search`、
    `read_url`、`add_reminder`、`render_card`、`react_multimodal`（开关 `agent_tools_enabled`）。
- **群聊情商守卫、多模态表达与卡片图直发（`botlib/social.py` + `botlib/cardrender.py`）**：
  - 群里非被 @ 的主动插话遇到吵架/敏感倾诉语境时自动回避，避免不合时宜插嘴；
  - 到期生活事件（面试/看病/答辩/出差等）跟进补充温和不机械的话术提示；
  - `cardrender.render_card_png()` 支持深/浅双色圆角摘要卡片图渲染（优先 Pillow，macOS 缺 Pillow 时自动走原生 AppKit 苹方字体），
    配合 4.2.1 `uploadmsgimg` 直发手机端高清易读卡片图。

### 实测

| 项 | 结果 |
| --- | --- |
| 0.10.0 专项单测 | `tests/test_v010_agent_capabilities.py` + `test_win_imports.py` + `test_facts.py` **29/29 全绿、零告警** |
| 4.2.1 摘要卡片图真机直发 | 渲染 89,986 B 深色卡片 PNG → 4.2.1 `uploadmsgimg` HTTP 200（2.40s），腾讯服务端 `[R3-RESP] img len=548 BaseResponse.Ret=0` |
| 全量回归与 CI | Python **1282 项 0 failures / 0 errors**；Node **21/21 pass**；`tools/check_release.py` **7/7 通过**；原生 App 重编至 `0.10.0` |

## 0.9.11 · 4.2.1 视频与多片文件、零空转优化与 CI

补齐微信 4.2.1（build `270627`）视频发送（`uploadvideo`）与多片文件实机验收，
根治 Frida 17 `slot13` 反复挂卸导致的空闲 CPU 占用，统一 Python 侧 `ffmpeg`
自动探测，并新增 GitHub Actions 双端 CI。

### 变更

- `onebot_release/wechat_version/4_2_1_mac.json`（扩展至 95 键：90 项已填、4 项仅旧版/诊断留空、1 项说明）：
  新增 `r3VideoSend=true`、`videoTaskCtorAddr=0x28a3964`、`videoTaskVtable=0x853f0e8`、
  `videoTaskSize=0x210`、`videoOpcode=0x95`、`videoRespHookAddr=0x28a3b38`、`videoUrl=/cgi-bin/micromsg-bin/uploadvideo`。
- `onebot_release/onebot/script.js`：
  - 新增 `r3SendVideoMessage` 与通用 `r3PatchTopFieldSender()`（自动补齐 `uploadvoice` field 1 / `uploadvideo` field 3 空 `FromUserName`），并接入 `[R3-RESP]` 视频回包探针；
  - **4.2.1 `slot13` 零空转优化**：`r3Init()` 改为先加载 `r3_cache.json` 接管 `seed` 再决定是否挂 `slot13` 捕获 hook；已有 `seed` 时完全跳过 `slot13` 挂载及发送后的反复 `detach/re-attach`，避免触发 Frida 17 `gum_interceptor_gc` 全线程挂起扫描导致长时间空闲高 CPU。
- `botlib/voiceout.py`、`botlib/speech.py`、`botlib/vision.py`：`ffmpeg_binary()` 统一按 `PATH` → `vendor/ffmpeg` → `~/tools/ffmpeg/ffmpeg` → `/opt/homebrew/bin/ffmpeg` → `/usr/local/bin/ffmpeg` → `imageio-ffmpeg` 顺序自动探测，launchd 与原生 App 无需手动配置 `PATH` 即可转码/抽帧/克隆音色。
- 增强 `.github/workflows/ci.yml`：保留原有 `guard` 守卫、`compileall` 与全脚本语法检查，Linux 补齐 `ffmpeg` / `python-docx` / `openpyxl` 跑满全量单测，新增 `macos` job 自动验证 4.2.1 专项回归与 Swift 原生控制台编译。
- `tests/test_win_imports.py`：补齐 PEP 451 `find_spec` 并在模拟 `win32` 前预导入标准库 `shutil`/`subprocess`，修复 Python 3.12～3.15 下导入隔离自检失败。
- `tests/test_docread.py`：对需要可选依赖 `python-docx`/`openpyxl` 的 4 条用例加 `skipUnless` 守卫（CI 仍安装依赖全跑）。
- `tests/test_wechat_421.py`：新增 `uploadvideo` 全套偏移、4.2.1 零空转守卫与 `ffmpeg_binary()` 兜底探测断言。

### 实测

| 项 | 结果 |
| --- | --- |
| 4.2.1 视频发送（`uploadvideo 0x95`） | 1s MP4（12KB）CDN 上传成功 + 自动补齐 `FromUserName` → 服务端 `[R3-RESP]` `len=382`，**`BaseResponse.Ret=0`**（2.41s） |
| 4.2.1 多片大文件（154KB） | 4 片 `uploadappattach`（66B/66B/65B/313B 实时取 `@cdn_...` `attach_id`）+ `sendappmsg` 卡片 `len=430`，**`BaseResponse.Ret=0`**（2.17s） |
| 4.2.1 通讯录导出（`contact.db` 解密） | `botlib.contacts.request_export()` 实机成功导出 `users=12, groups=0` |
| 回归测试（默认 `PATH`） | Python 1270 项 **0 failures, 0 errors**（本机缺可选 `docx`/`openpyxl` 时 4 项干净 skipped）；Node **21/21 pass**；`tools/check_release.py` **7/7 通过**；原生 App `0.9.11` 零 WebKit 链接 |

## 0.9.10 · 微信 4.2.1（build 270627）适配

以 `/Applications/WeChat.app` 4.2.1（`WeChatBundleVersion 4.2.1.35`）为基线，
补齐 macOS 补丁版与 onebot 的偏移配置和版本门槛。

### 变更

- 新增 `onebot_release/wechat_version/4_2_1_mac.json`（88 键：83 项已填、4 项仅旧版/诊断留空、1 项说明）：
  `messageLayout=v4_2_1`、`req2bufSendMode=r3`、`enableSend=true`、`r3ImgSend=true`、`r3AppMsgSend=true`、`r3VoiceSend=true`、`r3PatSend=true`；
  核心收发：`messageFinalizerAddr=0x40deefc`、`sendFuncAddr=0x4d40400`、
  `classAVtable=0x85f2290`、`globalServiceHolder=0x8a11280`、
  `newSendMsgTaskVtable=0x853dc50`（size `0xe0`）、`r3ClosureVtable=0x85f0258`、
  `slot13Addr=0x3c1db48`、`operatorNewAddr=0x6532650`；
  全量 R3 媒体与扩展 CGI：`uploadImageAddr=0x4eed1d4`、`cndOnCompleteAddr=0x3bcbce4`、
  `uploadGetCallbackWrapperFuncAddr=0x3bcb698`、`uploadOnCompleteFuncAddr=0x3bcc998`、
  `downloadImagAddr=0x4fa00a4`、`downloadFileAddr=0x4fa5bb4`、`downloadVideoAddr=0x4fd0110`、
  `uploadmsgimg`（op `0x6e` / ctor `0x288fc78` / vt `0x853e650` / size `0x268`）、
  `sendappmsg`（op `0xde` / ctor `0x2851f3c` / vt `0x853c9a0` / size `0x148`）、
  `uploadappattach`（op `0xdc` / ctor `0x28d73d0` / vt `0x8540918` / size `0x118` / 回包 hook `0x28d75b8`）、
  `sendemoji`（op `0xaf` / ctor `0x28d5ec4` / vt `0x8540758` / size `0xe8`）、
  `uploadvoice`（op `0x7f` / ctor `0x3176684` / vt `0x857ca68` / size `0x168` / 回包探针 `0x3176878`）、
  `sendpat`（op `0x351` / ctor `0x2ae0f24` / vt `0x854aa68` / size `0xf8` / 回包探针 `0x2ae1138`），
  以及 `text`/`img`/`appMsg`/`emoji` 全部 7 路服务端回包探针地址。
- `onebot_release/onebot/script.js`：Message 终结器按 `MSG_OFF` 读取字段（4.2.1 前移 `0x18`）；
  `initAddresses` 加 `{{if}}` 守卫与 `addrConfigured()` 显式跳过；修复 Gadget `HOOK_HOME` 恢复 `r3_cache.json` 持久化；
  **4.2.1 闭包 `+0x30` 回调中和**：克隆 `0x85f0258` 闭包提交非文本 CGI 时将 `+0x30` 置为纯原生 `retOneStub`，彻底根治回包误强转 `NewSendMsgResponse` 导致的 `SIGSEGV`；
  **4.2.1 登录后免手发自动 seed**：`slot13` 自动克隆登录后首个常规 CGI（如 `newsync 0x8a`）的 `0x85f0258` 闭包并中和 `+0x30` 落盘，且 `loginSettled()` 在 `seed` 就绪时立即放行 `CdnManager` 冷启动（免等 60s）；
  **空 `FromUserName` 自动识别补齐**：`r3DetectSelfWxid()` 从 `.bot` 容器 `app_data/login` 读取当前登录账号，`r3PatchAppMsgSender()` / `r3PatchVoiceSender()` 在重启 `onebot` 后 Go 侧 `myWechatId` 为空时自动补齐 `sendappmsg` 与 `uploadvoice` 请求中的 `FromUserName`（和 XML `<fromusername>`），根治服务端 `BaseResponse.Ret=-2`；
  **服务端真实回包探针 `[R3-RESP]`**：挂接各 CGI `slot[3]` `ParseFromArray`（含 `voice` `-8` 回退挂钩），直接输出腾讯服务端真实 `BaseResponse.Ret`；
  补齐 `r3SendImgMessage` / `r3SendAppMsgMessage`（真引用 + 文件卡片）/ `r3SendAppAttachMessage`（`0x28d75b8` 实时捕获真实回包 `attachId`）/ `r3SendEmojiMessage` / `r3SendVoiceMessage` / `r3SendPatMessage` 的真构造器路径，并在 4.2.1 保护旧 4.1.15 硬编码 pat 探针不误挂。
- `wxbot.sh` & `botctl.py`：新增 27042 `ESTABLISHED` 僵尸连接检测（`status` / 链路状态不再把断连 `onebot` 误报为正常）；重启 `onebot` 前等待旧进程真正退出 + 冷却避免 FridaGadget teardown 锁；修正 `-image_path` 尾斜杠 `${IMG_DIR%/}/` 避免临时图落在仓库根目录；`wxbot.sh` 自动将 `$HOME/tools/ffmpeg`、`/opt/homebrew/bin`、`/usr/local/bin` 加入 `PATH` 供 `onebot` 语音转 SILK。
- `gui/deploy.py`、`gui/probe.py`、`gui/index.html`：`SUPPORTED_BUILDS` 改为表，支持 `270135`（4.1.15）与 `270627`（4.2.1）；
  `_patched_app()` 优先识别 27042 运行中补丁版（并在 `environment().patched` 返回版本/构建号）；
  `make_patched_app()` 补传 `env`；`probe.APP_CANDIDATES` 加入 `WeChat-421.app`；
  环境检查、安装源校验、离线 DMG 探测、分享包与部署面板文案同步。
- 新增 `tests/test_wechat_421.py`：覆盖 4.2.1 配置键与偏移格式、多版本 `script.js` 模板渲染与 `node --check`、
  `deploy.py` 构建校验与补丁版识别、`wxbot.sh` 的 `wechat_conf_for_app()` 实测。
- `wxbot.sh`：新增 `wechat_conf_for_app()`，按补丁版 App 的 `CFBundleVersion` 自动选配置
  （`270135`→`4_1_15_55_r3.json`、`270627`→`4_2_1_mac.json`），未知构建或缺少配置直接报错退出；
  `pick_app()` 优先 `WeChat-421.app`；`status` 显示当前配置；可用 `WXBOT_WECHAT_CONF` 覆盖。
- `botctl.py`：链路状态不再按写死的 `WeChat-Bot.app` 进程名判断补丁版，改为按 27042 Gadget
  监听 PID 识别（`WeChat-421.app` 在跑时显示 `PID 48750`）。
- `botlib/transport.py`：HTTP 500 响应体里明确带回 `{"status":"failed","error":...}` 时按确定失败返回
  （`assumed=False`），不再一律归为 `server-error`。此前 R3 拒绝 `reply` 段的
  `send reply failed` 会被当成“可能已送达”，bot 已有的“引用失败改发普通文本”兜底无法触发，
  日志只报 `unconfirmed`。

### 实测

| 项 | 结果 |
| --- | --- |
| addrfind 迁移 | 4.1.15 配置→4.2.1 `0/38`；4.2.0.12 自检 `22/37`；4.2.0.12→4.2.1 `6/37` |
| 4.2.1 配置 | 88 键（83 项已填、4 项旧版/诊断留空、1 项说明）：文本、真引用、图片、小文件、原生表情、语音全部实机拿到腾讯服务端 `BaseResponse.Ret=0`；拍一拍已对齐启用 |
| 模板渲染 | 4.2.1 / 4.1.15 r3 / 4.2.0.12 / 4.1.10 四份渲染 + `node --check` 通过 |
| 免手发自动 seed | 重启 `WeChat-421.app` 登录后 1s 自动从 `newsync(0x8a)` 捕获并中和闭包落盘 `r3_cache.json`；重启 `onebot` 自动接管且 `CdnManager` 0s 免等就绪 |
| 4.2.1 全能连测（真服务端回包 + 零崩溃） | `filehelper` 实机连续跑通，腾讯服务端 `[R3-RESP]` 真实回包全部 **`BaseResponse.Ret=0`**：**文本** `newsendmsg`（1.05s，len=60 Ret=0）、**真引用回复** `sendappmsg`（1.07s，补齐 `FromUserName`，len=406 Ret=0）、**图片上传+发图** `uploadmsgimg`（2.18s，len=548 Ret=0）、**小文件直传+发卡片** `uploadappattach`（309B 真实回包取 `@cdn_...`）+ `sendappmsg`（1.30s，len=430 Ret=0）、**原生表情** `sendemoji`（1.05s，len=70 Ret=0）、**语音** `uploadvoice`（2.33s，`ffmpeg`→SILK 1760B，len=113 Ret=0）；全程 `WeChat-421.app` 零崩溃 |
| R3 自动回复（跨账号） | R3 不支持 `reply` 段：`POST /send_private_msg` → HTTP 500 `{"error":"send reply failed","status":"failed"}`。修复 transport 后 bot 日志 `[out] 引用发送失败（failed），改发普通文本` → `[out] -> 私聊 [ok] 咋了`，onebot `R3 text … result=1`、`buf2resp响应成功`、任务完成 |
| 无 seed 失败路径 | 修正前无 seed 时 `POST /send_private_msg` → HTTP 500 `{"error":"send text failed","status":"failed"}`，日志明确报 `尚无真实 newsendmsg 闭包 clone…`，未静默 |
| 回归 | Node 21/21 通过；`check_release.py` 通过；Python 1257 项 4 failures / 8 errors，均为本机缺 `openpyxl` / `ffmpeg` 与 Windows 导入自检，与本次改动无关 |

## 0.9.9 · 原生 App，不再内嵌浏览器

旧 App 用 `WKWebView` 包住浏览器控制台，打开后系统会额外拉起 WebContent
和 GPU 两个 XPC 进程，空闲时也有几百 MB 常驻内存；窗口的前台调度、动画和
滚动都要经过 WebKit 的进程边界。

### 变更

- 新增 `macos/WeChatBotConsole/Native/`：主题令牌、JSON 客户端、玻璃卡片、
  侧栏、底图、设置表单和 52 个页面全部由 AppKit 绘制；
- `main.swift` 删除 `import WebKit` 与 WKWebView 窗口，改为原生
  `NSWindow` + `ConsoleView`，保留原有的进程守护、端口复用和仓库发现；
- App 仍然只读 `gui/server.py` 的 JSON 接口，浏览器版原样保留，两边数据一致；
- 设置页按 `/api/state` 的 schema 动态生成控件（布尔、数字、下拉、多行、
  密码、数组），保存走同一个 `POST /api/config`；
- 侧栏按钮补齐无障碍角色与 `accessibilityPerformPress`，VoiceOver 和
  UI 自动化都能识别、能点；
- 页面数据加缓存：切回旧页先显示上一次内容再后台刷新；快速切换时旧响应
  不会覆盖新页面；
- 修复窗口固定深色导致「浅 / 深 / 自动」失效的问题。
- 修复侧栏悬停灰底移开后不消失：tracking area 改为 `inVisibleRect` +
  `activeAlways`，hover 判定改走 `hitTest` 并修正父视图坐标换算
  （之前传的是自身坐标，整体偏移一行），滚动和窗口失焦时主动清空；
- 侧栏底部新增 26pt 渐隐遮罩，暗示下面还有分组；滚到底部自动隐藏，
  不拦截点击。

### 验证与实测（1512×945，同一后端）

| 指标 | 0.9.8（WebView） | 0.9.9（原生） |
| --- | --- | --- |
| 主进程 RSS | 98 MB | 132 MB |
| WebKit WebContent | 301 MB | 无此进程 |
| WebKit GPU | 117 MB | 无此进程 |
| 子进程数 | 3（WebContent / GPU / Networking） | 0 |
| 空闲 CPU | 0.0% | 0.0% |

- `otool -L` 检查 App 二进制：不再链接 WebKit / JavaScriptCore；
- 可访问性树逐页检查 52 个页面：52/52 通过，主内容左缘固定在 388pt、
  右缘 1356pt，没有空白页或越界；设置页最多 170 个可访问元素；
- 像素采样：卡片标题峰值 242、正文行 31% 亮像素，深色玻璃卡上可读；
- 导航、主题切换、启动/重启按钮均可点击并触发对应接口。
- 悬停回归实测：移入侧栏条目产生 286,570 像素差异，移出后差异归零；
  渐隐遮罩在最底 26pt 处可见（亮度 186→132→82→48→28），滚到底后消失。

### 本轮修掉的原生布局坑

- `NSScrollView` 的 documentView 不会自动被 Auto Layout 撑高：改成手动
  按内容 `fittingSize` 设高，否则整列文字被压成 2px；
- `NSStackView` 的 `.width` 对齐在 macOS 15.8 上会退化成右对齐：新增
  `FillStack`，给每个 arranged subview 补等宽约束；
- 页面切换时先清空旧页数据，避免新请求返回前渲染成上一个页面；
- 多接口合并改为每线程各写各的 bucket，消除并发写字典的竞争；
- 深色主题的 `muted` / `faint` 对比度提高到 88% / 60%，正文不再发灰。

## 0.9.8 · 正文列居中

侧栏是浮动定位，正文原来只让出侧栏宽度，宽窗口下整列贴着侧栏左对齐，
右边空出一大块，读起来重心是歪的。

### 变更

- 正文列统一上限 1080px，在“侧栏右侧剩余区域”内左右等距居中；
- 侧栏间距与窗口右缘间距使用同一变量，窗口变宽时两侧同步增长；
- 顶栏（标题、状态胶囊、搜索框）跟着正文左缘走，不再比卡片多探出一截；
- 去掉旧的两条 `max-width: 980px` 特例，单栏与双栏页面共用一套居中规则。

### 验证

- 1512×945 真机截图：正文左缘距侧栏 93px、距右缘 93.5px；
- 1280×900 与 1100×900 浏览器实测：左右各 24px，完全对称；
- Python 1257 项测试通过；三种视口 × 26 页几何检查 `bad pages: 0`。

## 0.9.7 · 纯黑底图与线稿剪影

旧版底图是三团绿色径向渐变，深色下并不黑，玻璃卡片的模糊又把它压成一片
发闷的绿雾；侧栏选中态那圈绿色描边在圆角收口处被硬切，看着像断了一截线。

### 变更

- 深色主题底色改为纯黑 `#000`，并关掉深色下的噪点层，空背景采样为 `(0,0,0)`；
- 新增绿色 SVG 线稿底图：双气泡、对话省略号、轨道环、波形、点阵、星芒、
  十字节点与细网格，作为一个整体贴在右下角，浅深两套各自配色；
- 底图挂在根元素背景上，跟着窗口固定，不参与页面滚动；
  侧栏、卡片仍是半透明玻璃，线稿从内容之间的空白处透出来；
- 侧栏选中项去掉整圈绿色描边，改成两端渐隐的 2px 短竖线；
  会话列表选中项同样改为渐隐指示条，不再出现上下硬切的 3px 绿条；
- 线稿透明度按主题区分：深色更清楚，浅色减半，避免在浅底上喧宾夺主。

### 验证

- 真机截图像素采样：右下空白带 `(0,0,0)`，侧栏右缘 `R=G=B`（无绿偏），
  右下角线稿区有连续绿色像素；
- 右下角线稿区在 1512×945 窗口下完整可见，不压住底部卡片内容；
- Python 1257 项测试通过；三种视口 × 26 页几何检查 `bad pages: 0`。

## 0.9.6 · 标题栏不再是一条透明带

0.9.5 把窗口改成透明背景后，顶部那条标题栏没有内容可以绘制，就直接透出了桌面。

### 修复

- 窗口改用 `.fullSizeContentView`，网页铺到标题栏下面，顶部那条由页面自己的
  渐变背景接上，浅色/深色模式都不再出现灰带或透桌面；
- `env(titlebar-area-height)` 在 WKWebView 里取不到值，改由原生侧把标题栏高度
  注入 `--titlebar-h`，内容整体下移，红绿灯不再压在品牌标识上；
- 网页接管标题栏后系统不再把它当拖动区，补了一层只覆盖标题栏右侧的透明拖动条：
  拖动窗口、双击最大化都正常，左侧红绿灯和页面内的按钮不受影响。

### 验证

- 截图像素核对：标题栏与正文同为页面背景（浅色 `232,236,233` / 深色 `8,12,10`），
  没有任何灰带或透明空隙；
- 真实鼠标事件拖动：窗口从 `136,55` 移到 `236,105`；双击标题栏最大化到 1512×888；
- 浏览器版不受影响：`--titlebar-h` 退化为 0，导航仍在 14px；
- 三种视口 × 26 页几何检查全部为 0；Python 1257 项测试通过。

## 0.9.5 · 装到「应用程序」也能直接打开

0.9.4 之前只在仓库里运行 App，把它拖进「应用程序」后第一次双击就暴露了两个问题。

### 修复

- **App 装到「应用程序」后找不到仓库**。原来只沿 App 自身路径向上找 6 层，
  `/Applications` 上面没有仓库，于是第一次启动就弹「找不到仓库」。
  现在按「上次用过的路径 → 构建时写入的 `repo-path.txt` → 常见代码目录」
  依次查找，装好就能直接打开，不用先手动选文件夹；
- **开了多个控制台时连到最旧的那个**。端口扫描只认「第一个能打开的」，
  机器上挂着几个几天前起的进程，界面就会显示旧代码（版本号 `v—`、新样式失效）。
  现在每个控制台在 `/api/state.runtime` 里报告 `root` / `build` 指纹，
  App 只复用「属于本仓库且指纹与磁盘一致」的进程；都不匹配时启动新实例，
  并在窗口上说明跳过了几个旧进程；
- 构建脚本会把仓库路径写进 `Contents/Resources/repo-path.txt`，
  安装版因此能自己找回仓库。

### 验证

- 从 `/Applications` 冷启动：自动找到仓库并启动服务，界面显示 `v0.9.5`；
- 再开第二个实例：复用已有控制台，没有多起一个服务（端口仍只有一个）；
- Swift 与 Python 两边算出的构建指纹一致（`750a6d87…` 同期值）；
- Python 1257 项测试通过（新增 2 项锁住构建指纹与 runtime 身份）。

## 0.9.4 · 空横幅占位与长名称提示

0.9.3 的几何审计只量了「卡片是否溢出」，没有量「隐藏的卡片是否还在占位」。
在 macOS App 的真实 WKWebView 里逐页看渲染时，发现了这两类问题。

### 修复

- `#config-banner` / `#update-banner` 的 `hidden` 被 `.banner{display:flex}`
  盖掉，两个横幅都没有内容时仍会留下一条 18px 高的空玻璃条，把正文整体下推。
  现在 `[hidden]` 真正不参与排版；
- 长群名、长 wxid 被省略号截断后看不到全称。`.lname` 是 flex 项，
  `scrollWidth` 恒等于 `clientWidth`，原来那种溢出检测永远不成立；
  改用脱离文档流的克隆节点测文本宽度，只有真的截断时才挂 `title`。

### 验证

- macOS App 实测窗口（1240×848）逐页截图核对正文右缘 1213 / 窗口 1240，
  与 CSS 的 26px 内边距一致；
- 1240×848、900×620、1440×900 三种视口 × 26 页：横向溢出、空横幅、
  过窄卡片全部为 0；
- Python 1255 项、JS 21 项测试通过。

## 0.9.3 · 桌面级打磨：按需加载与键盘可达性

0.9.2 之后做了一轮系统审计（26 个页面 × 4 种视口，共 104 次几何检查），
并修掉审计里发现的问题。

### 性能

- 首屏请求从 22 个降到 7 个，真正只取链路与最近会话；
- 时间轴、待处理、群内洞察、知识库、群务、用量、备份、日志、语音、表情等
  面板改为第一次打开时才请求，之前每次开窗都会全量拉一遍；
- 空闲轮询从 9 次/16 秒降到 3 次，只保留状态与总览；
- 表单根因修复后首屏仍是 128ms / 124KB，未回退。

### 交互与可达性

- 窄屏抽屉支持 `Esc` 关闭，打开时焦点自动落到当前导航项；
- 表情删除按钮从 8px 放大到 18px；
- 首页区分「已停止 / 正在启动 / 正在运行」，健康接口未响应时不再宣称事件流正常。

### 验证

- 26 个页面 × 4 种视口几何审计：横向溢出、卡片重叠、文字裁切、表头遮挡、
  导航遮挡、点按目标尺寸全部为 0；
- Python 1255 项、JS 21 项测试通过。

## 0.9.2 · 状态文案修正

0.9.1 发布后实测发现：bot 进程刚拉起、健康接口还没响应时，首页仍然显示
「事件流 正常」，会让人误以为消息链路已经通了。

- 首页区分「已停止 / 正在启动 / 正在运行」三种状态；
- 健康接口未响应时明确提示「进程已拉起，健康接口还没响应」，不再宣称事件流正常；
- 微信开着但没注入 Gadget 时，运行中的文案改为「在线（未注入 Gadget）」；
- 新增回归测试，锁住这三种状态的判断。

## 0.9.1 · 产品级控制台与 macOS App

把 40 多个面板从一张长页面整理成带导航的工作台，并提供一个真正的
macOS 应用外壳。后端接口没有破坏性改动。

### 控制台

- 左侧导航按「控制台 / 运行 / 群聊 / 语音与表情 / 配置」五组收纳全部面板；
- 新增总览页：链路状态、今日花费与调用量、本地档案规模、撤回存档、最近会话；
- `⌘K` 搜索设置项、面板和会话，回车直达并高亮目标字段；
- `G → O/C/M/L/R` 单键跳转，滚动位置按页面记忆；
- `/overview` 聚合接口一次返回首页所需数据，任何一块失败只降级该块。
- 修复主栅格：此前 `display: contents` 让每张卡片只剩 1/12 宽，设置页目录
  被压成一列一个字；现在按内容自动切换单栏 / 双栏；
- 补上 `hashchange` / `popstate`，浏览器前进后退和手动改地址都会真正切页；
- 修复顶栏标题多余的「管理」后缀、右栏长文本撑破布局、表情删除按钮过小；
- 720px 及以下顶栏从 100px 收回 56px，状态胶囊改为横向滚动。

### 外观

- 微信绿为主色，完整浅色 / 深色 / 跟随系统三档；
- 液态玻璃：背景模糊、边缘高光、指针跟随的镜面反光；
- 尊重系统「降低透明度」与「减少动态效果」，自动退回不透明背景。

### macOS App

- `macos/微信机器人.app`：`WKWebView` 外壳，双击启动，不打包仓库；
- 自动复用已运行的控制台，旧版服务（无 `/app.css`）不复用；
- 首次访问「文稿 / 桌面 / 下载」时用文件夹选择授权，并保存安全书签；
- 菜单支持重新载入、放大 / 缩小 / 实际大小。

### 性能

- 面板改为按需加载，首屏只取总览所需数据；
- 表单重绘不再重建导航，避免侧栏闪烁与焦点丢失；
- 页面不可见时暂停轮询，回到前台立即补一次。

## 0.9.0 · 时间轴、可恢复发送与安全自升级

这一版没有堆新能力，主要把「出问题时能不能自己看懂、自己修好」补齐。

### 新状态目录与旧数据迁移

默认运行数据从仓库根目录迁到 `state/`。第一次启动新版 bot 时，会把旧版散落在
根目录的 `transcript/`、`brain/`、`usage.db`、`facts.json` 等**白名单内**文件
搬进 `state/`：

- 目标已有同名文件时不覆盖，宁可留两份也不吞数据；
- 每个文件单独搬，单个失败不影响 bot 启动；
- 搬完写 `.migrated-from-root`，之后不再重复扫描；
- `WXBOT_STATE_DIR`、profile、显式 `state_dir` 仍然优先，双开不受影响。

### 预算预警

花到当天额度的 **70%** 和 **90%** 时，各私聊管理员一次：

- 每天每档只发一次，状态落盘，重启不会重复轰炸；
- 发送失败不记账，下一轮还能补；
- 没设预算或没填单价时不触发，不会编一个假数字。

### 拍一拍第三次改发表情

同一个人 60 秒内连拍：第 2 下回更短的一句，第 3 下起不再复读文字，改回一张
已学会的表情。没有可用表情时自动退回短句，不会彻底没反应。

### 会话时间轴

GUI 新增「会话时间轴」：选一个会话，拖动滑块在整段本地档案里来回看。

- 锚点是消息 id，不是下标，中途来新消息也不会跳位；
- 锚点被清理时自动落到该会话最新一条，不会给空白页；
- 消息带原图或缩略图时直接显示，包括正文被清理、只剩同消息缩略图的场景；
- 全程只读本地 SQLite，不联网、不调模型。

### Windows 发送引导与手动补发

发送通道 `not-ready` 时，界面不再只显示一行红字，而会给出分步引导：

- macOS：在补丁版微信里手动发一条文本，点「重新检测」；
- Windows：说明 wcferry 不需要 seed，只检查桥是否在线、事件是否能收到；
- 待补发队列新增「立即补发」，不用等 bot 自己的 15 秒轮询。

### 安全的一键升级

顶部更新横幅和「版本升级」面板都能直接升级，但只允许安全路径：

- 当前目录必须是 git 仓库，且没有未提交改动；
- 只接受 `origin/main` 的 **fast-forward**；本地有独有提交就停下；
- 失败时校验 HEAD，必要时 `reset --keep` 回滚；
- 升级后只重启 bot，不动微信/Gadget；`state/`、`bot_config.json`、`backups/`
  不在版本控制里，升级不会碰。

### 测试

- 新增时间轴、seed 引导、升级安全、预算预警测试；
- 全量 Python 1247 项、Node 21 项通过；
- `budget_alerts.json` 补进 `.gitignore`、分享包排除和发布前校验。

版本号以仓库根目录 `VERSION` 为准；插件包与市场索引同步到同一版本。

## 0.8.3 · 漏网的状态文件与新版本提示

0.8.2 把 `bot.py` 里的运行文件补进了忽略名单，但漏了一类：`botlib/` 和
`wcferry_bridge.py` 也在往 `state_dir` 写文件。这一版把口子堵死，并补上
一个每个用户都会用到的界面能力。

### 还有 10 个运行文件可以被 `git add -A` 带进仓库

最危险的是 `backups/`：配置每保存一次就复制一份旧版过去，里面原样带着
`api_key` 和 `control_token`。`journal/` 则是每日摘要的 Markdown，全是真人
原话。两者之前都没被忽略。同样漏掉的还有：

- `care.json`（情绪关怀状态）、`supervisor.json`（守护进程状态）；
- `contacts_export.json`（通讯录导出，含真实昵称与 wxid）；
- `kb_guide.json` / `kb_glance.json` / `kb_bulletin.json`（知识库派生的群内容）；
- `notice.json`（公告快照）、`wcferry_media/`（Windows 桥下载的图片与语音）。

`tests/test_private_ignores.py` 以前只扫 `bot.py`，所以完全看不到这些。
现在它扫描全仓 Python（含 `botlib/`、`gui/`、`wcferry_bridge.py`），并且能
解析 `DIR_NAME` 这类常量，新增状态文件却忘记忽略时会直接测试失败。

`tools/check_release.py` 也从「检查 `.gitignore` 里有没有写」升级为
「检查真实被跟踪的路径」：规则写错位置、或者在规则生效前就被提交，同样会拦住。

### 界面会提示新版本

打开 GUI 时会在后台查一次 GitHub 的最新 release，有更新就在顶部显示一条横幅：

- 只比较数字版本，`0.8.10` 能正确判为高于 `0.8.9`；
- 首次请求不阻塞：结果在后台线程里拿，`/api/state` 的 8 秒轮询不会被网络拖慢；
- 成功缓存 6 小时、失败 30 分钟后再试，断网时完全不打扰；
- 「跳过这个版本」只跳过当前版本，下一个版本还会提醒；
- 不写任何文件，也不上传任何本地信息。

### 升级

无需迁移。已有的 `backups/`、`journal/` 目录不会被删除，只是不再进入 git。

## 0.8.2 · 藏好数据，也别把拍一拍当普通消息

这一版没有加新能力，修的是三个「看起来正常、实际会出事」的问题。

### 运行数据不再可能被提交

默认 `state_dir` 就是仓库根目录，`usage.db`、`facts.json`、`kb.json`、
`trace.jsonl`、`voiceprints.json` 这些文件会和源码放在一起；`.gitignore`
以前只覆盖了其中一部分，一次 `git add -A` 就会把会话 key、花费、真人原话
和声纹带进公开仓库。

- `.gitignore` 补齐所有 `STATE_DIR` 运行文件（含 `-shm`/`-wal` 与缓存目录）；
- 分享包 `gui/deploy.py` 同步排除，发给别人时也不会带上；
- `tools/check_release.py` 增加强制校验，漏一条就发不出去；
- 新增 `tests/test_private_ignores.py`：直接从 `bot.py` 抽出真实路径问 git，
  以后新增状态文件却忘记忽略会直接测试失败。

### 拍一拍限流不再「漏进模型」

旧实现的 60 秒冷却只挡住了那句固定回复：冷却命中后消息继续往下走，
照样调一次模型。连拍十下等于白烧十轮 token，还可能连回十条。

现在冷却命中会直接结束这一轮，并落一条「拍一拍限流」的跳过记录，
在「为什么没回」里能看到。同时把限流拆成两层：

- 同一个人 60 秒内只回一次，防连拍刷屏；
- 同一会话 15 秒内再来**别人**拍，回一句更短的，不冷落人也不刷屏。

### 界面能认出错位的配置和空着的 wxid

- GUI 以前写死读 `bot_config.json`，不管 `WXBOT_CONFIG`。用隔离实例时，
  界面显示一份、改的却是另一份。现在和 bot / botctl / supervisor 用同一条规则。
- bot 的 `/health` 增加实际配置路径与登录账号，界面发现与 bot 不一致时
  在顶部给出提示，而不是让人对着两份配置猜。
- `bot_wxid` 空着时，bot 从私聊事件里认登录账号并在运行期直接启用
  （拍一拍、@ 判定立刻可用）；界面提供「一键写入配置」。群号不会被误当 wxid。

### 界面稳定性与日志

- 任一可选面板接口失败不再阻断后面的初始化，日志面板不会一直停在「加载中」。
- 日志面板支持关键词过滤、只看异常、一键复制；刷新从 120 行提高到 400 行。
- `bot.log` 超过 8MB 自动滚一份 `.1`，长期运行不会把磁盘写满。
- 界面每 8 秒刷新的微信探针（`lsof` / `otool`）加 15 秒缓存，冷启动 0.45s、
  常规刷新降到 0.25s；点「整条链路重启」会主动清缓存。

### 升级

无需迁移。升级后 `git status` 应当干净；如果之前误提交过运行数据，
请按 [PRIVACY.md](PRIVACY.md) 的步骤清理历史。

## 0.8.1 · 拍一拍有人应

以前有人拍 bot，它要么毫无反应，要么把「张三 拍了拍 豆包」当普通一句话，
让模型猜发生了什么。这一版把拍一拍当成一次真正的交互来处理。

### 拍一拍

- 新增 `botlib/pat.py`：从原始 XML 解析「谁拍了谁」，兼容 4.1.15 的
  `appmsg/type=62` 和更早版本的 `sysmsg/<pat>`。
- 只对「被拍的是 bot」触发；群里拍别人不会被误当成在找 bot。
- 拍一拍与 @ 同级：不受夜间静默、群白名单、「只回 @」限制，也不吃主动接话冷却。
- 立刻回一句短话，不调模型、不花 token，避免等几秒才反应。
  同一会话 60 秒最多回一次，防止被连拍刷屏。
- 三种语气 `pat_style`：俏皮 / 温和 / 简短；总开关 `pat_reply` 默认开。
- 拍一拍会带 `[拍一拍]` 标记进 prompt，模型知道这是碰了一下，不是一句普通消息。
- Windows 的 wcferry 桥同样从 XML 解析，两端行为一致。

### 升级

无需迁移，新配置项按默认值补齐。关掉回应在 GUI「多模态理解」里取消
「回应拍一拍」。

## 0.8.0 · 能读文件、记得更久、回复对得上号

这一版解决三类真实抱怨：「发了 Excel 它看不懂」「聊久了忘了前面定的结论」
「群里回一句，不知道在回谁」。

### 文档理解

- 新增 `botlib/docread.py`：本机抽取 PDF、Word（.docx）、Excel（.xlsx）、
  PPT（.pptx）与常见纯文本/代码文件的正文。只上传抽出来的几段，不上传原文件。
- 长文档按 40 页 / 12000 字截断；表格按行导出，最多 6 个工作表。
- 扫描件 PDF 文字层为空时，自动渲染第 1 页交给视觉模型，不再只能看到文件名。
- 抽取结果按内容哈希缓存（`state_dir/doc_cache`），同一份文件被反复问只解析一次。
- 正文同时写入记忆大脑，之后按内容检索，不必重新发文件。
- 依赖全部可选：缺 PyMuPDF / python-docx / openpyxl / python-pptx 时只返回一句
  「读不了」，不影响这一轮其它回复。
- 开关 `doc_understanding`，默认开。

### 文件内容直接问答

- 新增 `botlib/docqa.py`：问「合同金额多少」「A-100 单价几块」「单号发我」时，
  直接从刚发的文件正文挑行回答，**不调模型、不花 token**，并把原文行摊出来。
- 只答正文里真的出现的行；「总结 / 提炼 / 翻译 / 起草」这类需要理解的问句
  一律交给模型，避免把几行摘录当成结论。
- 开关 `doc_qa`，默认开。

### 长会话不丢结论

- 窗口被 `window_max_lines` 挤出历史的行不再直接丢弃，而是压成一段
  「更早的对话」摘要（保留日期、数字、结论词）继续跟着 prompt 走。
- 只保留有信息量的行，上限 900 字；闲聊和占位符不进摘要。
- 开关 `earlier_context`，默认开。

### 回复挂在原消息下面

- 群里和私聊的文本回复改用 onebot 原生 `reply` 段，客户端里显示成引用回复，
  人多时也能看清在回哪一句。@ 与引用同时存在时，@ 仍只挂第一条。
- 没有 `message_id` 时自动退回普通文本；Windows 的 wcferry 桥不认识 reply 段，
  会把正文当普通文本发出去（丢引用样式，但绝不丢内容）。
- 开关 `quote_reply`，默认开。

### 上下文透视

- 新增 `botlib/trace.py`：每轮记录人设、谁是谁、记忆、画像、事实、速览、检索、
  早前摘要、历史窗口、本轮消息、媒体附注各占多少字符，以及拼装与模型耗时。
- 只存长度和耗时，**不存任何聊天正文**；环形裁剪到 2000 行。
- GUI 新增「上下文透视」面板，用色条看占比，直接回答「这条回复为什么贵」。

### 表情对聊

- 新增 `botlib/stickerchat.py`：对方只发表情时，用一个已学会的同款表情接住，
  不调模型、不花 token。默认关闭；开了也只在纯表情轮触发，同会话 10 分钟一次，
  同一张不会连着回敬。

### GUI

- 新增「文档理解」面板：列出读过的文件、字数、可点开正文预览、可一键清空缓存。
- 新增「上下文透视」面板：每轮色条 + 数字明细 + 平均模型耗时。

### 更像真人

- 分条发送 `bubble_split`：长回复拆成 1–3 条短气泡，@ 只挂第一条，
  不会每次都提醒；单句长文不拆，避免「一句话分两条」的机器感
- 打字节奏 `typing_cps` / `typing_max_delay`：条与条之间按字数停顿
- 失败只补发剩余：第二条失败时，已送达的部分不重发，剩余进补发队列

### 少说废话

- 重复回复抑制 `dedupe_reply`：同一窗口刚说过的内容不再说一遍；
  短句要求几乎完全一致，避免「好的」误判「好的谢谢」
- 微信内「帮助 / 菜单」列出全部管理员命令

## 0.7.1 · 隐私、本机兜底与出站质检

这一版继续补产品化的「边界情况」：发给第三方的东西要脱敏、云端全挂要能靠本机
撑住、模型说错话要拦得住。

### 隐私

- 出站脱敏 `privacy_mask`（默认开）：发往第三方模型前，把手机号、身份证、
  银行卡（Luhn 校验）、邮箱换成本地占位符；模型回复里带回占位符时再还原。
  本机窗口、台账、日志仍保留原话，只有「发出去的那一份」被替换
- 出站质检：复述系统提示整条丢弃，残留占位符和模型特殊 token 清掉；
  拦截原因进「为什么没回」的「安全拦截」分类

### 模型自愈

- 本机模型兜底：云端与备用全挂时切到 Ollama / LM Studio；
  界面「检测本机模型」直接列出已拉取的模型并填入表单
- 改预算前自动备份配置，改错可在「配置备份」回滚

### 检索与提醒

- 模糊回忆：「昨天那个合同怎么样了」这类没有「记得/上次」的问句也能命中历史
- 查询同义扩展（合同↔协议/签约、报销↔发票），召回更稳
- 未回复识别不再把群里的「哈哈」「收到」当成已答复，减少假阴性

## 0.7.0 · 成本与可靠性

这一轮不加花哨功能，只补产品化最缺的三件事：钱看得见、模型挂了自己扛、
后台任务别按聊天价烧。

### 用量与预算

- 新增本地用量账本 `usage.db`：每次调用记 token、耗时、成功/失败和折算花费，
  不存 prompt 内容；老库自动补列，不需要迁移
- 用量面板：今天 / 近 30 天、按模型、按会话拆分、最近每日花费
- 微信内命令「用量 / 今天花了多少 / 还剩多少额度」
- 全局每日预算 `usage_daily_budget`，超了当天直接拒答
- 单会话每日上限 `usage_chat_daily_budget`，防止一个刷屏群吃掉整天额度

### 模型可靠性

- `llm_fallbacks`：主模型连不上、限流或网关 5xx 时按顺序切换备用模型，
  日志留痕；空回复（推理耗尽预算）不算故障，仍走原来的抬高 max_tokens 重试
- `background_model`：摘要、纪要、晨报、周报、跟进话术可单独用便宜模型
- 失败调用也记账，面板能看到失败率与平均延迟
- 熔断：同一模型连续失败 3 次后暂停 60 秒（逐次翻倍，封顶 15 分钟），
  状态落到 `llm_breaker.json`，面板显示「冷却中 / 几秒后重试」
- 本地兜底：模型全挂时，被 @ 或私聊仍回一句「在的 / 晚点回你」，
  每会话 10 分钟一次，不编答案
- 故障私聊告警：熔断后私聊管理员一次（30 分钟内不重复），手机上也能知道
- 花费明细导出 CSV（按天/会话/模型，不含聊天内容），可直接对账
- 配置体检新增成本检查：设了预算却没填单价会报错，避免闸门永不触发

### 修复

- 重要消息雷达会漏掉「这个今天必须给我」这类直接派活：新增「被指派」判据，
  但不会把「今天天气不错」误判成任务

## 0.6.0 · 群内协作能力与多模态增强

这一版把 bot 从「会聊天」推进到「能替群里办事」。群内协作全部是本地规则计算，
不额外花 token。

### 群内协作

- 投票：`发起投票 周五爬山 / 周六唱歌`，回编号计票，改票覆盖，`截止` 出结果
- 接龙：`发起接龙 周六爬山`，`小明 +1` 报名，`取消` 退出，`名单` 看总人数
- 评评理：`帮我评评理 @小王 @小李`，摊开双方原话、共同点和分歧，不判对错
- 周会准备：结论 + 断线约定 + 没人接的问题 + 待跟进承诺，排成一页议程
- 群规小测：知识库/公告自动出选择题，答满判分并列错题
- 公告草稿：用本周确认结论和改过的规则起草，先给草稿不自动发
- 沉默成员盘点：按本地档案列潜水成员，只统计不 @ 人
- 公告变更提醒：公告改行时私聊管理员（默认关闭）
- 定时重发群规：每隔几天重发最新公告或新人指南（默认关闭，只发指定群）

### 上下文与检索

- 背景速览：最新公告、群知识库、最近结论压成一小段随 system 注入，可开关限字
- 图内文字入档：OCR 结果追加进档案，截图内容可被一句话搜到
- 公告自动进知识库；公告按版本保存，支持行级对比
- OCR 结果按文件内容缓存 30 天

### 多模态与语音（随本版一并发布）

- 图片：原图/缩略图/CDN 密文还原，macOS Vision OCR
- 表情包：首次描述入词典，之后只发文字
- 语音：sherpa-onnx 本地转写 + 情绪/环境音标签
- 语音条回复：TTS → 16k PCM → SILK，失败自动退回文字
- 音色克隆：GUI 上传或从微信语音克隆，先本地体检
- 分群组音色、声纹识别、模仿对方语速与情绪、情绪关怀
- 视频抽帧、文件与链接只读元信息

### 记忆与群内知识（随本版一并发布）

- 记忆大脑：本地 SQLite 跨会话检索，撤回原话/原图留档
- 结构化事实、人物画像、分群组提示词
- 群知识库、重复问题、决策账本、结论反转、投票统计
- 群聊纪要、错过回放、接手未回问题、群内黑话、新人指南、往年今天
- 群内洞察：热词、活跃度、人物速查、链接仓库、关系图、话题脉络
- 待办分派、关键词订阅、高危拦截、微信内管理命令

### 运维与观察（随本版一并发布）

- 撤回告警、话题跟进、每日摘要、晨间简报、重要消息雷达（默认关闭）
- 记忆健康度、配置体检、配置备份与回滚、每日归档、脱敏导出
- 「为什么没回」skip 原因归因
- 本地 GUI、统一入口 `botctl.py`、崩溃自愈、多实例 `--profile`

### 修复

- 公告同步知识库时跳过「公告」「群规」这类纯标题行
- OCR 结果改为追加进档案，不再覆盖原消息正文
- 投票平票、第 10 个选项、接龙 `+1` 计入总人数等边界补齐

### 验证

- `python3 -m unittest discover -s tests` → 1057 项通过
- `python3 botctl.py selftest` → 37/37 通过
- `python3 tools/check_release.py` → 通过

## 0.5.0 · Windows 端落地、统一入口与多实例隔离

- Windows wcferry 通道，把注入事件转成 OneBot 11
- 统一入口 `botctl.py`
- 多实例 `--profile`，一套端口一个目录
- GUI 实例归属判断、媒体失败降级

## 0.4.3 · 发布修正与 GUI 守护启动

## 0.4.2 · 安全加固

## 0.4.1 · 发布合规与运行数据隔离

## 0.4.0 · 微信控制、共享任务与原生表情
