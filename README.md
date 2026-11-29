# WeChat Bot — 本地微信 AI 陪聊机器人

在 macOS 上让一个微信小号具备「像人一样聊天」的能力：图片、表情包、语音、视频、
引用、撤回、群昵称、联网查梗，以及一套本地 Web 管理界面。

它**不改原版微信**：复制一份 WeChat.app，注入 Frida Gadget，用独立 bundle id
启动。原版微信可以同时开着正常聊天。

> **免责声明**
> 本项目仅供个人学习与研究。请只在**你自己的设备、你自己的账号**上使用。
> 自动化操作微信可能违反腾讯的服务条款，风险由使用者自行承担。
> 本项目与腾讯无任何关联。

## 它长什么样

```
┌────────────┐   Frida    ┌────────────┐   HTTP    ┌──────────┐
│ 补丁版微信  │ ─────────> │   onebot   │ ────────> │  bot.py  │
│ (小号登录)  │ <───────── │  :58080    │ <──────── │  :36060  │
└────────────┘  注入/发送  └────────────┘  发消息    └────┬─────┘
       ▲                                                   │
       │ 文件桥（容器内 app_data）                          │
       └───────────────────────────────────────────────────┤
                                                           ▼
                                                    ┌────────────┐
                                                    │  GUI :36061 │
                                                    └────────────┘
```

## 前置条件

| 项 | 要求 | 说明 |
|---|---|---|
| 系统 | macOS，Apple Silicon | hook 偏移是按 arm64 逆向的 |
| 微信 | **4.1.15 / build 270135** | ⚠️ 见下方「构建号」 |
| 命令行工具 | `xcode-select --install` | `codesign`、`otool`、`swift` |
| Python | 3.9+ | 只用标准库 + frida + Pillow |
| 可选 | ffmpeg | 视频取帧；`brew install ffmpeg` |

### ⚠️ 构建号必须对

4.1.15 有两个常见构建：

| build | 来源 | 能不能用 |
|---|---|---|
| `270115` | 官网当前安装包 | ❌ 能登录、能收消息，**发送全部失败且不报错** |
| `270135` | 本仓库逆向所用的包 | ✅ |

hook 偏移（`sendFuncAddr`、`req2buf` 等）是逐构建逆向出来的，用错构建不会有任何
报错，只会表现为「发出去的对方收不到」。`gui/deploy.py` 会硬校验构建号并拒绝
不匹配的源。

## 安装

```bash
git clone <this-repo> wxbot && cd wxbot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp bot_config.example.json bot_config.json
```

然后把 `vendor/` 下的大件补齐（它们不进 git）：

```bash
# 1. Frida Gadget（约 57MB）
#    从 https://github.com/frida/frida/releases 下载对应版本的
#    frida-gadget-<version>-macos-universal.dylib，重命名为：
#    vendor/FridaGadget.dylib

# 2. 微信安装包（可选，用于打补丁；约 507MB）
#    放到 version_bin/WeChatMac_4.1.15.dmg

# 3. 语音模型（可选，约 229MB）
#    sherpa-onnx SenseVoice 权重解压到：
#    vendor/models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/
```

## 快速开始

```bash
./wxbot-gui.sh start        # 打开 http://127.0.0.1:36061/
```

在界面里按顺序：

1. **本地部署 → 检查环境**：缺什么会红字列出来。
2. **生成补丁版微信**：复制 → 注入 Gadget → 改 bundle id → 重签。
   产物在 `~/Applications/WeChat-Bot.app`。
3. 填 `bot_config.json`（或在界面里改）：模型端点、API Key、机器人 wxid。
4. **运行控制 → 整条链路重启**，用手机扫码登录补丁版小号。
5. **在微信里手动发一条消息**——发送通道需要一个真实的 `newsendmsg` 闭包当
   模板，微信每次重启都会失效。这一步不能省。

命令行等价：

```bash
./wxbot.sh start     # 微信 → onebot → bot
./wxbot.sh status
./wxbot.sh stop      # 只停补丁版，不动你的原版微信
```

## 配置说明

`bot_config.json` 由 `botlib/config.py` 加载，所有字段都有默认值。常用项：

| 字段 | 作用 |
|---|---|
| `api_base` / `api_key` / `model` | 任意 OpenAI 兼容端点 |
| `bot_wxid` | 机器人自己的 wxid，用于识别「自己发的消息」 |
| `reply_group_when_at` | 群里是否只在被 @ 时回复 |
| `image_understanding` | 图片理解总开关 |
| `sticker_understanding` | 表情包理解与学习 |
| `voice_understanding` | 语音转写（需 sherpa-onnx） |
| `web_search` | 遇到黑话/热梗时联网查一次 |
| `night_targets` | 定时晚安，`群id` 或 `wxid`，逗号分隔 |

## 项目结构

```
bot.py                主进程：事件循环、限流、发送、定时任务
botlib/
  messages.py         onebot 事件 → 内部消息结构
  media.py            图片/表情/语音/视频 → 模型输入
  vision.py           看图 + macOS Vision OCR
  speech.py           sherpa-onnx 语音转写
  names.py            wxid → 显示名（引用学习 + 通讯录）
  contacts.py         从 contact.db 导入全量群成员
  session.py          会话窗口与合并
  memory.py           长期记忆
  profile.py          对人的了解
  prompts.py          分群组提示词
  llm.py              提示词组装与调用
  transport.py        onebot HTTP 发送 + 回声确认
  recall.py           撤回拦截
  wxcdn.py            CDN 密文解密
gui/
  server.py           本地 HTTP 服务（仅 127.0.0.1）
  index.html          单页管理界面
  deploy.py           环境检查 / 打补丁 / 打包分享
  probe.py            组件健康检查
onebot_release/
  onebot/             onebot 可执行 + Frida 脚本
  wechat_version/     各版本微信的函数偏移表
wechat_chatter/       上游 weixin-macos 的逆向工程与 Go 源码（GPL-3.0）
tests/                301 个单测，不依赖微信和网络
```

## 测试

```bash
python3 -m unittest discover -s tests -v
```

测试只覆盖纯逻辑（解析、提示词、限流、会话合并等），不启动微信、不发网络请求。

## 工程笔记

[`docs/engineering-notes.md`](docs/engineering-notes.md) 记录了真实链路里踩过的坑：
为什么发送会静默失败、`wxgf` 图片怎么解、缩略图覆盖多少场景、联网搜索源怎么选、
以及哪些设计是刻意不做。示例已脱敏，可以当作排障手册读。

## 常见问题

**能收到消息，但发不出去**
发送通道缺 seed。在补丁版微信里手动发一条消息即可。界面上「发送通道」会显示
`not-ready`。

**图片显示「没加载出来」**
图片理解依赖三个目录：`img_tmp`（明文）、`cdn_dump`（密文）、`image_store`
（秒传复用）。界面「图片仓库」能看到规模。如果一直是 0，检查补丁版容器路径是否
被正确探测。

**群里 @ 显示成 wxid**
名字表还没建立。点「谁是谁 → 从通讯录同步」，或等别人引用一次消息。

**登录后窗口消失**
补丁版的 entitlements 缺 `com.apple.security.app-sandbox` 时，子进程会在
`libsystem_secinit` 崩掉。用 `./resign_bot.sh` 重新签名。

## 许可证

GPL-3.0。见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。

本项目包含来自 [yincongcyincong/weixin-macos](https://github.com/yincongcyincong/weixin-macos)
的 GPL-3.0 代码，因此整体以 GPL-3.0 分发。如果你修改后分发，必须同样公开完整源码。

## 不要提交的东西

`.gitignore` 已经屏蔽了以下内容，请不要用 `git add -f` 绕过：

- `bot_config.json`：含 API Key、wxid、本机路径
- `names.json` / `profile.json` / `events.jsonl` / `transcript/` / `MEMORY.md`：
  真实 wxid、昵称、聊天原文
- `vendor/models/`、`vendor/python/`、`vendor/FridaGadget.dylib`、
  `version_bin/`、`onebot_release/onebot/onebot`：大件，走 Release 或下载脚本
