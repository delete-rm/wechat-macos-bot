# 微信机器人 · macOS / Windows

[![CI](https://github.com/delete-rm/wechat-macos-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/delete-rm/wechat-macos-bot/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/delete-rm/wechat-macos-bot)](https://github.com/delete-rm/wechat-macos-bot/releases/latest)
[![Platform](https://img.shields.io/badge/macOS-Apple%20Silicon-black?logo=apple)](#前置条件)
[![WeChat](https://img.shields.io/badge/WeChat-4.2.1%20(270627)%20%7C%204.1.15%20(270135)-07C160)](#构建号必须逐位匹配)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)

运行在自己电脑上的**开源个人 AI 微信工作台**：
把一台 Mac 变成带本地长期记忆、多模态理解、可控工具调用和原生 AppKit 桌面控制台的私人 AI 助手——能看图/表情包/文档/视频、听语音并回复语音条、解析合并转发与公众号链接、输出高清日报卡片图，还支持分群人设、知识库与定时提醒。

### 核心亮点

- **不碰原版微信，双开共存**：macOS 复制独立副本并重签（独立 bundle id），原版 `/Applications/WeChat.app` 照常使用、互不干扰。
- **已完整适配微信 `4.2.1`（build `270627`）**：实机验证文本、真引用回复、图片、视频、单/多片文件、原生表情、语音条与卡片图全链路收发（同时兼容 `4.1.15` / `270135`）。
- **原生 macOS Console 2.0 App + 菜单栏微工作台 + 本地 Web 控制台**：支持 `./macos/build-app.sh --install` 编译原生 `微信机器人.app`，提供首屏 5 步交互式新手引导、5 大工作区（驾驶舱 / 双栏会话 / 记忆与表情包纠错馆 / 21 合 1 群聊台 / 系统与过滤日志）、`⌘K` 全局命令面板、4 套一键场景预设与菜单栏 `NSPopover` 悬浮副驾，所有数据与接口默认仅监听本机回环地址。
- **本地优先的个人数字外脑（Life OS · v0.13.0）**：
  - **自我进化纠错学习**：聊天里自然纠正表情包或个人事实（如「这是笔不是烟」「我搬到深圳了」），自动更新并加 `verified=True` 锁，永不再犯同样错误；
  - **影子副驾（Shadow Copilot）**：重要群可切换「起草 → 审批 → 发送」模式，生成标准/简短/礼貌多语气草稿，微信内回复「发送 D1」或在原生 App 面板一键放行；
  - **私人记忆图谱 & 每日情报海报**：聚合事实变更历史、承诺待办与高价值线索，支持「查人 / 人物卡片 / 今日情报」一键生成高清深色 PNG 卡片图直发微信；
  - **零依赖原生 MCP 客户端 + 五层隐私防线**：纯标准库直连外部 `stdio` / `http` MCP 工具（写操作仅限管理员私聊、输出自动脱敏），入站防提示词注入、出站密钥/路径/wxid 硬闸拦截；
  - **随身 Mac 远程指挥台 & 偏移热订阅**：白名单搜文件与二次确认外发，支持 `wechat_version/*.json` SHA-256 校验热更新与 3 步开箱体检。
- **Windows（实验性）**：通过 [wcferry](https://github.com/lich0821/WeChatFerry) 注入官方微信 `3.9.12.51`，由本地桥转成 OneBot 11，`bot.py`、记忆、多模态和 GUI 完全复用。

### 30 秒看懂上手路径（macOS Apple Silicon）

```bash
git clone https://github.com/delete-rm/wechat-macos-bot.git wxbot && cd wxbot
./install.sh                  # 1. 创建 .venv、安装依赖、生成配置并体检
./wxbot-gui.sh start          # 2. 打开本机部署与配置界面（或用 ./macos/build-app.sh --install 装原生 App）
```

> **部署前必读**：这不是一键绿色安装包，需要 **Apple Silicon Mac + 微信 `4.2.1 (270627)` 或 `4.1.15 (270135)`** 以及两次第三方大件下载（`FridaGadget.dylib` 与 `onebot`，见下方[安装](#安装)）。首次登录若未自动捕获发送通道 `seed`，在补丁微信里手动发一条消息即可激活。

**免责声明**：本项目仅供个人学习、研究与自动化实验，请只在**你自己的设备、你自己的账号**上使用。自动化操作微信可能违反腾讯服务条款，任何账号或合规风险由使用者自行承担。本项目与腾讯无任何关联。

## 目录

- [能力](#能力)
- [它是怎么工作的](#它是怎么工作的)
- [前置条件](#前置条件)
- [Windows（实验性）](#windows实验性)
- [安装](#安装)
- [快速开始](#快速开始)
- [统一入口 botctl](#统一入口-botctl)
- [配置](#配置)
- [管理界面](#管理界面)
- [常见问题](#常见问题)
- [项目结构](#项目结构)
- [开发与测试](#开发与测试)
- [已知限制](#已知限制)
- [更新日志](#更新日志)
- [许可证与上游](#许可证与上游)

## 能力

**多模态理解**

| 能力 | 说明 |
|---|---|
| 私聊 / 群聊 | 私聊逐条回复；群聊可只在被 @ 或被叫名字时接话 |
| 图片理解 | 原图、缩略图、CDN 密文都能还原；macOS Vision OCR 提取文字 |
| 图内文字入档 | 图片里的文字写进档案，「上周那张写着单号的截图」也能一句话搜到 |
| 截图问答 | 「截图里金额多少 / 单号发我」走本地 OCR，不传图给模型 |
| OCR 缓存 | 同一张截图只识别一次，按文件内容记 30 天，反复问更快 |
| 表情包理解 | 首次出现时让模型描述并存入词典；之后同一张只发文字，省 token |
| 文档理解 | 本机抽取 PDF / Word / Excel / PPT 正文并摘要进 prompt；扫描件渲染首页给视觉模型 |
| 文件问答 | 「合同金额多少 / A-100 单价几块」直接挑正文行回答，不调模型 |
| 语音 | sherpa-onnx 本地离线转写，音频不出本机 |
| 语音里的情绪 / 环境音 | 同一份推理结果里读出开心/低落与掌声、笑声，零额外开销 |
| 视频 / 文件 | 视频抽一帧给模型；文件可抽正文问答 |
| 合并转发解析 | 解析微信 `type=19` 合并转发聊天记录（含嵌套与转义），直接总结或提待办 |
| 按需网页 / 公众号总结 | 仅在明确要求「总结/看看链接」时抓取正文，内置 SSRF 防护与缓存 |
| 卡片图直发 | 把摘要要点/日程渲染成深浅双色圆角 PNG 卡片图直发微信，手机端更易读 |
| 引用与撤回 | 还原引用对象；撤回前保存原图，客户端仍能看到 |
| 名字与 @ | 从引用和本地通讯录恢复真实昵称，避免把 wxid 当成名字 |
| 配置自检 | 界面与 bot 读的不是同一份配置、或 `bot_wxid` 空着时直接提示，不再静默失败 |

**用语音说话**

| 能力 | 说明 |
|---|---|
| 语音条回复 | 文字 → TTS → 16k PCM → SILK → 微信语音条，失败自动退回文字 |
| VoiceStudio TTS | 本地 ElevenLabs 兼容层，直接要 PCM，不依赖 ffmpeg |
| 克隆音色 | GUI 上传音频或从微信语音克隆；先本地体检时长、有声占比、峰值 |
| 分群组音色 | 不同群/不同人绑不同 `voice_id`，与分群人设对齐 |
| 声纹识别 | 3D-Speaker ERes2Net 本地运行，给群里的语音标出「谁说的」 |
| 模仿对方 | 镜像回语音、跟对方语速、按对方情绪调整语气，三个独立开关 |
| 情绪关怀 | 连着几条语音低落时主动问一句，每天每会话最多一次 |
| 语音周报 | 最近 7 天发了多少条、累计多久、用了哪些音色，纯本地统计 |
| 克隆音色评分 | 用声纹向量算参考音与合成音相似度，给 0–1 的客观分 |

**记忆与上下文**

| 能力 | 说明 |
|---|---|
| 记忆与画像 | 会话记忆、长期摘要、按人聚合的画像、分群组提示词 |
| 记忆大脑 + 语义检索 | 本地 SQLite 倒排 + 256 维离线概念向量 / 可选 `/embeddings` 做 RRF 混合检索，换个说法也能召回 |
| 早前摘要 | 窗口挤出的历史压成「更早的对话」，长群聊不再丢掉之前定的结论 |
| 结构化事实 | 从第一人称原话抽「住哪、做什么、养什么」，支持跨人语义搜索与旧值变更标注 |
| 受控 Tool Calling | 可选开启限步工具循环（`agent_tools_enabled`），模型自主组合查记忆、联网、读链接、画卡片与多模态回应 |
| 群聊情商守卫 | 主动插话遇到冲突/敏感倾诉时礼貌回避；到期生活事件采用温和自然话术跟进 |
| 背景速览 | 每轮自动带一小段群规/公告/结论，模型不用检索就能接住上下文 |
| 联网查梗 | 只在「这是什么梗 / 什么意思」这类问句触发，失败静默降级 |

**群内协作**

| 能力 | 说明 |
|---|---|
| 群知识库 | 说「记住 发版：每周五」就存成固定答案，谁问都直接答；可全局或单群 |
| 公告进知识库 | 新公告自动拆成条目，之后「怎么报名」直接答 |
| 公告版本对比 | 群公告按版本保存，问「公告改了什么」给出行级新增/删除 |
| 公告变更提醒 | 公告改了一行时私聊管理员；默认关闭 |
| 公告草稿 | 用本周确认的结论和改过的规则起草群公告，先给草稿不自动发 |
| 定时重发群规 | 每隔几天把最新公告或新人指南重发到指定群；默认关闭 |
| 重复问题 | 同一问题被问够次数后，用当时群里的原话自动回答；可置顶、可拉黑 |
| 决策账本 | 记下「那就定周五」「就按 A 方案」，并标出是否有人确认 |
| 结论反转 | 同一件事后来改口时标出来，例如周五发版改周四 |
| 投票统计 | 「扣 1」「A 还是 B」自动计票，一人改票只算最后一次 |
| 群内投票 | bot 亲自发起投票，按编号收票、改票覆盖、截止出结果 |
| 群内接龙 | 发起接龙后按回复记名单，支持 `+1`、取消、名单查询 |
| 评评理 | 把双方最近原话摊开、列共同点和分歧，只摆事实不判对错 |
| 周会准备 | 结论 + 断线约定 + 没人接的问题 + 待跟进承诺，排成一页议程 |
| 群规小测 | 把知识库/公告变成选择题，回「1A」答题，答满自动判分并列出错题 |
| 群聊纪要 | 「记一下刚才聊的」输出结论 / 待办 / 没答的问题；可选模型润色 |
| 错过回放 | 「我不在这会儿错过什么了」按最后发言时间挑出值得补看的消息 |
| 接手未回问题 | 被 @ 时把之前没人接的提问一并交给模型，一次答完；每条只提醒一次 |
| 群内黑话 | 有人说「X 就是 Y」就悄悄记进本地词典，之后问「X 是什么」直接答 |
| 新人指南 | 「新人指南 / 群规发我一份」自动拼出群规、常问和最近结论 |
| 往年今天 | 「去年今天在聊什么」翻出往年同一天的原话，纯本地 |
| 沉默成员盘点 | 按本地档案看谁很久没说话，只统计、不 @ 人 |
| 待办分派 | 从「@小王 明天发我」里认出责任人，到期只问该问的人 |
| 微信内提醒 | 「提醒我明天下午三点开会」直接建定时提醒，到点在原会话发出 |
| 日历导出 | 把待办和定时提醒导出成 `.ics`，手机一键加进系统日历 |
| 定时群周报 | 每周固定时间把群周报推送到指定群，按群独立去重 |
| 群内洞察 | 热词榜、每日消息量、人物速查、链接仓库、群内关系图、话题脉络 |
| 关键词订阅 | 群里提到「报价」「招聘」时私聊提醒；不在群里说话、不调模型 |
| 高危拦截 | 群里要求发文件、转账、给密码时明确拒绝，管理员私聊不受限 |
| 微信内命令 | 管理员私聊说「安静 2 小时」「恢复」「状态」「体检」「用量」「预算 5」，不用开界面 |
| 像真人打字 | 长回复自动拆成 1–3 条短气泡、按字数停顿；刚说过的话不会重复 |
| 引用回复 | 文本回复挂在被回的那条消息下面，群里人多也对得上号；Windows 自动降级为普通文本 |
| 表情对聊 | 对方只发表情时用同款表情接住，不调模型；默认关，同会话 10 分钟一次 |

**运维与观察**

| 能力 | 说明 |
|---|---|
| 主动但不打扰 | 撤回告警、话题跟进、每日摘要、晨间简报、重要消息雷达，全部默认关闭 |
| 晨间简报 | 只总结「睡着之后」的夜间窗口，先列事实再让模型写 |
| 重要消息雷达 | 按可解释规则打分（被 @、时间压力、钱/合同/故障），不是关键词 |
| 记忆健康度 | 档案条数、跨度、附件体积与建议，只读检查 |
| 用量账本 | 每次调用的 token、耗时、失败率和折算花费，本地 SQLite，不存 prompt |
| 预算免开电脑 | 管理员私聊「预算 5」直接改每日上限，出门在外也能给刷屏群踩刹车 |
| 每日预算 | 全局和单会话两道硬闸，超了当天直接拒答，避免刷屏烧账单 |
| 备用模型 | 主模型抖动时按顺序自动切换，日志里留痕，不用半夜起来重启 |
| 熔断冷却 | 同一模型连续 3 次失败后暂停 60 秒起，避免每条消息都等一次超时 |
| 本机兜底 | 云端和备用全挂时切到本机 Ollama / LM Studio；断网、欠费也还能回 |
| 本地兜底 | 模型全挂时，被 @ 或私聊仍能回一句「在的」；不编答案、不刷屏 |
| 出站脱敏 | 手机号、身份证、银行卡、邮箱替换成占位符再发给模型，回复自动还原；本机记录保持原话 |
| 出站质检 | 拦截复述系统提示、残留占位符和模型特殊 token；拦下的原因进「为什么没回」 |
| 配置体检 | 指出会静默失效的设置，例如空 `bot_wxid`、写错的晨报时间 |
| 配置备份 | 每次保存前留旧版，最多 30 份，可在 GUI 一键回滚 |
| 每日归档 | 每天摘要存成 Markdown，跨天翻看，不受微信清理影响 |
| 上下文透视 | 每轮各块（人设/记忆/画像/检索/历史/媒体）占多少字符、模型等多久；只存长度不存正文 |
| 脱敏导出 | 昵称/群名/wxid 全部替换后导出 Markdown 或 JSON，可直接提 issue |
| 「为什么没回」 | 把 skip 原因翻成人话并归类，不用再猜 |
| 本地 GUI | 配置、会话、撤回、图片仓库、部署、运行控制、日志、实例概览 |
| 统一入口 | `botctl.py` 一条命令管两端：体检 / 启停 / 状态 / 日志 |
| 崩溃自愈 | 守护模式：异常退出自动重启，10 分钟崩 5 次才熔断 |
| 多实例 | `--profile` 一套端口一个目录，双开互不覆盖 |

> 多模态不是「一次塞进所有东西」：图片、表情、语音、视频、文件各有开关，
> 每轮还有图片数量上限。关掉不用的模态，token 会明显下降。

### 平台支持矩阵

| | macOS | Windows |
|---|---|---|
| 状态 | 完整支持 | **实验性**，链路已打通，真机验证有限 |
| 微信版本 | 4.1.15 / 270135；4.2.1 / 270627（R3 发送） | **3.9.12.51**，不支持 4.x |
| 注入方式 | Frida Gadget + 补丁版副本 | wcferry（`wcf.exe` + `spy.dll`） |
| 原版微信 | 不动，两份可同时在线 | 就是官方微信本身，登录即接管 |
| 收发协议 | OneBot 11 | `wcferry_bridge.py` 转成 OneBot 11 |
| 图片文字 | macOS Vision OCR | 微信自带 OCR（`--ocr`）+ 可选 tesseract |
| 视频抽帧 / 语音转码 | 系统自带 `sips` / `afconvert` | 需要 `ffmpeg` |
| 打补丁 / 重签 | 需要 | 不需要 |

> Windows 的硬限制来自上游：wcferry 主仓库已归档，最后版本只对应微信
> 3.9.12.51；腾讯一旦强制升级到 4.x，这条链路就会失效。

## 它是怎么工作的

```
┌──────────────┐  Frida (27042)  ┌───────────┐   HTTP    ┌──────────┐
│ 补丁版微信    │ ──────────────> │  onebot   │ ────────> │  bot.py  │
│ (小号登录)    │ <────────────── │  :58080   │ <──────── │  :36060  │
└──────┬───────┘   注入 / 发送    └───────────┘   发消息   └────┬─────┘
       │ 文件桥（容器内 app_data）                               │
       └────────────────────────────────────────────────────────┤
                                                                ▼
                                                         ┌────────────┐
                                                         │ GUI :36061 │
                                                         └────────────┘
```

三段链路各有独立故障模式，排查时按层取证：

1. **补丁版微信** 负责收消息、执行发送、落盘图片。它必须真的加载了 Gadget。
2. **onebot** 把 Frida 事件转成 HTTP，并把 bot 的回复交给微信发送。
3. **bot.py** 做触发判断、限流、会话、记忆、模型调用和媒体理解。

Windows 只换掉前两段，第三段完全不动：

```
┌──────────────┐   wcf.exe 注入   ┌──────────────────┐   OneBot 11   ┌──────────┐
│ 官方微信      │ ───────────────> │ wcferry_bridge.py │ ────────────> │  bot.py  │
│ 3.9.12.51    │ <─────────────── │      :58080       │ <──────────── │  :36060  │
└──────────────┘   直接发送       └──────────────────┘   发消息        └──────────┘
```

桥只做协议翻译：入站事件按 `X-Signature: sha1=HMAC-SHA1(body, token)` 签名后
POST 给 bot，出站把 `/send_private_msg`、`/send_group_msg` 落到 wcferry 的
`send_text` / `send_image` / `send_file` / `send_emotion`。

## 前置条件

| 项 | 要求 | 说明 |
|---|---|---|
| 系统 | macOS，Apple Silicon | hook 偏移按 arm64 逆向，Intel 未验证 |
| 微信 | **4.1.15 / build 270135** 或 **4.2.1 / build 270627** | 只认表里的构建，其他构建会被 `gui/deploy.py` 拒绝，见下 |
| 命令行工具 | `xcode-select --install` | `codesign`、`otool`、`swift` |
| Python | 3.9+ | 只用标准库 + `frida` + `Pillow` |
| Node（仅 DSH 插件） | 22.12+ | 只有安装 `dsh-onebot-control` 时需要 |
| DSH（仅插件） | `>=0.1.7-alpha.1 <0.4.0-0` | 当前验证版本 `0.2.2-rc.5` |
| 磁盘 | 至少 3GB 空闲 | 微信副本约 1.4GB，另需安装包与缓存 |
| 可选 | `ffmpeg` | 视频抽帧；`brew install ffmpeg` |

### 构建号必须逐位匹配

同为 4.1.15，至少有两个构建；4.2.1 使用独立的一套偏移：

| build | 版本 | 结果 |
|---|---|---|
| `270115` | 4.1.15 官网当前安装包 | 能登录、能收消息，**发送全部失败且不报错** |
| `270135` | 4.1.15 本项目逆向所用构建 | ✅ 可用 |
| `270627` | 4.2.1（`WeChatBundleVersion 4.2.1.35`） | ✅ 真机验证登录后免手发自动捕获 seed、跨账号入站、通讯录解密导出，以及 R3 文本、真引用回复（`sendappmsg`）、图片（`uploadmsgimg`）、视频（`uploadvideo`）、单/多片文件（`uploadappattach`+`sendappmsg`）、原生表情（`sendemoji`）、语音（`uploadvoice`，需 `ffmpeg`）均返回服务端 `BaseResponse.Ret=0`；拍一拍（`sendpat`）偏移已补齐启用 |

hook 偏移是逐构建逆向的。用错构建不会有报错，只会表现为「发出去的对方收不到」。
`gui/deploy.py` 会硬校验构建号并拒绝不匹配的源；`wxbot.sh` 按补丁版 App 的
`CFBundleVersion` 自动选配置（`270135` → `4_1_15_55_r3.json`，`270627` →
`4_2_1_mac.json`），没有对应配置就直接报错退出。

4.2.1 仅留空 4 个 4.1.15/诊断专用键，启动日志会对跳过的旧 hook 逐项说明，不会静默失败。

## Windows（实验性）

这条链路不复制微信、不重签，改由 wcferry 直接注入官方微信。
**代价是版本被钉死**：只能用 3.9.12.51，且微信 4.x 完全不可用。

### 需要什么

| 项 | 要求 | 说明 |
|---|---|---|
| 系统 | Windows 10 / 11，x64 | 协议层与桥有自动化测试覆盖，**未在真机跑通全链路** |
| 微信 | **3.9.12.51（32 位）** | wcferry 最后支持的版本；装之前先退出微信 |
| Python | 64 位 3.10+ | wcferry 通过 `wcf.exe` 子进程注入，64 位 Python 可用 |
| 依赖 | `pip install wcferry pillow` | `wcferry` 会带上 `pynng` 和 `protobuf` |
| 可选 | `ffmpeg` | 语音转码、视频抽帧；`winget install Gyan.FFmpeg` |
| 可选 | tesseract | 微信 OCR 失效时的图片文字兜底 |

### 安装与启动

```powershell
git clone https://github.com/delete-rm/wechat-macos-bot.git wxbot
cd wxbot

python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
pip install wcferry

copy bot_config.example.json bot_config.json
```

先在 `bot_config.json` 里填好 `api_base` / `api_key` / `model`，
然后一条命令起完整链路（桥 + bot + 守护）：

```powershell
python botctl.py doctor      # 先体检：微信版本、依赖、端口、网关
python botctl.py start       # 起 wcferry 桥 + bot，并交给守护进程
python botctl.py status      # 看实例端口、守护状态、重启次数
python botctl.py logs -n 80  # 出事看这里
python botctl.py stop        # 先停守护再停桥，不会自己又活过来
```

`start` 会自动先拉桥再拉 bot：bot 一启动就要连 58080，桥没起来它只会反复失败。
进程意外退出时守护会按 `1,2,5,15,30,60,120` 秒退避重启，10 分钟内崩 5 次就熔断
并停止重试，避免把日志刷爆。

需要自己控制进程时，也可以**按顺序**手动起两个终端：

```powershell
# 终端 1：注入微信并转成 OneBot 11；会在 58080 起一个兼容接口
python wcferry_bridge.py --ocr --follow-bot-state

# 终端 2：真正的大脑
python bot.py
```

第一次运行 `wcferry_bridge.py` 会拉起微信，扫码登录即可。登录成功后桥会自动
开始收消息，并把通讯录写到 `contacts_export.json`（bot 每 5 分钟读一次）。

也可以直接开 GUI，用「整条链路重启」一键拉起桥和 bot：

```powershell
.\wxbot-gui.bat
# 或手动： python gui\server.py  然后打开 http://127.0.0.1:36061/
```

`wxbot-gui.bat` 支持 `stop` / `status`，双击就起界面并自动开浏览器。
装过 `install.bat` 后它会优先用 `.venv\Scripts\python.exe`——和 macOS 一样，
依赖装在虚拟环境里，用系统 Python 起界面会缺 `PIL`。

界面上的「启动」在 Windows 会**先拉起 wcferry 桥、再拉起 bot**；「停止」会两个
一起收掉，并且是先请求桥自己摘下注入（`/shutdown`），再按进程兜底。顺序不能反：
bot 一启动就要连 58080，桥没起来它只会反复失败。

`taskkill` 只是最后手段：直接杀进程会跳过 wcferry 的清理，注入进微信的
`spy.dll` 留在原地，下次常卡在「注入成功但 RPC 连不上」，只能重启微信。

桥默认以 `--no-block` 运行——微信还没登录时先把 58080 占上，扫码成功后自己接上，
不需要重启桥。通讯录和媒体下载都在后台线程里做，登录那一刻不会被几百次 RPC 卡住。

### 桥的参数

| 参数 | 说明 |
|---|---|
| `--ocr` | 用微信自带 OCR 识别图片文字，注入成 `[图片文字]` 供模型参考 |
| `--follow-bot-state` | 媒体缓存和通讯录跟着 `bot_config.json` 的 `state_dir` 走（推荐） |
| `--no-voice` | 不下载语音，省一次 RPC 和磁盘 |
| `--download-video` | 下载视频本体（默认只留占位符，抽帧需要它） |
| `--room-members` | 通讯录连群昵称一起导，首次较慢 |
| `--no-block` | 微信没登录也先把 58080 服务起起来，扫码后自动接上 |
| `--check` | 只跑协议自检，不连微信 |

GUI 会自动按当前配置拼这些参数（`--ocr`、`--no-voice`、`--download-video`
跟着配置里的多模态开关走），一般不需要手写。

### Windows 上会降级的地方

- **图片文字**：没有 macOS Vision。用 `--ocr` 走微信自带 OCR（要在下载图片前调用，
  桥里已经按这个顺序处理）；失败时如果装了 tesseract 就回退到它，否则只是没有文字。
- **视频**：抽帧依赖 `ffmpeg`，没装就只留 `[视频]` 占位符。
- **语音**：转码依赖 `ffmpeg`；识别仍然是本地的 sherpa-onnx，不上传音频。
- **发送确认**：桥会把自己发出的文本合成一条「来自 bot」的事件，用于发送回执；
  配置里不填 `bot_wxid` 也能正确识别，不会自问自答。
- **表情**：只能发本地已缓存过的表情（按 md5 找图），找不到会明确报错，不静默失败。
- **无补丁版**：不需要 `patch_wechat.sh` / `sign_bot.sh`，这两样在 Windows 上不可用。
- **消息顺序**：桥对每条消息占一个顺序槽位，媒体在别的线程下载，所以「先发图后发字」
  到了 bot 那边仍是原顺序；单张图下载超过 20 秒就先按占位符投递，不会一直挂着。
- **断线兜底**：转发给 bot 失败会重试 3 次，界面状态里的 `dropped` 就是重试后仍失败的条数。
- **进程探活**：Windows 的 `os.kill(pid, 0)` 实际是强制终止，所以状态查询统一走
  `botlib/procutil.py`（`OpenProcess` + `GetExitCodeProcess`），刷新面板不会误杀守护进程。

> 已知风险：wcferry 上游已归档（最后提交 2026-07），微信一旦强制升级到 4.x，
> 注入会直接失效，且没有替代方案。这条分支适合「手上正好有 3.9.12.51」的场景。

## 安装

```bash
git clone https://github.com/delete-rm/wechat-macos-bot.git wxbot
cd wxbot

./install.sh          # 建 .venv、装依赖、生成配置、体检
./wxbot-gui.sh start    # 打开管理界面
./wxbot-gui.sh restart  # 改完配置后重启界面（不会动 bot）
```

装完之后**必须用 `.venv` 里的解释器**。`wxbot-gui.sh`、`wxbot.sh`、
`botctl.py` 会自动优先使用 `./.venv/bin/python`；手动执行时请先
`source .venv/bin/activate`，否则会报 `No module named PIL`。
`botctl.py doctor` 也会检查这一点。

### 补齐仓库里没有的大件

仓库只放源码和脚本。以下文件需要自己下载，放到指定位置：

| 文件 | 体积 | 获取方式 |
|---|---|---|
| `vendor/FridaGadget.dylib` | 约 57MB | 下载 [Frida Gadget 17.5.2](https://github.com/frida/frida/releases/download/17.5.2/frida-gadget-17.5.2-macos-universal.dylib.xz)，`xz -d` 后改名 |
| `onebot_release/onebot/onebot` | 约 64MB 压缩 | 从 [上游 Release](https://github.com/yincongcyincong/wechat_chatter/releases/latest) 下载 `onebot_mac_arm64.tar.gz`，解压后放到该路径；或按上游源码自行构建 |
| 微信 4.1.15 / build 270135 | 约 507MB | 官方历史安装包或你的备份，放到 `version_bin/WeChatMac_4.1.15.dmg` |
| 微信 4.2.1 / build 270627（可选） | 约 512MB | 当前官网 `/Applications/WeChat.app` 即是，可直接打补丁；离线包命名 `WeChatMac_4.2.1.dmg` 放 `version_bin/` |
| 语音模型（可选） | 约 1GB 压缩 | 下载 [sherpa-onnx SenseVoice](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2)，解压到 `vendor/models/` |

精确命令：

```bash
# Frida Gadget
curl -L -o /tmp/frida-gadget.dylib.xz \
  https://github.com/frida/frida/releases/download/17.5.2/frida-gadget-17.5.2-macos-universal.dylib.xz
xz -dk /tmp/frida-gadget.dylib.xz
cp /tmp/frida-gadget.dylib vendor/FridaGadget.dylib

# onebot（上游 Release）
curl -L -o /tmp/onebot.tar.gz \
  https://github.com/yincongcyincong/wechat_chatter/releases/latest/download/onebot_mac_arm64.tar.gz
tar -xzf /tmp/onebot.tar.gz -C /tmp
mkdir -p onebot_release/onebot
cp /tmp/onebot/onebot onebot_release/onebot/onebot
chmod +x onebot_release/onebot/onebot
```

> onebot 与 Frida Gadget 都是**第三方二进制**。下载后请自行核对来源与校验值；
> 本项目不代为分发，也不对第三方构建作担保。

## 快速开始

### 方式一：GUI（推荐）

```bash
./wxbot-gui.sh start
```

打开 <http://127.0.0.1:36061/>，按顺序操作：

1. **本地部署 → 检查环境**：缺什么会标红，并说明缺了会怎样。
2. **生成补丁版微信**：复制、注入、改 bundle id、重签，产物在
   `~/Applications/WeChat-Bot.app`。原版 `/Applications/WeChat.app` 全程不动。
3. **配置模型**：接口地址、API Key、模型名、机器人 wxid。
4. **运行控制 → 整条链路重启**，用手机扫码登录补丁版小号。
5. **在补丁版微信里手动发一条消息**：发送通道需要一个真实的
   `newsendmsg` 闭包当模板，微信每次重启都会失效。这一步不能省。
   GUI 的「待补发」会自动给出分步引导；发完后点「重新检测」即可，
   也可以直接点「立即补发」。

6. **有新版时**：顶部横幅或「版本升级」面板可一键升级。只会对干净工作区做
   `origin/main` 的 fast-forward，有本地改动会拒绝；升级后只重启 bot，
   配置、聊天记录和 `state/` 都不动。

> 如果仓库里还没有 `version_bin/`，先建目录再放安装包：
> `mkdir -p version_bin`。

### 方式二：命令行

```bash
python3 botctl.py doctor      # 先体检：缺什么、怎么装
python3 botctl.py start --with-wechat   # 微信 → OneBot → bot（带守护）
python3 botctl.py status
python3 botctl.py stop
```

只想重启 bot（微信和 OneBot 已经好了）时去掉 `--with-wechat`，几秒就能起来。
`./wxbot.sh` 仍然可用，做的是同一件事的底层版本。

### 签名检查与修复

补丁版是 ad-hoc 签名。主程序**刻意不带** `app-sandbox`：实测加沙盒后，
登录约 14 秒会在字体 XPC（`XTypeXPCClient`）处 SIGTRAP；去掉后稳定运行。
子 app（`XPlayer` / `WeChatHelper` / `WeChatAppEx`）仍保留
`app-sandbox + inherit`，appex 只保留沙盒。

```bash
./sign_bot.sh check     # 只检查，不改文件
./sign_bot.sh repair    # 按正确组合原地重签
```

GUI 的「签名 / 沙盒」一项也会同时校验主程序与子 app；不通过时按提示执行
`./sign_bot.sh repair`。

## 统一入口 botctl

两个平台的底层差别很大（macOS 要补丁版微信，Windows 要 wcferry 注入），
但使用者只需要记一条命令。`botctl.py` 不取代原有脚本，只是把「什么时候
该做什么」收敛到一个入口。

| 命令 | 作用 |
|---|---|
| `python3 botctl.py doctor` | 逐项体检：Python、配置、状态目录、端口、微信链路、模型网关，失败的项直接给出修复命令 |
| `python3 botctl.py start` | 只启动 bot（默认带守护） |
| `python3 botctl.py start --with-wechat` | macOS：连补丁版微信 + Gadget + OneBot 一起拉起 |
| `python3 botctl.py status` | 守护状态、bot 健康、入站是否静默、待补发条数 |
| `python3 botctl.py logs -n 50` | 看最近日志；不带 `-n` 则持续跟踪 |
| `python3 botctl.py stop` | 先停守护再停 bot；macOS 不碰你的原版微信 |
| `python3 botctl.py version --json` | 版本与实例信息，便于脚本消费 |
| `python3 botctl.py install` | 一键部署：建 venv、装依赖、生成配置、体检 |
| `python3 botctl.py autostart on` | 开机自启管理界面（launchd / 计划任务，`off` 关闭） |

### 崩溃自愈

`start` 默认通过 `botlib/supervisor.py` 拉起 bot。守护只做一件事：

- 异常退出 → 1s、2s、5s、15s、30s、60s、120s 退避重启；
- 10 分钟内崩 5 次 → 熔断并写清原因，不再无限重启；
- 正常退出（含 `stop`）→ 不重启。

守护不碰微信本体。补丁版和 wcferry 注入都由各自链路负责，越界重启微信
比不重启更危险。要关掉守护：`start --no-supervise`。

### 双开：一个 profile 一套环境

```bash
python3 botctl.py --profile work start
python3 botctl.py --profile work status
```

`--profile NAME` 会推导出一整套互不冲突的端口，并把状态目录指到
`state/NAME`。两份实例的记忆、提醒、台账、日志完全分开，不会互相覆盖。
同一个状态目录只允许一个 bot（文件锁），误开第二份会明确报错而不是静默双写。

> 注意：`bot_config.json` 里如果写死了 `onebot` 地址，profile 实例仍会用它。
> `botctl status` 会检测并提示该改成哪个地址。

### 升级：先停旧版，别让两份副本抢端口

想留在当前目录原地升级，GUI 的「版本升级」会做安全 fast-forward：
工作区必须干净，只接受 `origin/main`，失败回滚，升级后重启 bot。
手动操作或改过源码时，仍按下面的方式换目录升级。

直接解压新版到另一个目录、旧版还在跑时，两个目录默认用同一组端口。
`botctl.py doctor` 现在会按进程自报的仓库路径区分归属：

- 当前目录的实例在跑 → `已有实例在跑`；
- **另一份副本**在跑 → 明确报「端口被另一份副本占用」，并给出旧目录路径；
- 完全不相干的程序 → 报「被其他程序占用」。

`status` / `stop` 也只操作本目录的进程，不会因为关键字相同就误停另一份副本。
正确做法是先在旧目录 `botctl.py stop`，再在新目录启动；要长期并存就用
`--profile`。

### 开机自启

```bash
python3 botctl.py autostart on      # 开机自动起管理界面
python3 botctl.py autostart status
python3 botctl.py autostart off
```

自启的是**管理界面**而不是 bot 本身：界面起来后会按正确顺序拉桥和 bot，
同时保留「停止」「整条链路重启」这些人工干预入口。macOS 用 LaunchAgent
（`KeepAlive`，进程挂了会自动拉起），Windows 用登录触发的计划任务并以
`pythonw` 运行，不弹黑框。

开了自启之后 `./wxbot-gui.sh stop` 会被 launchd 立刻拉回，这是预期行为；
要彻底停掉请先 `autostart off`。

### 首次运行

缺少 `bot_config.json` 时，`start` 会就地引导生成一份（只问网关地址、
模型名、API Key 三项），文件权限 `0600`。非交互环境自动用默认值。

也可以直接跑安装脚本：

```bash
./install.sh        # macOS / Linux：建 .venv、装依赖、体检
install.bat         # Windows：同上，并检查微信是否为 3.9.12.51
```

## 配置

`bot_config.json` 由 `botlib/config.py` 加载，缺省值完整，常用项如下：

| 字段 | 作用 |
|---|---|
| `api_base` / `api_key` / `model` | 任意 OpenAI 兼容端点 |
| `bot_wxid` | 机器人自己的 wxid，用于识别自己发的消息 |
| `reply_group_when_at` | 群里是否只在被 @ 时回复 |
| `group_whitelist` | 只处理哪些群；留空表示所有群 |
| `image_understanding` / `image_ocr` | 图片理解与 macOS Vision OCR |
| `sticker_understanding` / `sticker_learn` | 表情包理解与词典学习 |
| `voice_understanding` | 本地语音转写 |
| `voice_reply` / `voice_reply_mode` | bot 是否用语音条回复，以及触发方式（要求/随机/总是） |
| `tts_backend` / `tts_voice` | 语音音色后端与音色 ID（VoiceStudio / say / 通用 TTS） |
| `video_understanding` / `file_understanding` | 视频抽帧、文件元信息 |
| `web_search` / `web_search_honest` | 查黑话/热梗，查不到就承认 |
| `max_images_per_turn` | 每轮最多几张图，直接控制 token |
| `usage_input_price` / `usage_output_price` | 输入/输出单价（每百万 token），用于把 token 折算成花费 |
| `usage_daily_budget` | 全局每日预算，超了当天不再调模型；`0` = 不限 |
| `usage_chat_daily_budget` | 单个群/单个人每日上限，防止一个刷屏群吃掉整天额度 |
| `llm_fallbacks` | 备用模型顺序；主模型连不上、限流或网关 5xx 时自动接管 |
| `background_model` | 摘要、纪要、晨报、周报等后台任务单独用便宜模型 |
| `privacy_mask` | 默认开。发往模型前把手机号/身份证/银行卡/邮箱换成占位符，回复里再还原 |
| `local_model` / `local_api_base` | 本机 Ollama / LM Studio 模型；云端全挂时最后兜底 |
| `bubble_split` / `bubble_max` / `bubble_chars` | 分条发送：长回复拆成几条、每条多少字 |
| `typing_cps` / `typing_max_delay` | 分条之间的停顿按字数估算，默认约 5 字/秒、最多 2.5 秒 |
| `dedupe_reply` | 同一窗口刚说过的话不再重复（默认开） |
| `night_targets` / `night_time` | 定时晚安的目标与时间 |
| `control_token` | 可选。启用本机 `/control/*`；至少 24 字符，留空即关闭 |
| `control_media_dir` | 控制端可发送的图片/文件目录；留空用 `<state_dir>/control_inbox` |
| `state_dir` | 运行数据目录；留空用 `state/`（旧版根目录数据会在首次启动时迁移） |
| `control_max_image_mb` / `control_max_file_mb` | 控制端图片/文件大小上限，默认 10 / 25 MiB |
| `control_max_bubbles` | 一次控制发送最多几个气泡，默认 5 |
| `admin_target` | `wechat_notify_admin` 的唯一目标；留空则禁用管理员通知 |
| `schedule_poll_seconds` | 一次性提醒的巡检间隔，默认 15 秒 |
| `quiet_hours` | 群聊夜间静默，例如 `23-8`；被 @ 和私聊不受影响 |
| `facts_enabled` / `facts_prompt_lines` | 从第一人称原话里抽事实，并控制注入几条 |
| `faq_enabled` / `faq_min_asks` | 重复问题自动答，默认关闭；`faq_min_asks` 默认 3 |
| `kb_enabled` | 群知识库：说「记住 发版：每周五」即存 |
| `ocr_qa` | 截图文字问答，先走本地 OCR |
| `ocr_cache` | 同一张图只 OCR 一次，按文件内容缓存 30 天 |
| `image_ocr_archive` / `image_ocr_archive_chars` | 图内文字写进档案，最多存多少字 |
| `notice_to_kb` | 新公告自动拆条目进知识库 |
| `glance_enabled` / `glance_max_chars` | 每轮带背景速览，控制长度以管 token |
| `poll_create_enabled` | 群内发起投票（按编号收票、截止出结果） |
| `roster_enabled` | 群内接龙（报名、`+1`、取消、名单） |
| `arbitrate_enabled` | 评评理：只摊开双方原话，不判对错 |
| `agenda_enabled` / `agenda_days` | 周会准备与回看天数 |
| `quiz_enabled` / `quiz_questions` | 群规小测开关与出题数 |
| `bulletin_enabled` / `bulletin_days` | 公告草稿开关与回看天数 |
| `repush_enabled` / `repush_chats` / `repush_time` | 定时重发群规；默认关闭 |
| `repush_days` / `repush_grace_minutes` | 重发间隔与错过后的补发宽限 |
| `silent_enabled` / `silent_days` | 沉默成员盘点的开关与统计窗口 |
| `notice_alert_enabled` | 公告改动私聊管理员；默认关闭 |
| `slang_enabled` | 群内黑话：有人说「X 就是 Y」就记下，问「X 是什么」直接答 |
| `guide_enabled` / `guide_days` | 新人指南：群规 + 常问 + 最近结论，参考多少天 |
| `chat_remind_enabled` | 微信内自然语言提醒：「提醒我明天下午三点开会」 |
| `handoff_enabled` / `handoff_hours` | 被 @ 时接手没人回的问题，往回看多久 |
| `onthisday_enabled` / `onthisday_years` | 「去年今天」翻几年 |
| `weekly_push_enabled` / `weekly_push_weekday` / `weekly_push_time` | 定时群周报与发送时间 |
| `weekly_push_chats` | 周报发到哪些群，逗号分隔的 `xxx@chatroom` |
| `guard_enabled` | 群内高危请求拦截（文件 / 转账 / 密码 / 冒名） |
| `morning_enabled` / `morning_time` | 晨间简报：睡着之后发生了什么 |
| `radar_enabled` / `radar_min_score` | 重要消息雷达，按可解释打分推送 |
| `journal_enabled` / `journal_keep_days` | 每日摘要归档为 Markdown，默认保留 365 天 |
| `digest_chats` / `digest_targets` | 摘要包含哪些会话 / 发给谁，两者独立 |

> `bot_config.json` 含 API Key 和账号信息，已被 `.gitignore` 忽略。
> 不要提交、不要打包分享。

### 让 DSH 通过 ClawBot 管理这个 bot

仓库附带的 `dsh-onebot-control/` 是一个 DSH 插件。装一个包、启用一个组件，
插件页会出现一张「微信机器人」卡片，同时管理两件事：

- **微信 ClawBot 通道**：扫码绑定官方「微信ClawBot」，在微信里直接和 DSH 对话；
- **本机 onebot**：读取 `http://127.0.0.1:36060/health`、调 `wxbot.sh start|stop`，
  并通过 `POST /control/*` 读取会话尾部、发送文字/多气泡/图片/文件/本地表情、
  查询记忆、创建一次性提醒和通知管理员。

它不会注入微信、操作 Frida 或读取聊天数据库。卡片里的「本机配置」可以填
`projectRoot` 和 `controlToken`；`controlToken` 必须与 `bot_config.json` 的
`control_token` 完全一致。

从 DSH 插件市场安装：

1. 打开「插件 → 发现」，添加索引：

   ```text
   https://raw.githubusercontent.com/delete-rm/wechat-macos-bot/refs/heads/main/dsh-onebot-control/market/index.json
   ```

2. 安装「微信机器人」，在「插件 → 已安装」里启用；
3. 在卡片里扫码绑定微信 ClawBot，然后按需填写 `projectRoot` / `controlToken`。

启用发送功能需要两步：

1. 在 `bot_config.json` 写入至少 24 字符的随机 `control_token`
2. 在 DSH 插件配置里填入同一把 `controlToken`

生成示例：

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

控制接口只监听本机回环地址，要求 Bearer 令牌，并复用正常回复的回声确认与
outbox 语义。`control_token` 与 onebot 自己的 `token` 是两把独立的钥匙。

第一批控制能力包括：

- `POST /control/read`：只读 bot 自己写的 transcript，按会话读尾部或列会话；
- `POST /control/send`：单条文字、最多 5 个气泡（仅第一条 @）、群内最多 @ 5 人、
  控制目录内的图片/文件、本地表情词典里的图片表情，以及已学习表情的原生收藏表情
  （`native_sticker`，需补丁版先捕获到 sendemoji seed/envelope）；
- `POST /control/memory`：只读查询 `MEMORY.md` 和某人的画像结论；
- `POST /control/schedule`：列出、创建、取消持久化的一次性提醒；
- `POST /control/notify`：只发给配置好的 `admin_target`，调用方不能改目标。

发送媒体前，把文件放进 `control_media_dir`（默认 `<state_dir>/control_inbox`），
工具只接受该目录内的相对路径。这样模型即使被聊天内容诱导，也读不到目录外的
`~/.ssh` 之类文件。图片默认 10 MiB，文件默认 25 MiB；微信里文字和图片/文件
是不同消息，不能在一次请求里混发。

微信原生「收藏表情」走补丁版 `script.js` 的 `#emoji:<md5>` 触发器，不需要重建
onebot。它要求 `StickerBook` 里已有 `md5:` 键、原图仍在 `state_dir` 内，并且
补丁版微信至少捕获过一次真实发送（seed/envelope）。首次直接调用会返回 409 和
“请先手动发一条文字或表情”，不会伪装成成功；成功回执只代表 slot13 已提交，
原生表情没有可靠的文本回声。`sha:` 键只能作为普通图片表情发送，不能走原生通道。

`wechat_task` 会在新的 DSH 会话里执行较长的后台任务，结果、工具日志和文本产物
都会写进共享队列；GUI 的「后台任务」和 DSH 卡片看到的是同一份队列。GUI 只负责
入队，DSH 插件是唯一执行器，因此浏览器请求不会拿到启动 agent 的能力。

插件自身的安装、配置和边界说明见
[`dsh-onebot-control/README.md`](dsh-onebot-control/README.md)。

## 管理界面

### 两种打开方式

| 方式 | 适合 | 命令 |
| --- | --- | --- |
| 浏览器 | 任何平台，习惯多标签 | `./wxbot-gui.sh start` |
| macOS App | 双击就开，全原生界面 | `./macos/build-app.sh --install` |

macOS App 从 0.9.9 起不再内嵌 `WKWebView`，整个控制台由 AppKit 原生绘制
（`macos/WeChatBotConsole/Native/`），只通过本地 JSON API 读同一份后端数据，
因此不会再派生 WebKit 的 WebContent / GPU 子进程。它仍然不含业务逻辑：
启动时先找已经在跑的 36061 / 36071 …，找到就直接复用；没有才自己拉起
`gui/server.py`。关闭窗口只会停掉**它自己启动的那个**进程，不会误杀你从终端开的界面。

浏览器版和 App 版共用同一套配置 schema 和接口，所以两边看到的数据一致；
App 更省内存，浏览器版适合多标签、远程排障。

首次打开如果仓库在「文稿 / 桌面 / 下载」下，macOS 会要求授权：点「选择仓库文件夹」
选中仓库根目录即可，之后用安全书签记住，不用再选。也可以随时从菜单
「微信机器人 → 选择仓库文件夹…」重新授权。

> 旧版界面跑在 36061 上时，新 App 不会复用（缺少 `/app.css` 说明是旧服务），
> 会自己另起一个端口并提示版本，避免你给我看到一半旧一半新的页面。

### 控制台布局

新前端把 40 多个面板收进左侧导航，并按任务分成「控制台 / 运行 / 群聊 /
语音与表情 / 配置」五组：

- **总览**：链路状态、今日花费与调用量、本地档案规模、撤回存档、最近会话；
- **⌘K**：搜索设置项、面板名和会话，回车直达并高亮；
- **G → O / C / M / L / R**：依次跳到总览、会话、记忆、日志、运行控制；
- **深浅色与液态玻璃**：左下角可切浅色 / 深色 / 跟随系统，偏好记在本机；
  系统开启「降低透明度」时自动退回不透明背景。

面板是**按需加载**的：打开窗口只取总览需要的链路和用量，进入「会话 / 日志 /
语音 / 部署」等页面时才请求对应数据，后台标签页也不会每 15 秒空转。

GUI 只绑定 `127.0.0.1:36061`，并校验请求来源。可以：

- 编辑并热加载配置；
- 查看会话、撤回记录、图片仓库、待补发队列、记忆、画像、名字、表情词典；
- 管理一次性提醒、查看控制媒体目录，并测试管理员通知；
- 检查环境、生成补丁版、打包分享；
- 启动 / 重启 / 停止整条链路，测试模型与发送通道；
- 查看日志；
- 在「后台任务」里派发、查看、取消与 DSH 共享的后台任务。
- 在「群知识库 / 重复问题 / 决策账本 / 投票与报名 / 群聊纪要 / 错过回放」里
  查看、编辑和删除这些群内能力的数据；它们和微信里的入口共用同一份本地文件。
- 在「群知识库」里批量粘贴群公告，自动按「标题：内容」拆成多条；也可以直接
  生成「新人指南」并发到群里。
- 在「群内黑话」里查看 bot 从聊天里学到的词，手动补一条或删掉学错的。
- 在「投票与接龙」里看 bot 亲自发起的投票票数和接龙名单，只读不对群说话。
- 在「周会准备」里一键生成议程、复制或发到群里。
- 在「公告草稿」里按本周结论和规则改动起草公告，改完再决定发不发。
- 生成群周报后点「发到群里」，或让 bot 每周按配置自动推送。
- 在「记忆健康度」里看档案条数、跨度和附件体积，只读检查，不自动删。
- 在「用量与花费」里看今天/最近 30 天的调用次数、token、平均耗时、失败率，
  按模型和按会话拆分，直接回答「哪个群最费钱」。填了单价才会折算成钱。
  点「导出 CSV」按天/会话/模型导出明细，不含任何聊天内容，可直接用 Excel 对账。
- 在导出面板点「导出日历」，把待办和定时提醒存成 `.ics`。
- 在「配置体检」里看出哪些设置会静默失效，在「配置备份」里一键回滚；
  每日摘要另存为 Markdown，可以在「每日归档」里按天翻看。
- 在「运行控制」里直接静音群聊（30 分钟到 24 小时），私聊和 @ 不受影响。
- 在「语音条」分组里点「拉取音色」列出 VoiceStudio 的音色、点「试听」直接听效果，
  用的都是还没保存的表单值，方便边改边试。

### 让 bot 用语音说话

出站语音走 `文字 → TTS → 16k 单声道 PCM → SILK → 微信语音条`。后端按顺序自动降级：

1. **VoiceStudio**（推荐，可克隆音色）：本地跑
   [debpalash/VoiceStudio](https://github.com/debpalash/VoiceStudio)，桌面版默认监听
   `127.0.0.1:3900`。本 bot 用它的 ElevenLabs 兼容层，直接要 `pcm_16000`，
   所以不需要 ffmpeg 转码。`tts_voice` 填 Voices 页里的 `voice_id`，留空用 `default`。
2. **macOS `say`**：零安装，`tts_say_voice` 可填 `Tingting`、`Meijia` 等。
3. **通用 OpenAI 兼容 TTS**：填 `tts_api_base` / `tts_api_key` / `tts_voice` 后启用。

`tts_backend` 默认 `auto`：VoiceStudio 连得上优先用它，连不上自动落到 `say`，
不会因为"填了地址但服务没开"而一个字都发不出去。所有后端都失败时，这条回复会自动
改发文字，而不是静默丢失。

语音在交给微信前会统一裁掉首尾静音——VoiceStudio 常在尾部留 0.5–1 秒空白，
不裁的话气泡时长会比实际说话长，对方以为卡住了。超过 60 秒会从上限往前找停顿处
切开，而不是把半个字劈成两半。界面里「拉取音色」列出的音色可以直接点选填入 `tts_voice`。

`voice_reply_mode` 控制触发时机，默认 `command`——只有对方说「用语音说」「念一下」
才发；`random` 按 `voice_reply_probability` 抽查；`always` 每条都发。

### 克隆自己的音色

「语音条」分组底部有「克隆一个新音色」，两条入口：

- **上传音频文件**：wav/mp3/m4a/ogg/amr 都行，视频也能直接拖进来。
- **从微信收到的语音里选**：onebot 会把每条语音转成 mp3 存在
  `onebot_release/onebot/audio/`，面板里列出来，可以先点 ▶ 试听再选。

克隆前会本地体检：短于 5 秒、超过 60 秒、大部分是静音、音量太低都会被拒绝，
并直接说清是哪一项不合格。上传后还会用新音色试合成一句，确认它不是哑巴才返回
`voice_id`——VoiceStudio 偶尔会接受一段以静音为主的参考音并建出一个只能输出噪声
的音色，这种坏音色到真发消息时才暴露，比当场报错难排查得多。

参考音建议 10–30 秒、一个人连续说话、没有背景音乐。克隆成功后会自动填入「音色 ID」
并试听一遍。

### 分群组音色

「分群组音色」可以给某个群/某个人单独绑定 `voice_id`：相亲群用一种声音、游戏群用
另一种，没绑定的会话继续用全局音色。key 和分群提示词、对话台账完全一致，直接从
会话下拉里选。绑定文件是 `<state_dir>/voice_profiles.json`，改完下一个请求就生效。

### 更像真人的几个开关

- **对方发语音我也回语音**：镜像对方的说话方式。和 `command/random/always` 正交，
  会叠加生效。
- **跟着对方的语速说**：按这一轮语音的转写字数和有声时长估语速，在 0.8–1.15 倍之间
  微调 `tts_speed`，说得快就快一点。
- **按对方情绪调整语气**：对方语音里是开心，回得轻快；低落就收着说。

### 语音里的情绪和环境音

SenseVoice 在转写之外本来就会输出 `emotion` / `event` / `lang`，原来的代码只取了
文字。现在三个标签都会进提示词，并且是**零额外开销**——同一份推理结果里读出来的：

```
"太好了，今天终于把项目做完了，我特别开心！"  → 语气开心
"哎，这件事让我很难过，真的不想再说了。"      → 语气难过
背景音乐/掌声/笑声                            → 有背景音乐声 / 有掌声声
```

这件事顺带修了一个真 bug：`afconvert` 在部分 macOS 上会对 16k 单声道 WAV 报
`Couldn't set audio converter property (-50)`，而原逻辑在 macOS 上失败后不会退到
ffmpeg。现在会退，并且会复用 `imageio-ffmpeg` 自带的二进制。

### 声纹：谁在说话

群聊里三个人连着发语音，转写出来是三段没主语的文字。声纹把每段语音绑回一个
说话人，提示词就变成「阿明（语音）：我晚点到」。

- 模型是 3D-Speaker ERes2Net（中文，16k，512 维），约 38MB，首次在「声纹」面板里
  点一下就下载，之后离线运行，语音不上传。
- 阈值默认 `0.68`。实测：同一音色不同内容 0.69–0.80，不同音色 0.44–0.66；
  真人录音更离散，可以在界面里微调。宁可多标一个「未知」，也不张冠李戴。
- 私聊里对方发语音会自动登记（`voiceprint_auto_enroll`）；群聊请在面板里手动
  选一条语音注册。

### 情绪关怀

`care_mode` 打开后，对方**连着几条语音**都低落（默认 2 条、30 分钟内），bot 会
主动问一句。约束是硬的：每天每个会话最多一次、深夜不触发、不说教、不追问第二条。
`care_style` 可选 `gentle` / `playful` / `direct`。

### 语音周报

「语音周报」按会话汇总最近 7 天发了多少条语音、累计多久、用了哪些音色，最后一句
是什么。数据来自本地台账，不引模型，也不会把聊天内容发到任何地方。

### 克隆音色评分

克隆成功后，会用声纹向量算「参考音」和「合成音」的相似度，给一个 0–1 的分数——
比反复试听主观判断更可靠。没装声纹模型时返回空值，不编一个假分数。

### 记忆大脑：撤回时光机与跨会话检索

这是本项目依赖**本地 hook** 才做得出来的一项能力：

> 别人撤回的消息，微信客户端里已经没有了；这里还能翻出原话，连原图都能重发。

每一条入站消息、bot 的回复、图片 OCR、语音转写和表情包含义都会写进
`<state_dir>/brain/` 下的本地 SQLite（`brain.db`）和附件目录。中文按单字 +
二元词建倒排索引，不下载词典、不联网、不调用模型，所以检索本身零 token。

只有当你问起旧事时（「还记得上次说搬家的事吗」「翻一下聊天记录」），才会挑
几行最相关的原话注入当轮 prompt，条数和字数都能在界面「记忆大脑」里设。
闲聊不会触发，避免每轮都翻旧账、白烧上下文。

**撤回时光机**：本地 hook 在撤回前就能拿到明文和 CDN 密文，所以撤回事件到达时，
先做三件事——把原话标记进档案、把消息连同附件钉住、再执行「别回复」的逻辑。
顺序不能反：微信撤回后会清理图片缓存，晚一步就只剩一句话。

**存档图回发**：图片一解析出来就复制进档案（按内容 sha1 去重，同一张表情反复发
不会膨胀）。对方说「把上次那张截图再发一下」，bot 直接从档案发原图，
而不是让模型描述它。

界面里的「记忆大脑」支持全文检索、只看撤回、只看图片、查看原图缩略图、
一键重发回原会话，以及「导入历史台账」（把升级前的 `transcript/` 补进索引，
测试数据会被跳过）。

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `brain_enabled` | 开 | 关掉不再写入，也不检索；已有档案保留 |
| `brain_archive_media` | 开 | 图片一到达就归档 |
| `brain_resend_image` | 开 | 允许按需回发存档图 |
| `brain_prompt_entries` / `brain_prompt_chars` | 4 / 900 | 检索注入的条数与字数上限 |
| `brain_ttl_days` / `brain_max_mb` | 180 / 2000 | 按时间和体积淘汰 |

档案目录已在 `.gitignore` 和分享包排除列表里，不会被提交或打进发布物。

### 主动但不打扰

记忆解决的是「发生过什么」，下面这组解决的是「接下来该做什么」和「最近的
群在聊什么」。全部默认关闭，且都只读本地档案。

**撤回告警**：有人撤回时，立刻私聊你一行摘要，而不是等你打开界面才发现。
目标固定取配置里的 wxid，外部请求和模型都不能指定收件人。

**话题跟进**：从原话里识别「我明天把报价发你」「下周三搬家」这类带具体时间的
承诺，到期在**对应会话**里问一句。规则很克制：

- 只认能落到具体日期的说法，不认「以后」「改天」；
- 主语取动作词之前的人称，避免把「明天发你」里的「你」当成承诺人；
- 当天 10 点后才问，刚说完至少隔两小时，0–8 点静默；
- 每个话题只问一次。已经拼进某轮回复的会标成「已带入对话」，轮询不会再问；
- 会话最近 30 分钟有人说话就不插话，避免打断正在进行的讨论。

**每日摘要**：固定时间把当天各会话压成一条便条发给你。`digest_chats` 决定
**汇总哪些会话**，`digest_targets` 决定**发给谁**；两者分开，避免填了自己的
wxid 之后摘要内容也只剩私聊、结果一条都没有。模型失败自动退回纯统计，
不重试、不卡线程。

**群内洞察**：最近 7 天的热词榜和每日消息量。热词按「有几个不同的人用过」
排序，一个人刷屏不会顶榜；统计排除 bot 自己的话，也不调用模型。

**人物速查**：在微信里问「阿明是谁」，直接返回本机档案里这个人在**当前会话**
的原话摘录。限定当前会话是有意的：群里问起某人时，不该把他私聊或别的群的
内容带过来。

**关键词订阅**：群里提到「报价」「招聘」等词时私聊提醒你。规则可以限定到
某个群；同一规则 10 分钟内只提醒一次。它不在群里说话，也不触发模型回复。

**撤回前后文**：在「记忆大脑」里点任意一条记录的「前后文」，能看到它前后
几句。很多撤回单看一句没意义，接上上下文才知道对方在撤什么。

界面右侧对应五个面板：话题跟进、群内洞察、人物速查、撤回前后文、关键词订阅。
其中人物速查默认只列材料，「用模型概括」才花 token。

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `recall_alert` / `recall_alert_target` | 关 / 空 | 撤回即时私聊告警 |
| `followup_enabled` / `followup_grace_days` | 关 / 2 | 话题跟进与宽容期 |
| `digest_enabled` / `digest_time` | 关 / 22:30 | 每日摘要与发送时间 |
| `digest_chats` | 空 | 汇总哪些会话；空 = 全部 |
| `digest_targets` | 空 | 发给谁；空 = 管理员目标 |
| `digest_use_model` | 开 | 关掉只发统计，不花 token |
| `watch_enabled` / `watch_target` | 关 / 空 | 关键词订阅与收件人 |

订阅规则、待办和摘要日期都写在 `<state_dir>`，不进仓库、不进分享包。

## 多模态发送

控制端现在支持一次请求发多条不同气泡（`parts`），以及单独发视频：

```json
POST /control/send
{"target": "wxid_xxx", "parts": [{"text": "看这个"}, {"image": "photo.jpg"}]}
```

```json
{"target": "wxid_xxx", "video": "clip.mp4"}
```

微信里文字、图片、视频、语音、文件是不同气泡，所以每个 part 仍然只放一种类型；
`parts` 只是把它们按顺序串在**一次调用**里，中途失败会明确返回「发到第几条、
后面没发」，不会假装全成功。媒体文件必须放在 `control_media_dir` 内，路径越界、
扩展名不符、超大小都会被拒绝。

界面的「连通测试」里可以直接选类型：纯文本 / 图片 / 视频 / 文件 / 文字 + 图片。

## 群里的免 token 能力

这些入口都只读本机档案或做规则计算，命中时**不调用模型**，所以在群里用
不会额外花钱；回答里出现的都是真实聊天原话或统计结果，而不是让模型回忆。

| 在微信里说 | 得到什么 |
|---|---|
| 记住 发版：每周五下午四点 | 存进群知识库；之后问「什么时候发版」直接答 |
| 忘掉 发版 | 删除这条知识 |
| 怎么报名 / 群规是什么 | 命中知识库时直接答，没命中才走正常对话 |
| 上次到底定的什么 / 报价那事定了吗 | 决策账本里的结论，标出是否已确认 |
| 这个结论变过吗 / 之前是不是改过口 | 标出前后不一致的两条结论 |
| 投票结果 / 报名统计一下 / 谁扣 1 了 | 按选项统计人数和名单，改票只算最后一次 |
| 记一下刚才聊的 / 整理 2 小时 | 结论 / 待办 / 没答的问题；加「用模型」才润色 |
| 我不在这会儿错过什么了 | 从你最后一条发言算起，按重要性挑出要补看的消息 |
| 截图里金额多少 / 单号发我 | 本地 OCR 找对应行，并提示核对 |
| 合同金额多少 / 表里 A-100 单价几块 | 直接从刚发的 PDF / Excel 正文挑行，不调模型 |
| 答错了 | 把上一条自动回答的问题拉黑，不再自动答 |
| 新人指南 / 群规发我一份 | 用群知识库 + 新人常问 + 最近结论拼一页，不花 token |
| DSH 是什么 / 这个梗啥意思 | 命中「群内黑话」词典就直接答；没命中才走模型 |
| 去年今天在聊什么 / 往年今天 | 翻出往年同一天的原话，跨年也能查到 |
| 提醒我明天下午三点开会 | 直接建定时提醒，到点在这个会话里发出 |
| 这周群里怎么样 | 本周统计 + 环比上周；也可以在界面里点「发到群里」 |
| 谁还没回 / 有什么漏掉的 | 列出没人接的提问；被 @ 时会自动顺带答一遍 |
| 发起投票 周五爬山 / 周六唱歌 | bot 发一条带编号的投票，之后回「1」「2」计票 |
| 截止 / 投票结果 | 结束投票并给出票数、名单和领先项 |
| 发起接龙 周六爬山 | 之后回「小明 +1」自动报名，`+1` 会计入总人数 |
| 名单 / 几个人了 | 输出当前接龙名单和总人数 |
| 取消 / 不去了 | 从接龙里退出 |
| 帮我评评理 @小王 @小李 | 摊开两人最近原话、共同点和分歧，不判对错 |
| 公告改了什么 / 最新公告 | 行级对比两版公告，或直接给最新一版 |
| 周会准备 / 例会要聊什么 | 结论 + 断线约定 + 没人接的问题 + 待跟进承诺 |
| 群规考试 / 来个群规小测 | 把知识库或最新公告变成选择题，按「1A」作答 |
| 帮我拟个公告 | 用本周确认的结论和改过的规则起草，先给草稿 |
| 谁很久没说话了 / 沉默成员 | 按发言时间列出潜水成员，只统计不打扰 |

管理员私聊还支持 `安静 2 小时`、`恢复`、`状态`、`体检`。静音只挡群聊里
非 @ 的主动接话，私聊和 @ 始终可用。

> 所有自动回答都有开关（`faq_enabled` / `kb_enabled` / `ocr_qa` / `slang_enabled`
> / `guide_enabled` / `chat_remind_enabled`），默认只开知识库、OCR、黑话、指南和
> 微信内提醒；重复问题是按群里的真实答案复用，建议先观察几天再开。
> 「往年今天」和「接手未回问题」也各自有开关，关掉后完全不会读那部分数据。

## 常见问题

**能收到消息，但发不出去**
发送通道缺 seed。在补丁版微信里手动发一条消息即可。界面「发送通道」会显示
`not-ready`，此时回复会进入补发队列，不会丢；「待补发」里有分步引导和
「立即补发」。Windows 走 wcferry，不需要 seed，按同一块提示检查桥即可。

**登录后窗口消失**
先跑 `./sign_bot.sh check`。主程序**不应**带 `app-sandbox`；子 app 必须带
`app-sandbox + inherit`。不要再使用「给主程序补回沙盒」的旧修复方式，
它会导致同样的崩溃；请用 `./sign_bot.sh repair` 恢复正确组合。

**图片显示「没加载出来」**
图片理解依赖 `img_tmp`（明文）、`cdn_dump`（密文）、`image_store`（秒传复用）
三个目录。界面「图片仓库」能看到规模；一直是 0 时检查补丁版容器路径是否正确。

**群里 @ 显示成 wxid**
名字表还没建立。点「谁是谁 → 从通讯录同步」，或等别人引用一次消息。

**GUI 显示 `not-ready`**
这是发送通道状态，不是 bot 挂了。手动发一条消息后会自动恢复并补发。

**模型报 `stream disconnected` / 图片数量超限**
通常是网关或代理截断。先把每轮图片数降到 1–2 张，确认代理稳定，再逐项打开模态。

**补丁版窗口截不到图**
微信对补丁版窗口启用了防截屏。人眼可见，但 `screencapture`、Computer Use
拿到的是下层内容。判断存活请看进程、`lsof :27042` 和事件流时间戳，不要用截图。

## 项目结构

```
bot.py                主进程：事件循环、限流、发送、定时任务
botlib/               解析、媒体、记忆、画像、提示词、传输、撤回
gui/                  本地 HTTP 服务、单页管理界面、部署与打包
wcferry_bridge.py     Windows 桥：wcferry 收消息、媒体下载、OneBot 11 兼容接口
botlib/wcferry_protocol.py  wcferry 消息 ↔ OneBot 事件与发送计划的纯逻辑
onebot_release/       onebot 脚本与各版本微信偏移表（二进制不进仓库）
wechat_chatter/       上游 wechat_chatter 的逆向工程与 Go 源码（GPL-3.0）
dsh-onebot-control/   可选 DSH 插件：一张卡片管理 ClawBot 通道与本机 onebot
tools/check_release.py 发布前检查：链接、大件、隐私、许可证
tests/                单测，不依赖微信和网络（含 wcferry 协议层）
patch_wechat.sh       打补丁 / 注入 / 重签 / 安装
sign_bot.sh           校验或修复签名与 entitlements
wxbot.sh              命令行启停整条链路
wxbot-gui.sh          启动本地 GUI
```

## 开发与测试

```bash
python3 -m unittest discover -s tests -v
node --test tests/*.test.mjs
python3 tools/check_release.py
```

单测只覆盖纯逻辑（解析、提示词、限流、会话合并、发送状态机等），
不启动微信、不发网络请求。CI 在 macOS 上跑同一套测试与 shell 语法检查。

`tests/test_wcferry_e2e.py` 是唯一一条跨进程链路测试：假 wcferry →
真实桥（真 HTTP + HMAC 签名）→ 真实 `bot.Handler`，只把 `llm.complete`
换成桩。Windows 上"图先到、字后到"的排序、OCR 注入、回复回发都在这里验证。
它在 macOS 上也能跑，所以不用 Windows 机器就能回归这条链路。

想在 Linux/macOS 上确认 Windows 兼容性（不引入 `fcntl`/`pwd`/`grp`/
`termios` 这类 POSIX 专有模块），可以屏蔽这些模块后导入所有模块，见
[`docs/engineering-notes.md`](docs/engineering-notes.md) 的「Windows 移植检查」。

工程细节见 [`docs/engineering-notes.md`](docs/engineering-notes.md)：
为什么发送会静默失败、`wxgf` 图片怎么解、缩略图覆盖多少场景、
哪些设计是刻意不做。文中示例已脱敏。

## 已知限制

- 只适配过 macOS arm64 与微信 4.1.15 / build 270135、4.2.1 / build 270627；换构建要重新逆向偏移。4.2.1 已真机验证登录后免手发自动捕获 seed、跨账号入站文本、通讯录导出，以及 R3 文本（`newsendmsg`）、真引用回复（`sendappmsg`）、图片（`uploadmsgimg`）、视频（`uploadvideo`）、单/多片文件（`uploadappattach` + `sendappmsg`）、原生表情（`sendemoji`）、语音（`uploadvoice`，需 `ffmpeg`）均返回腾讯服务端 `BaseResponse.Ret=0`；拍一拍（`sendpat`）偏移已补齐启用，待群聊/好友实机验收。
- Windows 只支持微信 **3.9.12.51（32 位）** 加 wcferry，微信 4.x 无解；
  wcferry 上游已归档，微信强制升级后这条分支会直接失效。
- Windows 没有补丁版、seed 捕获和「客户端可见自己发言」；选自发送回执只能靠桥合成事件。
- Windows 的图片文字依赖微信自带 OCR 或 tesseract，视频/语音转码依赖 `ffmpeg`，缺失时降级。
- seed 只能在补丁版里手动发一条消息捕获；重启后第一条回复会先失败，但会补发。
- R3 直发不写微信本地库，bot 自己的发言在本机客户端不可见。
- 图片仓库只覆盖曾经成功拿到过的图；全新秒传图依赖缩略图。
- 缩略图匹配按「会话 + 时间窗」，同会话连续多图仍有小概率认错。
- 联网搜索只查词义，不查完整新闻；上游搜索源改版会静默降级。
- 补丁版登录的是独立容器，看不到原版微信的历史聊天记录。
- 出站语音条只有 macOS 能做：Go 侧用 ffmpeg + pilk 转 SILK 后走 CDN 上传。
  wcferry 的官方 SDK 没有发语音接口，Windows 上会被明确拒绝并退回文字。
- 语音条最长 60 秒（微信上限），超过会截断；短于 0.6 秒的会拒绝发送。
- 语音条没有回声确认，`ok` 只代表 onebot 已把任务提交给微信。

## 更新日志

完整的历史见 [CHANGELOG.md](CHANGELOG.md)。当前 0.9.6 的主要变化：

- **标题栏与页面连成一体（0.9.6）**：顶部不再是一条透明带或系统灰条，网页背景直接铺到
  标题栏下面；拖动窗口、双击最大化都保留。

- **装到「应用程序」直接可用（0.9.5）**：App 会记住仓库路径，不再要求第一次
  启动先手动选文件夹；开了多个控制台时只复用当前代码的那个，不会连到几天前的旧进程。

- **空横幅占位（0.9.4）**：没有更新或配置告警时，页面顶部不再留一条 18px 高的
  空玻璃条；长群名和长 wxid 被省略号截断时，悬停可以看到完整名称。

- **运行数据集中到 `state/`**：默认目录从仓库根目录迁走，首次启动自动搬运
  白名单内的旧数据，不覆盖同名文件、失败不阻断启动；双开和显式目录仍然优先。
- **预算预警**：花到当天额度 70% / 90% 时各私聊管理员一次，每天每档一次，
  状态落盘，重启不重复；没预算或没单价时不触发。
- **拍一拍连拍**：第 2 下回更短的一句，第 3 下起改回一张已学会的表情，
  没图时自动退回文字。
- **会话时间轴**：GUI 里选会话、拖滑块在整段本地档案里来回看；锚点用消息 id，
  锚点被清理时自动落到最新一条，带原图/缩略图的消息直接显示。
- **Windows 发送引导**：通道 `not-ready` 时给出分步说明，明确 Windows 不需要
  seed；待补发队列可「立即补发」，不用等 15 秒轮询。
- **安全一键升级**：只接受干净工作区 + `origin/main` fast-forward，失败回滚；
  升级后只重启 bot，配置与 `state/` 不动。

- **隐私补漏（0.8.3）**：`botlib/` 和 `wcferry_bridge.py` 也会往 `state_dir` 写文件，
  `backups/`（整份配置副本，含 api_key）、`journal/`（每日摘要）、`care.json`、
  `contacts_export.json` 等 10 项此前没被忽略。现在补齐规则、分享包排除与
  发布前真实跟踪路径校验，测试改为扫描全仓 Python。
- **新版本提示**：GUI 打开时后台查询 GitHub 最新 release，有更新在顶部提示，
  可跳过当前版本；版本号按数字比较，检查失败静默且不阻塞界面。
- **隐私修复**：默认落在仓库根目录的 `usage.db`、`facts.json`、`kb.json`、
  `voiceprints.json` 等运行数据以前没被全部忽略，`git add -A` 会提交真人原话；
  现已补齐忽略规则、分享包排除和发布前强制校验，并有测试防回归。
- **拍一拍限流**：冷却命中不再漏进模型（旧实现会照样调一轮）；同一人 60 秒一次，
  同一会话 15 秒内别人再拍会回更短的一句。
- **界面纠错**：GUI 支持 `WXBOT_CONFIG`，与 bot 不一致时顶部提示；`bot_wxid`
  没填时从事件流识别登录账号并可一键填入。
- **日志面板**：关键词过滤、只看异常、一键复制，刷新 400 行；可选面板失败不再
  阻断整页加载；`bot.log` 超过 8MB 自动滚动。
- **拍一拍**：有人拍 bot 时立刻回一句短话，不调模型、不花 token；
  只认「被拍的是 bot」，群里拍别人不触发；同一人 60 秒一次，
  同一会话 15 秒内别人再拍回更短的一句。
- **文档理解**：本机抽取 PDF / Word / Excel / PPT 正文进 prompt，扫描件渲染首页；
  「合同金额多少」这类字段问题直接从正文挑行回答，不调模型。
- **长会话**：被窗口挤出的历史压成「更早的对话」摘要继续带上，不再丢掉之前定的结论。
- **回复对得上号**：文本回复改用原生引用回复；Windows 桥自动降级为普通文本。
- **上下文透视**：每轮各块占多少字符、模型等多久，界面里用色条看清楚。
- **表情对聊**：只发表情时用同款表情接住，默认关闭。
- **隐私与自愈**：出站脱敏（手机号/证件/银行卡/邮箱）、出站质检（拦系统提示
  泄露与占位符残留）、本机 Ollama/LM Studio 兜底、微信内改预算。
- **成本与可靠性**：本地用量账本、按群花费归因、CSV 对账、每日预算与单会话上限、
  预算柔性降级、备用模型自动切换、熔断冷却、模型故障私聊告警、本地兜底回复。
- **群内协作**：投票、接龙、评评理、周会准备、群规小测、公告草稿、沉默成员盘点、
  公告变更提醒、定时重发群规。
- **上下文与检索**：背景速览、图内文字入档、公告进知识库与版本对比、OCR 缓存。
- **随本版一并发布的 0.5.0 之后能力**：语音条、音色克隆、分群组音色、声纹识别、
  情绪关怀、晨间简报、重要消息雷达、群内洞察与关系图、配置体检/备份、脱敏导出。

版本号以仓库根目录 `VERSION` 为准，插件包与市场索引同步。

## 许可证与上游

本项目以 **GPL-3.0** 分发，见 [LICENSE](LICENSE)。

包含或依赖的第三方项目：

- [yincongcyincong/wechat_chatter](https://github.com/yincongcyincong/wechat_chatter)：
  onebot / Frida hook 层，GPL-3.0；本仓库保留其许可证与源码。
- [tyilo/insert_dylib](https://github.com/tyilo/insert_dylib)：MIT；
  许可证原文见 `vendor/insert_dylib/LICENSE`。
- [Frida](https://frida.re)：wxWindows Library Licence；Gadget 由使用者自行下载。
- [lich0821/WeChatFerry](https://github.com/lich0821/WeChatFerry)：MIT；
  Windows 分支的注入与 RPC 层。上游已归档，仅支持微信 3.9.12.51。
- SenseVoice / sherpa-onnx：Apache-2.0；模型与运行时由使用者自行下载。

微信是腾讯的专有软件。本仓库不包含微信本体；补丁脚本只操作你本机已安装的副本。

完整声明见 [NOTICE](NOTICE)。如果你修改后分发，必须同样公开完整源码。

## 本地运行数据

运行后会生成 `bot_config.json`、`names.json`、`transcript/`、`MEMORY.md`、
`schedules.json`、`control_inbox/`、图片缓存等。它们由 `.gitignore` 统一忽略，
分享包也会排除。数据处理方式与删除步骤见 [PRIVACY.md](PRIVACY.md)，
漏洞报告方式见 [SECURITY.md](SECURITY.md)。

发布前请跑：

```bash
python3 tools/check_release.py --online
```
