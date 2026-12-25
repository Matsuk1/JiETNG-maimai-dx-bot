# JiETNG 客户端接口 v3

用于受信任的服务端网关。公网反代必须禁止访问 `/internal/`。第三方应用使用 [OAuth v3](oauth-v3.md)。不要把网关密钥写进小程序、网页或移动应用。

## 验证身份

网关先验证平台签名或登录凭据，从已验证的事件中取得发送者、会话和被提及的用户。所有请求使用 POST，携带 `Authorization: Bearer <CHANNEL_KEY>`。每个平台使用不同的随机密钥，对应内核的 `JIETNG_<PROVIDER>_KEY`。下文路径相对于 `/internal/v3/channels/{provider}`，当前可用的网关为 line、discord、qq、wechat。

`subject` 是当前平台的外部身份。内核用平台与身份的组合查找账号 UUID 和当前游戏档案。访客查询不会创建账号。已有账号通过一次性关联码绑定新平台。不要用昵称、客户端传入的 UUID 或历史存储键代替发件人。

## 发送命令

向 `/commands` 发送 JSON。私聊使用 `scope=user`。群聊和聊天室使用 `group` 或 `room`，同时传递非空 `conversation`。只有通过验证的提及才能填入可选的同平台 `target`。

```json
{"subject":"example-openid","scope":"user","operation":"command","text":"calc 100 10 20 30 5"}
```

位置查询使用 `operation=nearby`，传入数字字段 `latitude`、`longitude`。引用图片可通过网关的受信任素材接口提供 `quote`。没有素材接口的平台可用 multipart/form-data 上传，文本字段 `request` 放上述 JSON，文件字段 `image` 放 JPEG、PNG 或 WebP，最大 8 MiB、4000 万像素。支持 ocr、ocr -details、ai-rec、ai-rec -details、crop 和 info。上传与引用互斥。不要把任意图片 URL 交给内核抓取。

按钮使用结构化操作。平台回传值只在网关内解析。以下示例打开本人单曲成绩。

```json
{"subject":"example-openid","scope":"user","operation":"action","action":{"name":"record","song_id":"abc123"}}
```

| action.name | 其他字段 | 行为 |
| --- | --- | --- |
| help | topic | 打开帮助主题 |
| song、calculate | song_id | 查看曲目或计算谱面 |
| record | song_id，可选 target_profile | 他人档案使用搜索结果里的档案 UUID，执行时重查隐私设置 |
| vote | notice_id、vote | 投票值为 support 或 oppose |

## 领取结果

HTTP 200 返回语言和按顺序排列的结果。空列表表示无需回复。

```json
{"language":"zh","messages":[{"type":"help","topic":"help_index"}]}
```

- text、status、help、service 分别表示文字、状态、帮助和运行统计。
- account、profile、sync、export、notice 表示账号操作、档案、同步、导出及公告。私聊中的临时链接不得转发到群聊或写入日志。
- songs、search、rating、calculation、recognition、ranking、friends、nearby、image 分别承载歌曲分页、匹配结果、Rating、判定计算、识别结果、排名、好友、机厅及图片。歌曲按每页 15 条返回。按 command、query 和下一页页码继续查询。图片提供 url、preview，可选 action 可直接提交给操作接口。
- 语言代码为 zh、zh-tw、ja、ko、en。客户端按类型渲染，具体字段见 `modules/messages/results.py`，纯文本示例见 `gateways/plain.py`。

HTTP 202 返回 `{"job":"..."}`。使用原平台密钥向 `/result` 发送 `{"subject":"example-openid","job":"..."}`。每次最多等待一秒，仍为 202 时继续查询，不要重新发送原命令。首次成功领取后凭据作废。过期、重放、身份不符均返回 410。网关等待上限 150 秒，内核结果有效期 160 秒，最多保留 256 个待领任务。进程重启会清空任务和结果，当前部署保持单个内核 worker，升级前先排空队列。

非法参数、身份验证失败、禁止的操作、附件超限、图片格式无效、结果队列满分别返回 400、401、403、413、415、503。

## 账号和生命周期

- 向基础路径发送 `subject`、`text` 和布尔值 `private`，用于 bind、settings、lang、scores、recent、song 等操作。Discord 频道内使用仅本人可见的交互回复。QQ 群聊的绑定按钮限定发起人操作，网站验证后需回原群确认。个人凭证不得回退到群聊文本。
- `/access` 只接收已经完成身份验证的私聊用户，传入 subject 和 action。bind、rebind、settings、unbind 返回带临时凭据的 redirect。网关应禁止缓存。
- `/disconnect` 接收 subject，取消关注时通知对应客户端，保留账号和成绩。

### 独立网页

用浏览器打开站点根路径即可注册、登录，或添加到手机主屏幕。已有 LINE 用户可从菜单打开网站，在「账号设置」里绑定邮箱，然后按需设置密码，无需再次注册。登录后会返回之前打开的成绩或曲库页面。

仅当同一域名已反向代理 LINE 网关的 `/linebot/liff` 且 LIFF 已配置时，在核心服务设置 `JIETNG_WEB_LINE_LOGIN=1`，登录页会增加「用 LINE 登录」。LINE 密钥只配置在网关。未关联的 LINE 身份仍需确认首次创建账号。

网页通过 `X-JiETNG-Fragment: page` 请求内容片段，使用同一会话和 CSRF 保护。同步成绩、好友请求和应用授权变更在当前页面更新。普通 GET 和未启用脚本的表单仍使用完整页面。
