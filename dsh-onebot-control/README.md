# dsh-onebot-control

一个 DSH 插件，把两件事装进同一张「微信机器人」卡片：

1. **微信 ClawBot 通道**：扫码绑定官方「微信ClawBot」，在微信里直接和 DSH 对话；
2. **本机 onebot 控制**：读取运行状态和 bot 自己的 transcript，启动/停止补丁版微信与 bot，
   受控发送单行文本/多气泡/图片/文件/本地图片表情/原生收藏表情，查询只读记忆，管理持久化提醒，
   并把长任务放进共享后台队列。

装一个包、启用一个组件、看一张卡。不需要再单独安装 `wechat-clawbot`。

## 它是怎么接起来的

```text
微信「微信ClawBot」（总控指挥入口）
  → wechat-clawbot（作为本包依赖，进程内挂载 + 注入 OneBot 指挥官手册）
  → DSH Agent 会话
  → 28 个受控工具（启停 / 读聊天 / 发文本多气泡 / 语音 / 视频 / 高清卡片 / 组合消息 /
    图片文件表情 / 本人语感帮拟 / 影子副驾审批 / 人物记忆图谱 / 今日情报海报 /
    人工接管 / 跨通道记忆入脑 / 守卫远程运维 / 事件触发器 / 后台队列）
  → 本机补丁版微信 4.2.1（Route A 原生写库 + 可播 pilk SILK 语音）/ onebot

反向事件唤醒（可选）：
本机微信 VIP / 关键词 / 文件消息 → botlib/dsh_bridge.py
  → 原子写入 <state_dir>/.wechatbot-tasks/tasks.json
  → dsh-onebot-control TaskService 自动拉起独立 DSH 会话研判 + 拟本人语感草稿 + 通知管理员
```

`index.js` 在自己的 `apply` 里调用 `wechat-clawbot` 的 `apply`。这看起来有点绕，
但它是“只出现一张卡片”的关键：`wechat-clawbot` 的浏览器半侧会无条件注册一张
以包名为键的配置卡，DSH 没有提供关闭它的开关。如果把它作为独立 Loader 行插入，
插件页就会出现两张卡；而把同一个客户端包挂到两行，又会触发
`dsh-client-modules: package ... resolves from multiple active Loader sources`。

进程内挂载保留了 ClawBot 的全部能力（登录状态机、工具、提示词、记忆、审批），
同时让本包成为唯一的客户端 bundle。**不要**在 `cordis.patch.yml` 里再加回
`clawbot` 行。

## 从市场安装

这个包是 DSH bundle，`dsh.bundle.patch` 指向 `cordis.patch.yml`。市场索引在
`market/index.json`，使用 Git 来源并固定到具体 commit。

在 DSH 的「发现」页添加索引：

```text
https://raw.githubusercontent.com/delete-rm/wechat-macos-bot/refs/heads/main/dsh-onebot-control/market/index.json
```

然后点安装。市场插件默认关闭：先在「设置 → 插件」启用
`@deepseek-ai/dsh-experimental-plugin-market-bundle`，重启 DSH 后才会出现「发现」页。

> 市场索引没有签名，安装前请核对来源仓库是 `delete-rm/wechat-macos-bot`。

维护者发布顺序：

1. 提交并推送 `dsh-onebot-control` 到 GitHub。
2. 运行 `node dsh-onebot-control/market/build-index.mjs`（在仓库根目录执行），
   把索引里的 commit 换成真实提交。
3. 再提交一次索引，确保市场读到的是带真实 commit 的版本。

## 安装后

打开「插件 → 微信机器人」，卡片分两段：

**微信 ClawBot 通道**

- 未绑定时点「扫码绑定微信」，用手机微信扫码并确认；
- 如果手机显示一组数字，在卡片里填入并提交；
- 绑定后，微信里会出现「微信ClawBot」联系人，发消息即进入 DSH 的
  `wechat-main` 会话。

**本机 onebot**

- 「启动补丁版微信和 bot」调用仓库根目录的 `wxbot.sh start`；
- 「停止」只停补丁版实例，不会杀原版微信；
- 状态来自 `http://127.0.0.1:36060/health`，包括最近入站、会话窗口和 outbox。

**提醒**

- 列表来自 bot 的持久化 `schedules.json`，卡片每 10 秒刷新；
- 添加时填目标（`wxid_...` 或 `...@chatroom`）、时间（`HH:MM` 或
  `2026-12-02 20:30`）和内容；可以取消仍在待发送的提醒；
- 轮询只刷新列表，不会覆盖正在填写的表单。

**控制媒体目录**

- 读取 `http://127.0.0.1:36060/health` 返回的 `control_media`，显示 bot 实际使用的目录和大小上限；
- 卡片只展示路径，不提供任意文件上传；发送工具里的 `path` 必须是这个目录内的相对路径。

**后台任务**

- 本地 GUI 和这张卡片共用 `<state_dir>/.wechatbot-tasks/tasks.json`；
- 浏览器只能把任务写成 `queued`，执行器只有 DSH 插件；任务在独立的 DSH 会话里运行，
  默认并发 1，可调到 2；
- 卡片可查看结果、工具日志、文本产物（最大 64 KiB），或取消任务；
- DSH 重启后不会自动重跑 `starting/running` 任务，而是标成 `unknown`，避免重复副作用；
- 每次最多保留 500 条队列记录、200 个产物；产物符号链接和绝对路径不会返回。

**本机配置**（展开后）

- `projectRoot`：bot 仓库的绝对路径，不是插件包目录；
- `controlToken`：与 `bot_config.json` 的 `control_token` 完全一致；
- 微信侧还可以固定 Provider / 模型 / 思考等级、设置发送者白名单、
  切换图片直传和自动记忆。模型、白名单、图片直传等是热字段，下一条消息生效；
  会话 id、自动监听等冷字段写入后需要重启 DSH。

## 工具

| 工具 | 作用 | 需要什么 |
|---|---|---|
| `onebot_status` | 读 bot 健康状态、绑定状态、最近入站、窗口和待发队列 | 无 |
| `onebot_start` | 调 `wxbot.sh start` 启动补丁版微信和 bot | 正确的 `projectRoot` |
| `onebot_stop` | 调 `wxbot.sh stop`，只停补丁版 | 正确的 `projectRoot` |
| `wechat_read` | 列 bot 自己的会话索引，或读某会话尾部（1–200 条）；只读 transcript | `controlToken` |
| `wechat_send` | 发单行 `text` 或最多 5 个 `bubbles`；`at` 仅群聊、最多 5 人 | `controlToken` |
| `wechat_send_image` | 发 `control_media_dir` 内相对路径的图片，默认上限 10MB | `controlToken` |
| `wechat_send_file` | 发 `control_media_dir` 内相对路径的文件，默认上限 25MB，可覆盖显示名 | `controlToken` |
| `wechat_send_sticker` | 按本地表情 key/名字发送一张已学过的图片表情，不能列出表情 | `controlToken` |
| `wechat_send_native_sticker` | 按已学习的 `md5:<32位>` 键或名字发送微信原生收藏表情；首次需先手动发一条消息捕获 seed/envelope | `controlToken` |
| `wechat_memory` | 只读查询 `MEMORY.md`，可附带某个人的画像 | `controlToken` |
| `wechat_schedule` | 列出、添加或取消持久化提醒；`add` 最多 5 个目标 | `controlToken` |
| `wechat_notify_admin` | 向 `bot_config.json` 的 `admin_target` 发单行通知，不能自选目标 | `controlToken` + `admin_target` |
| `wechat_task` | 在独立 DSH 会话执行后台任务，查看结果、日志、文本产物或取消 | 无（使用当前 DSH） |
| `wechat_send_voice` | 本地 TTS + `pilk` 官方 SILK v3 合成并发送可播微信语音条 | 自动发现或 `controlToken` |
| `wechat_list_voices` | 列出本机 VoiceStudio / TTS 可用音色 | 自动发现或 `controlToken` |
| `wechat_send_video` | 发 `control_media_dir` 内相对路径的视频 | 自动发现或 `controlToken` |
| `wechat_send_card` | 将结构化要点/多节摘要渲染为高清 PNG 卡片直发微信 | 自动发现或 `controlToken` |
| `wechat_send_combo` | 原子顺序发送最多 6 段多模态气泡（文字/图/视频/文件/语音/表情） | 自动发现或 `controlToken` |
| `wechat_draft_as_me` | 结合本地个人语料蒸馏库生成 3 条真人级本人语气候选回复（只拟不发） | 自动发现或 `controlToken` |
| `wechat_copilot` | 列出、批准发送（可改词）或忽略影子副驾待审草稿 | 自动发现或 `controlToken` |
| `wechat_crm` | 私人记忆图谱：列出人物、生成人物记忆卡或 1 句聊前小纸条 | 自动发现或 `controlToken` |
| `wechat_intel` | 预览或推送今日个人情报高清海报卡片 | 自动发现或 `controlToken` |
| `wechat_takeover` | 人工接管管理：查看接管列表、暂停某会话自动回复 N 分钟、交还/全部交还 | 自动发现或 `controlToken` |
| `wechat_channel_ingest` | 跨通道记忆桥：查看通道或把 DSH 结论写入微信统一大脑与事实库 | 自动发现或 `controlToken` |
| `wechat_outbox_flush` | 立即刷新待补发队列（outbox） | 自动发现或 `controlToken` |
| `wechat_remote_ops` | 守卫式 Mac 远程运维（只读状态/日志/找文件 + `#R1` 二次确认发文件） | `remote_ops_enabled=true` |
| `wechat_triggers` | 查看微信 → DSH 事件自动唤醒规则或发起触发器自检 | 自动发现或 `controlToken` |
| `onebot_send` | 兼容旧调用的单行纯文本发送别名 | 自动发现或 `controlToken` |

`wechat_read` 只读 bot 自己写的 transcript，不打开微信数据库；返回的消息会进入
模型上下文，因此只读取当前任务需要的会话。`wechat_send` 不接受媒体参数，
图片/文件/表情各走独立工具，避免把不同消息类型混在一次请求里。
`wechat_send_sticker` 发的是本地图片文件，不需要原生表情通道；
`wechat_send_native_sticker` 才走 sendemoji，不能与 `@` 或其它消息段混用。

所有控制请求都会带 `Authorization: Bearer <control_token>`，接口错误以
`{ ok: false, error, httpStatus }` 返回；插件不会把令牌回显给模型或卡片。

## 安全边界

这个插件只做这些事：

1. 读本机 bot 的 `http://127.0.0.1:36060/health`；
2. 调项目根目录的 `wxbot.sh start|stop`；
3. 调 bot 自己的 `/control/read|memory|schedule|notify|send`，并做参数校验；
4. 在卡片里发起 ClawBot 官方 CLI 登录，并在本机回环地址上提供状态、提醒和媒体只读路由。

它**不会**注入微信、操作 Frida、读取微信数据库、杀掉原版微信，也不接受任意
shell 命令。所有面板路由只接受 loopback 请求；写操作还要求 JSON 和同源，
避免其他网页向 `127.0.0.1` 发跨站 POST。

`control_token` 和 onebot 自己的 `token` 是两把不同的钥匙。插件不会把令牌
写进日志或返回给模型。

卡片路由：

- `GET /plugins/onebot/schedules`：用插件内 `controlToken` 代理只读提醒列表；
- `POST /plugins/onebot/schedules`：添加/取消提醒，要求 JSON、同源、loopback，
  body 上限 16KB；
- `GET /plugins/onebot/media`：只返回 `control_media` 的目录和上限，不返回令牌；
- `GET /plugins/onebot/memory`：只读代理记忆查询，限制 20 条；
- `GET /plugins/onebot/tasks`：查看 GUI 与 DSH 的共享任务队列（管理员视角）；
- `POST /plugins/onebot/tasks`：派发或取消任务，要求 JSON、同源、loopback，body 上限 32KB。

后端不可用或字段缺失时返回 502/503 和中文提示，卡片不会空白。

## 限制

- **原生收藏表情依赖运行时 seed**：`wechat_send_native_sticker` 只接受已学习的
  `md5:` 键；`sha:` 键、缺原图、缺 sendemoji seed/envelope 都会明确失败。
  首次使用前，请在补丁版微信里手动发一条文字或表情；成功回执只表示任务已提交，
  原生表情没有可靠的文本回声，不能声称“客户端已确认”。
- **没有列出表情的工具**：后端没有表情列表接口；调用方需知道 `md5:` 键或名字。
- **媒体必须放在控制媒体目录**：`path` 只能是 `control_media_dir` 内的相对路径，
  绝对路径、`..` 越界和未允许扩展名都会被拒绝；默认图片 10MB、文件 25MB，
  具体上限以 `http://127.0.0.1:36060/health` 为准。
- **管理员通知目标固定**：`wechat_notify_admin` 只发给 `bot_config.json` 的
  `admin_target`，调用方不能指定聊天；未配置时后端返回 409。
- **提醒只支持一次性提醒**：`HH:MM` 表示下一个该时刻；不支持重复规则。
- **后台任务不是无限期运行**：超过 24 小时会标成 `timed_out`；DSH 重启后无法
  确认原会话的任务会标成 `unknown`，不会自动重跑。
- **`wechat_task` 只操作自己的任务**：DSH 工具按 `exec.agent.id` 隔离；本地
  管理员视图可以查看全部，但不会把别的会话的任务交给当前模型。
- **读取受 transcript 约束**：只能看到 bot 自己记录的历史，不保证覆盖微信里的
  全部消息，也不会接触 Frida 或微信数据库。

## 本地开发

```bash
# 在仓库根目录
pnpm --dir dsh-onebot-control pack
```

把生成的 tarball 装进一个隔离 profile 验证：

```bash
DSH_HOME=$(mktemp -d) dsh plugin --profile web add \
  "file:$PWD/dsh-onebot-control/dsh-onebot-control-0.7.1.tgz"
```

然后 `DSH_HOME=... dsh --profile web --no-open --port 38124`，在「插件」页打开
「微信机器人」。预期：只有一张卡，扫码能出二维码，`onebot_status`
在 bot 未启动时返回 `ok: false` 而不是报错。

如果插件被单独安装到别处，`projectRoot` 必须显式填写；只有当插件目录仍是 bot
仓库的子目录时，留空才会自动指向仓库根目录。

## License

GPL-3.0。这个插件与根项目使用同一份 [GPL-3.0](../LICENSE) 许可证；
修改后再分发时必须公开完整对应源码。
