# 微信机器人 · macOS / Windows

在自己的 Mac 上，让一个微信小号用上 AI：
能看图片和表情包、听语音、转视频帧、查黑话，带长期记忆和分群人设，
还有一套只监听本机的 Web 管理界面。

**macOS：原版微信不会被修改。** 程序复制一份微信，注入 Frida Gadget，用独立
bundle id 启动。原版微信可以照常登录、照常聊天，两个实例同时在线。

**Windows：实验性。** 通过 [wcferry](https://github.com/lich0821/WeChatFerry)
注入官方微信 3.9.12.51，再由一个本地桥转成 OneBot 11。bot.py、会话、记忆、
多模态和 GUI 完全复用，没有第二套代码。

> **这不是开箱即用的安装包。** 它需要特定版本的微信、一次本地补丁和扫码登录。
> 请先读完「前置条件」和「已知限制」，确认这台机器能满足，再开始。

**免责声明**：仅供个人学习与研究，请只在**你自己的设备、你自己的账号**上使用。
自动化操作微信可能违反腾讯的服务条款，风险由使用者自行承担。
本项目与腾讯无任何关联。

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
| 微信版本 | 4.1.15 / build 270135 | **3.9.12.51**，不支持 4.x |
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

- 只验证过 macOS arm64 与微信 4.1.15 / build 270135；换版本要重新逆向偏移。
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
