# QQ 官方机器人

网关只处理 QQ 的私聊和群内 @ 消息，通过本机的渠道接口调用 JiETNG。它没有数据库凭据。群成员和好友的身份从 QQ 已验签事件中的 OpenID 获取，禁止用昵称、QQ 号或消息正文推断账号归属。

## 配置

1. 在 [QQ 开放平台](https://q.qq.com/qqbot/dashboard/) 选中正确的机器人，核对 AppID 和服务范围。联调时关闭公开服务。使用创建时保存的 AppSecret，重置会使旧密钥失效。
2. 首次安装按 [平台部署](PLATFORM.md) 运行配置工具，在安全环境中提供 QQ_APP_ID、QQ_SECRET，把 qq 加入 --enable 列表。保留原先需要的其他平台。已有部署不要重新初始化 private 目录。
3. 已有部署为 QQ 单独生成一个 48 字节随机值，用 URL 安全的 Base64 编码，分别写入 private/core.env 的 JIETNG_QQ_KEY 和 private/qq.env 的 CHANNEL_KEY。仅在 private/qq.env 中设置 PROVIDER=qq、QQ_APP_ID、QQ_SECRET 和 CORE_URL（本机内核地址，默认 http://127.0.0.1:5000）。文件权限设为 600。不要复制 LINE 的渠道密钥，不要把 AppSecret 写入内核或版本库。
4. 使用包含新配置的内核和网关镜像，启用 Compose 的 qq profile，保留已有 profile。QQ 使用单个 Gunicorn worker，本机默认端口 5011。用 [双域配置](nginx.endpoint.conf) 仅转发 POST /qq/webhook。检查 Nginx 配置后重载。未签名的普通事件应返回 401。
5. 在开发设置的「事件订阅与回调」选择 Webhook，填写 https://endpoint.jietng.org/qq/webhook 。选择部分接收，勾选 C2C_MESSAGE_CREATE、GROUP_AT_MESSAGE_CREATE 和 GROUP_MESSAGE_CREATE，保存并刷新页面，确认平台验证通过、机器人在线，复核实际订阅项。群主开启上下文权限后，全量事件也可触发命令。按 mentions.is_you 判断是否 @ 本机器人，保留控制台的提及要求。两种群事件按群和消息 ID 去重，普通对话只做七天脱敏记录，不回复。未点名的普通图片仅暂存引用供 OCR 配对。

## 关联 JiETNG 账号

- 私聊发送 `bind`，点击「绑定账号」。机器人只使用已验签私聊事件中的 `author.user_openid`。专属链接可重复打开，直到绑定成功。绑定会同时作废该身份的所有旧链接，解绑后也不能复用。请勿转发。网站不接受手填的 QQ 号或 OpenID。
- 已登录时直接确认当前账号。未登录时先用邮箱、LINE 或 Discord 登录，也可以注册 JiETNG 账号，再确认关联。确认后 QQ 机器人使用该账号的 UUID，已有绑定不会被覆盖。可在「账号设置 → 客户端」管理关联。
- QQ 群内 @机器人发送 `bind`。群消息可见，按钮权限限定为原始 `member_openid`。绑定前可重复打开原按钮。网页授权后，5 分钟内回原群 @机器人并发送官网生成的确认命令。只有通过验签的同群同用户事件可以完成关联。不要发送他人提供的命令。QQ 身份不能用于网页登录。
- [自定义消息按钮](https://github.com/tencent-connect/bot-docs/blob/main/docs/develop/api-v2/server-inter/message/trans/msg-btn.md) 需要腾讯开通权限。权限被明确拒绝时，私聊可回退为普通链接，群聊只提示改用私聊。请在开放平台检查域名白名单与链接跳转权限。请求超时不会重复发消息。

## 验收与限制

- 私聊发送 `help`，检查关联按钮。发送 `bind` 后分别验证已有会话和未登录浏览器，确认取消操作不会绑定，链接不能重复使用。在私聊中使用 bind、settings、update。
- 绑定后可试 b50 图片、recent、song 曲名，在已获准的群内 @ 机器人测试查询。图片经 QQ 媒体接口上传后被动回复。上传失败时保留文字链接，链接是否可用取决于 QQ 的域名策略。可直接上传成绩截图，或在 ocr 前后 30 秒内在同一会话发图（群聊发图请 @机器人）。也可在同一会话 3 分钟内引用本人刚发给机器人的截图并发送 ocr 或 info。网关只在验签后从指定 HTTPS 域名读取不超过 8 MiB 的图片。
- 多语言 help 列出可用命令。查分、查询曲目及谱师、好友成绩、排名、判定计算、进度、截图识别、公告投票走内核接口。私聊可发送 update 或 export json。QQ 官方机器人不接收原生位置消息。控制台的命令规则和七天会话记录由内核管理。QQ 未提供头像和昵称时使用匿名占位。核对私人关联链接不会显示在记录中。
- 接收端按会话排队，十分钟内重复的同一条消息只处理一次。队列满时返回 503。队列和去重状态在进程内，重启前等待任务排空。切换回原有接入方式、停用 qq 网关并移除内核的 JIETNG_QQ_KEY 可撤回接入，保留账号关联。
- 自动测试用模拟事件，执行 python -m pytest tests/test_gateways.py tests/test_qq_gateway.py 。完整账号测试使用项目专用的隔离 MySQL。

## 本地验证

在项目根目录运行以下测试。完整的账号与授权用例需要隔离的 MySQL 实例和 `JIETNG_TEST_MYSQL_SOCKET`。未提供时，pytest 会跳过数据库用例。

```sh
python -m pytest tests/test_qq_gateway.py tests/test_gateways.py tests/test_platform.py tests/test_channel_results.py tests/test_deploy_config.py -k 'qq or channel_command_contract' -q -rs
```

| 功能 | 验证范围 |
| --- | --- |
| Webhook | 验签、回调确认、过期事件、去重、队列容量、群聊提及与私聊身份 |
| 命令 | 逐个核对内核注册表的私聊和群聊路由、开关与成绩别名。群聊可同步本人账号，禁止更换绑定、解绑与导出 |
| 消息 | 五种语言的结构化结果、歌曲与好友查询、投票、分页、截图引用、定位与图片上传。明确拒绝才降级，发送结果不确定时不重发 |
| 账号关联 | 私聊专属链接、网站登录后确认、取消与冲突保护、群聊专属按钮与同群确认 |

测试以模拟事件和本地传输检查协议，不会向 QQ 用户发消息。还需要在实际授权的测试范围内确认腾讯侧的按钮权限、链接白名单、媒体投递与同群确认。
