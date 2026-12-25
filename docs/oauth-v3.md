# JiETNG Player API v3

授权页位于 `https://jietng.org/oauth/authorize`。服务发现、令牌交换和资源请求使用 `https://endpoint.jietng.org`。

在<a href="/player/developer" target="_self">申请成为开发者</a>页面填写开发目的，管理员审核通过后进入开发者中心创建应用，填写应用名和 HTTPS 回调地址。开发环境可使用本机 HTTP 回调。回调地址必须完全匹配，不允许查询参数、片段和通配符。客户端类型为公开客户端，使用授权码、PKCE S256 和随机 state。此版本不签发 ID Token。

只读应用无需人工审核。使用 `sync`、`notices.vote` 或 `records.write` 前，请<a href="/player/developer" target="_self">申请写入权限</a>并填写用途。每个应用的写入权限分别审核，通过后仍需玩家授权。

## 授权

1. 读取服务发现地址 `/.well-known/oauth-authorization-server`。在浏览器打开 `GET /oauth/authorize`，传入 `response_type=code`、`client_id`、`redirect_uri`、空格分隔的 `scope`、随机 `state`、`code_challenge` 和 `code_challenge_method=S256`。仅在本人会话中保留 state 和 verifier。
2. 核对回调 state。拒绝时收到 `error=access_denied`。同意时用 `POST /oauth/token` 发送表单字段 `grant_type=authorization_code`、`client_id`、`redirect_uri`、`code` 和 `code_verifier`。授权码有效期 90 秒，只能兑换一次。
3. 调用资源时发送 `Authorization: Bearer <access_token>`。每个 JiETNG 账号仅对应一个游戏账号，保留原有的 profile ID 和授权范围。不要向第三方提供 LINE ID、SEGA 密码或原有开发者令牌。
4. 访问令牌最长一小时。刷新时向令牌端点提交表单 `grant_type=refresh_token`、`client_id`、`refresh_token`。新令牌对整体替换旧令牌对。并发时只允许一次刷新，重放旧刷新令牌会撤销该次授权。授权最长 30 天。
5. 使用 `POST /oauth/revoke` 表单提交 `client_id` 和 `token`，支持当前访问令牌或刷新令牌。玩家也可在应用授权页面撤销。删除开发者应用会撤销该应用的全部授权。

## 资源与权限

接口定义可从 `/static/openapi.json` 下载。授权与撤销使用表单，成绩导入使用 JSON。401 表示令牌无效，403 表示权限不足，429 表示暂时限流。每个应用每档案每分钟可请求 120 次，生成图片、同步和导入另有限流。

| 方法 | 路径 | 权限 | 内容 |
|---|---|---|---|
| GET | /api/v3/me | profile | 统一账号 UUID 和已授权档案 |
| GET | /api/v3/me/history | profile | 最近 365 个有记录的 UTC 日期及 Rating |
| GET | /api/v3/me/records | records | kind 支持 best、recent、b50、b35、ap50 等，可用 song_id 选择单曲 |
| GET | /api/v3/me/progress | records | 等级或姓名框进度，图片另需 profile |
| GET | /api/v3/me/friends | friends | 游戏好友列表和单人详情，使用列表返回的 key |
| GET | /api/v3/me/image | profile records | 成绩图或单曲图，PNG 或 Base64 |
| GET | /api/v3/me/export | profile records | JSON 或 XML，包含玩家摘要、最佳及最近成绩 |
| POST | /api/v3/me/sync | sync | 同步成绩，传入 song_id 时更新单曲 |
| POST | /api/v3/me/import | records.write | 替换导入模式档案的成绩集与玩家资料 |
| GET | /api/v3/songs | catalog | 按档案区服搜索，q 可选 |
| GET | /api/v3/songs/{song_id}/charts | catalog | 区服谱面与 NotesHub 元数据 |
| GET | /api/v3/calculate | catalog | 判定和 Rating 计算 |
| GET | /api/v3/ranking | profile | 玩家排名 |
| POST | /api/v3/recognition | recognition | 上传 image 识别或裁剪，AI 模式另需 recognition.ai |
| GET | /api/v3/notices | catalog | 查看已发布的公告 |
| POST | /api/v3/notices/vote | notices.vote | 提交投票 |

聊天命令和会话管理仅供平台网关使用。完整参数见<a href="/player/api" target="_self">API 文档</a>。查询 B50 使用 `GET /api/v3/me/records?kind=b50`。

成绩列表和曲目列表支持 offset 和 limit，默认 0 和 100，单页最多 500 项。曲目详情中的 noteshub 为 null 时数据源不可用，空数组表示没有唯一匹配。配对宴谱的左右谱面分开返回。

## 成绩组和筛选项

查询自己的成绩、生成成绩图片或查看指定好友的成绩时，用 `kind` 选成绩组，例如 `b50`。`options` 是一个最长 256 字符的字符串。选项和值用空格分隔，多个条件同时生效。`best` 和 `recent` 不接受 `options`。好友查询还需要传入好友列表返回的 `key`。

例如 `-diff master -lv 13+ -page 2` 表示筛选 MASTER 13+ 并取第 2 页。构造 URL 时把空格编码为 `%20`，把 `+` 编码为 `%2B`。完整语法和别名见 OpenAPI 的 `x-score-options` 和 `x-score-kinds`。

```http
GET /api/v3/me/records?kind=b50&options=-diff%20master%20-lv%2013%2B%20-page%202
```

## Python 示例

仓库中的 `client/src/jietng/oauth.py` 可直接用于集成测试。没有发布到 PyPI。示例中的 session 应为应用自己的私有服务端会话。

```python
from jietng.oauth import OAuthClient

client = OAuthClient(issuer, client_id, redirect_uri)
url, session["state"], session["verifier"] = client.authorize("profile records catalog")
# 在浏览器打开 url，回调处理器先检查 error，再执行下面的代码
tokens = client.exchange(query["code"], query["state"], session.pop("state"), session.pop("verifier"))
scores = client.request(tokens["access_token"], "me/records", params={"kind":"b50"})
tokens = client.refresh(tokens["refresh_token"])
client.revoke(tokens["access_token"])
```

导入示例仅适用于主动启用导入模式的档案。下列请求会整体替换最佳成绩并更新玩家名与 Rating。省略 recent 可保留最近成绩。每组必须包含 1 到 20000 条记录，区服必须与当前授权档案一致。

```json
{"version":"jp","profile":{"name":"SORA","rating":14500},"records":{"best":[{"title":"Example","difficulty":"master","type":"dx","achievement":100.5000,"rank":"SSS+","dx_score":"2100 / 2180","combo":"FC"}]}}
```

## 兼容范围

第三方应用只使用 OAuth。开发者令牌、旧版授权申请和代建账号接口已下线。旧授权不会自动转为 OAuth 授权，应用需注册并取得玩家同意。旧客户端（包括使用开发者令牌的 Discord 客户端）需要修改接入方式。

个人 Import Token 继续用于 `POST /api/v2/import/records`。这是 v1 和 v2 唯一保留的接口，令牌仅可上传签发账号的成绩，不能读取玩家资料或调用 v3。第三方应用应申请 `records.write` 权限并使用 `POST /api/v3/me/import`。内网客户端接口使用独立平台密钥，不能用玩家令牌调用。
