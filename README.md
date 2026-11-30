# 微信机器人 · macOS

在自己的 Mac 上，让一个微信小号用上 AI：
能看图片和表情包、听语音、转视频帧、查黑话，带长期记忆和分群人设，
还有一套只监听本机的 Web 管理界面。

**原版微信不会被修改。** 程序复制一份微信，注入 Frida Gadget，用独立
bundle id 启动。原版微信可以照常登录、照常聊天，两个实例同时在线。

> **这不是开箱即用的安装包。** 它需要特定版本的微信、一次本地补丁和扫码登录。
> 请先读完「前置条件」和「已知限制」，确认这台机器能满足，再开始。

**免责声明**：仅供个人学习与研究，请只在**你自己的设备、你自己的账号**上使用。
自动化操作微信可能违反腾讯的服务条款，风险由使用者自行承担。
本项目与腾讯无任何关联。

## 目录

- [能力](#能力)
- [它是怎么工作的](#它是怎么工作的)
- [前置条件](#前置条件)
- [安装](#安装)
- [快速开始](#快速开始)
- [配置](#配置)
- [管理界面](#管理界面)
- [常见问题](#常见问题)
- [项目结构](#项目结构)
- [开发与测试](#开发与测试)
- [已知限制](#已知限制)
- [许可证与上游](#许可证与上游)

## 能力

| 能力 | 说明 |
|---|---|
| 私聊 / 群聊 | 私聊逐条回复；群聊可只在被 @ 或被叫名字时接话 |
| 图片理解 | 原图、缩略图、CDN 密文都能还原；macOS Vision OCR 提取文字 |
| 表情包理解 | 首次出现时让模型描述并存入词典；之后同一张只发文字，省 token |
| 语音 | sherpa-onnx 本地离线转写，音频不出本机 |
| 视频 / 文件 | 视频抽一帧给模型；文件与链接只读元信息，不读正文 |
| 引用与撤回 | 还原引用对象；撤回前保存原图，客户端仍能看到 |
| 名字与 @ | 从引用和本地通讯录恢复真实昵称，避免把 wxid 当成名字 |
| 记忆与画像 | 会话记忆、长期摘要、按人聚合的画像、分群组提示词 |
| 联网查梗 | 只在「这是什么梗 / 什么意思」这类问句触发，失败静默降级 |
| 定时晚安 | 按目标与时间发送，过点不补发 |
| 本地 GUI | 配置、会话、撤回、图片仓库、部署、运行控制、日志 |

> 多模态不是「一次塞进所有东西」：图片、表情、语音、视频、文件各有开关，
> 每轮还有图片数量上限。关掉不用的模态，token 会明显下降。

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

## 前置条件

| 项 | 要求 | 说明 |
|---|---|---|
| 系统 | macOS，Apple Silicon | hook 偏移按 arm64 逆向，Intel 未验证 |
| 微信 | **4.1.15 / build 270135** | 不是这个构建就发不出去，见下 |
| 命令行工具 | `xcode-select --install` | `codesign`、`otool`、`swift` |
| Python | 3.9+ | 只用标准库 + `frida` + `Pillow` |
| Node（仅 DSH 插件） | 22.12+ | 只有安装 `dsh-onebot-control` 时需要 |
| DSH（仅插件） | `>=0.1.7-alpha.1 <0.4.0-0` | 当前验证版本 `0.2.2-rc.5` |
| 磁盘 | 至少 3GB 空闲 | 微信副本约 1.4GB，另需安装包与缓存 |
| 可选 | `ffmpeg` | 视频抽帧；`brew install ffmpeg` |

### 构建号必须逐位匹配

同为 4.1.15，至少有两个构建：

| build | 来源 | 结果 |
|---|---|---|
| `270115` | 官网当前安装包 | 能登录、能收消息，**发送全部失败且不报错** |
| `270135` | 本项目逆向所用构建 | ✅ 可用 |

hook 偏移是逐构建逆向的。用错构建不会有报错，只会表现为「发出去的对方收不到」。
`gui/deploy.py` 会硬校验构建号并拒绝不匹配的源。

## 安装

```bash
git clone https://github.com/delete-rm/wechat-macos-bot.git wxbot
cd wxbot

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp bot_config.example.json bot_config.json
```

### 补齐仓库里没有的大件

仓库只放源码和脚本。以下文件需要自己下载，放到指定位置：

| 文件 | 体积 | 获取方式 |
|---|---|---|
| `vendor/FridaGadget.dylib` | 约 57MB | 下载 [Frida Gadget 17.5.2](https://github.com/frida/frida/releases/download/17.5.2/frida-gadget-17.5.2-macos-universal.dylib.xz)，`xz -d` 后改名 |
| `onebot_release/onebot/onebot` | 约 64MB 压缩 | 从 [上游 Release](https://github.com/yincongcyincong/wechat_chatter/releases/latest) 下载 `onebot_mac_arm64.tar.gz`，解压后放到该路径；或按上游源码自行构建 |
| 微信 4.1.15 / build 270135 | 约 507MB | 官方历史安装包或你的备份，放到 `version_bin/WeChatMac_4.1.15.dmg` |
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

> 如果仓库里还没有 `version_bin/`，先建目录再放安装包：
> `mkdir -p version_bin`。

### 方式二：命令行

```bash
./wxbot.sh start     # 微信 → onebot → bot
./wxbot.sh status
./wxbot.sh stop      # 只停补丁版，不动原版微信
```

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
| `video_understanding` / `file_understanding` | 视频抽帧、文件元信息 |
| `web_search` / `web_search_honest` | 查黑话/热梗，查不到就承认 |
| `max_images_per_turn` | 每轮最多几张图，直接控制 token |
| `night_targets` / `night_time` | 定时晚安的目标与时间 |
| `control_token` | 可选。启用本机 `/control/*`；至少 24 字符，留空即关闭 |
| `control_media_dir` | 控制端可发送的图片/文件目录；留空用 `<state_dir>/control_inbox` |
| `control_max_image_mb` / `control_max_file_mb` | 控制端图片/文件大小上限，默认 10 / 25 MiB |
| `control_max_bubbles` | 一次控制发送最多几个气泡，默认 5 |
| `admin_target` | `wechat_notify_admin` 的唯一目标；留空则禁用管理员通知 |
| `schedule_poll_seconds` | 一次性提醒的巡检间隔，默认 15 秒 |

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

GUI 只绑定 `127.0.0.1:36061`，并校验请求来源。可以：

- 编辑并热加载配置；
- 查看会话、撤回记录、图片仓库、待补发队列、记忆、画像、名字、表情词典；
- 管理一次性提醒、查看控制媒体目录，并测试管理员通知；
- 检查环境、生成补丁版、打包分享；
- 启动 / 重启 / 停止整条链路，测试模型与发送通道；
- 查看日志；
- 在「后台任务」里派发、查看、取消与 DSH 共享的后台任务。

## 常见问题

**能收到消息，但发不出去**
发送通道缺 seed。在补丁版微信里手动发一条消息即可。界面「发送通道」会显示
`not-ready`，此时回复会进入补发队列，不会丢。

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
onebot_release/       onebot 脚本与各版本微信偏移表（二进制不进仓库）
wechat_chatter/       上游 wechat_chatter 的逆向工程与 Go 源码（GPL-3.0）
dsh-onebot-control/   可选 DSH 插件：一张卡片管理 ClawBot 通道与本机 onebot
tools/check_release.py 发布前检查：链接、大件、隐私、许可证
tests/                单测，不依赖微信和网络
patch_wechat.sh       打补丁 / 注入 / 重签 / 安装
sign_bot.sh           校验或修复签名与 entitlements
wxbot.sh              命令行启停整条链路
wxbot-gui.sh          启动本地 GUI
```

## 开发与测试

```bash
python3 -m unittest discover -s tests -v
python3 tools/check_release.py
```

单测只覆盖纯逻辑（解析、提示词、限流、会话合并、发送状态机等），
不启动微信、不发网络请求。CI 在 macOS 上跑同一套测试与 shell 语法检查。

工程细节见 [`docs/engineering-notes.md`](docs/engineering-notes.md)：
为什么发送会静默失败、`wxgf` 图片怎么解、缩略图覆盖多少场景、
哪些设计是刻意不做。文中示例已脱敏。

## 已知限制

- 只验证过 macOS arm64 与微信 4.1.15 / build 270135；换版本要重新逆向偏移。
- seed 只能在补丁版里手动发一条消息捕获；重启后第一条回复会先失败，但会补发。
- R3 直发不写微信本地库，bot 自己的发言在本机客户端不可见。
- 图片仓库只覆盖曾经成功拿到过的图；全新秒传图依赖缩略图。
- 缩略图匹配按「会话 + 时间窗」，同会话连续多图仍有小概率认错。
- 联网搜索只查词义，不查完整新闻；上游搜索源改版会静默降级。
- 补丁版登录的是独立容器，看不到原版微信的历史聊天记录。

## 许可证与上游

本项目以 **GPL-3.0** 分发，见 [LICENSE](LICENSE)。

包含或依赖的第三方项目：

- [yincongcyincong/wechat_chatter](https://github.com/yincongcyincong/wechat_chatter)：
  onebot / Frida hook 层，GPL-3.0；本仓库保留其许可证与源码。
- [tyilo/insert_dylib](https://github.com/tyilo/insert_dylib)：MIT；
  许可证原文见 `vendor/insert_dylib/LICENSE`。
- [Frida](https://frida.re)：wxWindows Library Licence；Gadget 由使用者自行下载。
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
