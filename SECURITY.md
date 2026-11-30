# 安全策略

## 支持范围

只对当前 `main` 分支和最新 Release 提供安全修复。旧版本、自己修改过的
hook、第三方 onebot 构建不在支持范围内。

## 报告漏洞

请不要在公开 Issue 里附带真实 `bot_config.json`、API Key、控制令牌、wxid、
聊天截图或微信数据库。优先使用 GitHub 的「Security → Report a vulnerability」
私下报告；如果该入口不可用，再开一个不含敏感细节的 Issue，说明影响面并请求
私下联系渠道。

报告时请给出：

- 受影响版本/提交；
- 复现步骤与预期/实际结果；
- 是否要求本机其他进程、恶意聊天内容或恶意媒体文件参与；
- 最小化的日志（先删掉 wxid、令牌、路径和聊天正文）。

## 安全边界

- 控制接口只监听 `127.0.0.1`，要求 Bearer `control_token`；
- onebot 回调要求 `X-Signature: sha1=HMAC-SHA1(body, token)`；`event_token` 留空时继承 `token`，缺失或篡改一律拒绝；
- 媒体只能来自 `control_media_dir` 的相对路径，拒绝越界、符号链接和超限文件；
- 管理员通知固定发往 `admin_target`，模型不能改目标；
- 不提供任意 shell、任意路径读取或任意上传；
- GUI 的所有 `/api/*`（含 GET）校验 Host/Origin/Sec-Fetch-Site，不把令牌回传给页面或日志；
- 配置文件以 `0600` 原子落盘，提醒文件使用跨进程锁和随机临时文件，损坏时拒绝覆盖。

这些边界不能替代操作系统账户隔离。不要把 GUI 端口转发到公网，不要在不信任
的机器上保存长期有效的模型密钥。
