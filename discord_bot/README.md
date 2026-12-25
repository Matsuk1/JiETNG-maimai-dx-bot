# JiETNG Discord 网关

生产环境使用 [统一镜像](../deploy/PLATFORM.md) 的 discord 服务，与内核、LINE 和 QQ 分容器运行。请勿同时启动同一机器人的宿主机进程。

本地开发时在仓库根目录安装 `pip install -r discord_bot/requirements.txt`，用 `python -m gateways.discord_client` 启动。进程需要环境变量 `DISCORD_BOT_TOKEN`、`CORE_URL=http://127.0.0.1:5000`、`CHANNEL_KEY`。仅让本机 Discord 网关持有与内核 `JIETNG_DISCORD_KEY` 对应的独立密钥。内核设置 `JIETNG_DASHBOARD=1`。可用 `JIETNG_DISCORD_GUILD_ID` 限定同步范围。

- 在内核配置 JIETNG_DISCORD_CLIENT_ID，在 Discord 开发者后台登记 https://jietng.org/account/discord/callback 。只请求 identify。网页与 /bind 均从官网授权。第一次使用须登录原账号或验证邮箱注册，再确认关联。已绑定的身份继续使用原 UUID。
- 频道内使用 `/bind`，授权入口仅发起人可见。普通消息 `@机器人 bind` 只显示按钮，发起人可在 5 分钟内点击获取私密回复。后台关闭群聊绑定后，以上入口均不再响应新的绑定请求。
- 私聊支持文字和斜杠命令。服务器频道支持斜杠命令和明确 @ 机器人的文字，未启用 Message Content 特权。斜杠回复仅请求者可见。
- `/b50`、`/ab50`、`/ap50`、`/song`、`/record`、`/ocr`、`/friends` 等使用内核的统一处理。`/jietng` 可输入完整命令或自定义触发词。
- 仅记录实际收到的会话内容及生成的回复，保留 7 天。附件仅用于当前命令处理。
- 旧版 API 授权不代表统一账号身份。旧版专属账号只能在服务器内核验直接绑定记录后迁移。
