# dsh-onebot-control

一个 DSH 插件，把两件事装进同一张「微信机器人」卡片：

1. **微信 ClawBot 通道**：扫码绑定官方「微信ClawBot」，在微信里直接和 DSH 对话；
2. **本机 onebot 控制**：读取运行状态，启动/停止补丁版微信与 bot，并通过受控接口发一条纯文本。

装一个包、启用一个组件、看一张卡。不需要再单独安装 `wechat-clawbot`。

## 它是怎么接起来的

```text
微信「微信ClawBot」
  → wechat-clawbot（作为本包依赖，进程内挂载）
  → DSH Agent 会话
  → onebot_status / onebot_start / onebot_stop / onebot_send
  → 本机补丁版微信 / onebot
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
https://raw.githubusercontent.com/delete-rm/wechat-macos-bot/main/dsh-onebot-control/market/index.json
```

然后点安装。市场插件默认关闭：先在「设置 → 插件」启用
`@deepseek-ai/dsh-experimental-plugin-market-bundle`，重启 DSH 后才会出现「发现」页。

> 市场索引没有签名，安装前请核对来源仓库是 `delete-rm/wechat-macos-bot`。

维护者发布顺序：

1. 提交并推送 `dsh-onebot-control` 到 GitHub。
2. 运行 `node market/build-index.mjs`，把索引里的 commit 换成真实提交。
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
| `onebot_send` | 调 bot 的 `POST /control/send`，发单条纯文本 | `projectRoot` + `controlToken` |

`onebot_send` 要求显式目标（`wxid` 或 `group@chatroom`），拒绝换行和超长文本，
不接受媒体或 @ 提及。

## 安全边界

这个插件只做四件事：

1. 读本机 bot 的 `/health`；
2. 调项目根目录的 `wxbot.sh start|stop`；
3. 调 bot 自己的 `/control/send`，并做参数校验和限长；
4. 在卡片里发起 ClawBot 官方 CLI 登录，并在本机回环地址上提供状态路由。

它**不会**注入微信、操作 Frida、读取微信数据库、杀掉原版微信，也不接受任意
shell 命令。所有面板路由只接受 loopback 请求；写操作还要求 JSON 和同源，
避免其他网页向 `127.0.0.1` 发跨站 POST。

`control_token` 和 onebot 自己的 `token` 是两把不同的钥匙。插件不会把令牌
写进日志或返回给模型。

## 本地开发

```bash
# 在仓库根目录
pnpm --dir dsh-onebot-control pack
```

把生成的 tarball 装进一个隔离 profile 验证：

```bash
DSH_HOME=$(mktemp -d) dsh plugin --profile web add "file:$PWD/dsh-onebot-control-0.2.0.tgz"
```

然后 `DSH_HOME=... dsh --profile web --no-open --port 38124`，在「插件」页打开
「微信机器人」。预期：只有一张卡，扫码能出二维码，`onebot_status`
在 bot 未启动时返回 `ok: false` 而不是报错。

如果插件被单独安装到别处，`projectRoot` 必须显式填写；只有当插件目录仍是 bot
仓库的子目录时，留空才会自动指向仓库根目录。

## License

MIT
