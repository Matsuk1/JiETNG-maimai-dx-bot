# JiETNG API v3 快速参考

在「开发者中心」注册应用。配置回调地址后，使用授权码流程和 PKCE S256。用户可以在「应用授权」查看授权范围并撤销授权。

| 用途 | 接口 | 所需权限 |
| --- | --- | --- |
| 服务发现 | GET `/.well-known/oauth-authorization-server` | 公开 |
| 玩家同意 | GET `/oauth/authorize` | 浏览器登录 |
| 换取或刷新令牌 | POST `/oauth/token` | 授权码与 verifier，或刷新令牌 |
| 撤销令牌 | POST `/oauth/revoke` | 当前令牌 |
| 账号摘要 | GET `/api/v3/me` | profile |
| 成绩查询 | GET `/api/v3/me/records` | records |
| 成绩同步 | POST `/api/v3/me/sync` | sync |
| 曲库搜索 | GET `/api/v3/songs` | catalog |
| 向导入模式账号上传成绩 | POST `/api/v3/me/import` | records.write |

第三方应用请求资源时使用 `Authorization: Bearer <access_token>`。开发者 Token、旧版授权申请、旧版代建账号和查询接口已停用，历史授权不会自动迁移。

个人导入工具继续使用 Import Token 调用 `POST /api/v2/import/records`。该令牌仅允许向签发账号上传成绩。

### 成绩组筛选

`kind` 选择成绩组，例如 `b50`。`options` 是一个最长 256 字符的查询字符串参数。多个选项用空格分隔，每个选项后面跟相应的值。全曲最佳 `best` 和最近游玩 `recent` 不接受这个参数。

例如，要查 B50 里 MASTER 难度、等级 13+ 的第 2 页，传入 `-diff master -lv 13+ -page 2`。URL 中的加号需要编码为 `%2B`。

```http
GET /api/v3/me/records?kind=b50&options=-diff%20master%20-lv%2013%2B%20-page%202
```

[API 文档](https://jietng.org/player/api) 列出了成绩组别名、全部筛选项、参数类型和示例。OpenAPI 根节点中的 `x-score-kinds` 和 `x-score-options` 提供相应的结构化说明。

完整参数、权限与令牌生命周期见 [OAuth 接入文档](docs/oauth-v3.md) 和 [OpenAPI 定义](assets/openapi.json)。
