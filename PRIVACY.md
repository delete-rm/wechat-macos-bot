# 隐私与数据说明

这个项目的目标是让使用者在自己设备上运行一个微信 AI 助手。仓库本身不收集
遥测，也没有作者控制的远程服务；但运行过程中会产生本地数据，并把当前一轮
对话所需内容发送到你配置的模型接口。

## 本地会写什么

默认写在 `bot_config.json` 的 `state_dir`；留空时就是项目目录。

| 数据 | 位置 | 内容 |
|---|---|---|
| 会话记录 | `transcript/` | bot 自己处理过的消息、发送结果与会话索引 |
| 长期记忆 | `MEMORY.md`、`profile.json` | 摘要、用户画像与偏好 |
| 提醒 | `schedules.json` | 目标、时间、提醒文案与执行结果 |
| 图片/表情缓存 | `image_store/`、`sticker_cache/`、`cdn_dump/` | 原图、缩略图、解密结果 |
| 控制端媒体 | `control_inbox/` | 你主动放进控制目录、准备发送的图片或文件 |
| 配置 | `bot_config.json` | API Key、模型地址、bot wxid、控制令牌 |
| 日志 | `*.log`、`*.out` | 运行输出；可能含目标 wxid 和消息摘要 |

以上运行数据都已在 `.gitignore` 中忽略，分享包也会排除。不要手动
`git add -f`，不要把项目目录直接上传到网盘或公开仓库。

建议把 `state_dir` 指到仓库外的私有目录：

```json
{
  "state_dir": "/Users/你的名字/Library/Application Support/wxbot-state"
}
```

## 会把什么发到外部

- **模型接口**：当前一轮的文字、图片（按开关）、表情描述、语音转写文本、
  视频帧、文件元信息，以及必要的记忆/画像摘要。发送目标是 `api_base`
  配置的服务，不经过本项目作者。
- **联网查梗**：只有命中“这是什么梗/什么意思”一类问句时才查询，查询词是
  从消息中提取的短词，不是整段聊天；失败会静默降级。
- **微信/腾讯**：补丁版微信仍按微信自身协议连接腾讯服务器；本项目不额外
  上传聊天数据库。
- **DSH 插件**：控制请求只发往本机 `127.0.0.1`；ClawBot 通道由
  `wechat-clawbot` 与 DSH 处理，按其各自配置运行。

关掉不用的模态可以同时减少 token 和外部数据：图片、表情、语音、视频、
文件理解各有独立开关，并有每轮图片上限。

## 怎么删除

1. 停止 bot 和 GUI；
2. 删除 `state_dir` 下的 `transcript/`、`image_store/`、`sticker_cache/`、
   `MEMORY.md`、`profile.json`、`schedules.json`、`control_inbox/`；
3. 如不再使用，删除 `bot_config.json` 与补丁版微信容器；
4. 检查 `~/.dsh/profiles/*/` 中没有残留的控制令牌或任务数据。

删除后无法恢复；需要保留的记忆请先自行备份。

## 分享前检查

```bash
python3 tools/check_release.py
git status --short
```

分享包由 GUI 的「打包分享」生成，会去掉 API Key、wxid、记忆、提醒和控制
收件箱。即便如此，发出前仍应解压抽查一次。

## 联系

发现隐私问题请不要公开贴出真实聊天记录或令牌；先通过仓库 Issue 描述影响
范围，或私下联系仓库所有者。
