# dsh-onebot-control

让 DeepSeek Harness（DSH）会话通过微信 ClawBot 间接管理本机的 onebot 微信机器人。

## 从市场安装

这个包是一个 DSH bundle，`dsh.bundle.patch` 指向 `cordis.patch.yml`，安装后会作为
profile 的一层加载。市场索引在 `market/index.json`，使用 Git 来源并固定到具体 commit。

维护者发布顺序：

1. 提交并推送本目录到 GitHub。
2. 运行 `node market/build-index.mjs`，把索引里的占位 commit 换成真实 commit。
3. 再提交一次索引，确保市场读到的是带真实 commit 的版本。
4. 在 DSH 的「发现」页添加索引 URL：

```text
https://raw.githubusercontent.com/delete-rm/wechat-macos-bot/main/dsh-onebot-control/market/index.json
```

然后点安装即可。安装走 `pnpm add git+https://...#<commit>&path:/dsh-onebot-control`。

> 市场索引没有签名，安装前请核对来源仓库是 `delete-rm/wechat-macos-bot`。

市场插件默认关闭。先在「设置 → 插件」启用
`@deepseek-ai/dsh-experimental-plugin-market-bundle`，重启 DSH 后才会出现「发现」页。
这一层只提供市场读取与安装入口，不改变 bot 本身的权限边界。

安装完成后，在插件设置里补两样东西：

1. `projectRoot`：bot 仓库的绝对路径（不是插件包目录）
2. `controlToken`：与 `bot_config.json` 的 `control_token` 完全一致

只读的 `onebot_status` 不需要 `controlToken`；`onebot_start` / `onebot_stop` 需要
`projectRoot` 正确；`onebot_send` 两个都要。

## 边界

这个插件只做三件事：

1. 读 `http://127.0.0.1:36060/health`
2. 调项目根目录的 `wxbot.sh start|stop`
3. 对发送能力做参数校验和限长

它**不会**注入微信、操作 Frida、读取微信数据库、杀掉原版微信，也不接受任意 shell 命令。

## 本地安装

把本目录放进 DSH 的本地插件目录，或在 DSH 插件页选择本地目录加载。

如果把插件当成仓库子目录加载，`projectRoot` 留空会自动指向仓库根目录（也就是
`wxbot.sh` 所在目录）。如果插件被单独安装到别处，在 DSH 插件设置里把
`projectRoot` 填成 bot 仓库的绝对路径。

从市场安装的是包目录，不在 bot 仓库里，所以**必须显式填写** `projectRoot`。
填 bot 仓库的绝对路径，不要填 `dsh-onebot-control` 目录。

## 安装后检查

插件加载后先调用 `onebot_status`：

- `ok: true`：bot 正在监听，`health` 里能看到 `last_event_age`、窗口和 outbox 状态。
- `bot 健康接口不可用`：bot 没启动，或用 `onebot_start` 启动。
- `找不到 wxbot.sh`：`projectRoot` 指错了，填 bot 仓库根目录。
- `controlToken` 未配置：`onebot_send` 会拒绝发送；补上令牌后重启插件或重新加载配置。

## 工具

| 工具 | 作用 |
|---|---|
| `onebot_status` | 读 bot 健康状态、最近入站时间、窗口和待发队列 |
| `onebot_start` | 调 `wxbot.sh start` 启动补丁版微信和 bot |
| `onebot_stop` | 调 `wxbot.sh stop`，只停补丁版 |
| `onebot_send` | 调 bot 的 `POST /control/send`，发单条纯文本 |

## 发送令牌

`bot.py` 的 `/control/send` 只在配置了 `control_token` 时启用。`control_token` 和 onebot 的
`token` 是两把不同的钥匙。生成一次，填到：

- `bot_config.json` 的 `control_token`
- 本插件配置的 `controlToken`

插件不会把令牌写进日志或返回给模型。
