# 开发者 API

第三方应用通过 [OAuth 2.0 授权码和 PKCE（S256）](./oauth-v3.md) 接入。个人 Import Token 仅用于上传成绩。

<a href="/player/api" target="_self">API 文档 →</a> · <a href="/player/developer" target="_self">OAuth 2.0 →</a>

| JiETNG | URL |
| --- | --- |
| OAuth | `https://jietng.org/oauth/authorize` |
| Token | `https://endpoint.jietng.org/oauth/token` |
| API | `https://endpoint.jietng.org/api/v3` |

## 网页书签图片端点

```http
POST /api/web/session-image
Content-Type: application/json
```

接收网页书签整理出的 JSON，返回 `image/jpeg`。该端点不需要开发者 Token。

请求体核心字段：

```json
{
  "version": "jp",
  "cmd_type": "best50",
  "command": "-lv 14",
  "timezone": 9,
  "profile": {
    "name": "Player",
    "rating": "15000"
  },
  "records": {
    "best": [
      {
        "name": "Song Title",
        "difficulty": "master",
        "type": "dx",
        "score": "100.5000%",
        "dx_score": "1234",
        "score_icon": "sssp",
        "combo_icon": "ap",
        "sync_icon": "fdx"
      }
    ]
  }
}
```

`version` 只支持 `jp` 与 `intl`。`cmd_type` 支持 `best50`、`best40`、`best35`、`best15`、`allb35`、`allb50`、`apb50`、`fdxb50`、`idlb50`、`sun50`；`command` 用于传入 `-lv 14` 等筛选条件。`profile` 和至少一条有效的 `records.best` 记录为必需字段。

图片文字由服务器版本固定：`jp` 使用日文，`intl` 使用英文。用户语言设置或请求中的其他语言字段不会覆盖图片语言。

该端点只生成图片，不保存成绩。保存成绩请使用 Import API。

## Import Token 与成绩导入

用户在 LINE 私聊发送 `settings` 后，可在设置页生成 Import Token。Token 明文只显示一次，服务器只保存哈希。

### 上传加工后成绩

```http
POST /api/v2/import/records
Authorization: Bearer <import_token>
Content-Type: application/json
```

请求体示例：

```json
{
  "version": "jp",
  "profile": {
    "name": "Player",
    "rating": 15392,
    "trophy": "真皆伝",
    "trophy_content": "真皆伝",
    "trophy_url": "https://...",
    "icon_url": "https://...",
    "nameplate_url": "https://...",
    "class_rank_url": "https://...",
    "course_rank_url": "https://..."
  },
  "records": {
    "best": [
      {
        "title": "Song Title",
        "type": "DX",
        "difficulty": "Master",
        "achievement": 100.5,
        "dx_score": 1234,
        "dx_score_max": 1500,
        "rank": "SSS+",
        "combo": "AP+",
        "sync": "FDX+"
      }
    ],
    "recent": []
  }
}
```

字段说明：

- `version`：`jp` 或 `intl`。
- `profile`：每次导入都会重建用户资料。缺失字段使用默认值（如 `Imported`、Rating `0`、图片 `N/A`），不会保留旧资料；请上传完整 profile。
- `records.best`：Best 记录。
- `records.recent`：Recent 记录。
- `rating_block_path` 不需要上传，服务端会根据 `rating` 计算。

替换规则：

- 请求体包含 `"records": {"best": []}` 会清空 Best。
- 请求体包含 `"records": {"recent": []}` 会清空 Recent。
- 省略某个分区则保留服务器旧数据。

成功响应：

```json
{
  "success": true,
  "user_id": "U...",
  "best_count": 1200,
  "recent_count": 50,
  "version": "jp",
  "message": "Records imported successfully."
}
```

## CORS

`/api/web/session-image` 与 `/api/v2/import/records` 的生产环境允许以下来源：

- `https://maimaidx.jp`
- `https://maimaidx-eng.com`
- `https://dxrating.net`

本地开发还允许 `http://localhost:5173` 与 `http://127.0.0.1:5173`。


## JiETNG ID

`GET /api/v3/me` 返回的 `sub` 是统一账号 UUID。使用它关联玩家，登录平台的 ID 不会提供给第三方应用。

## NotesHub 谱面元数据

使用 `catalog` 权限搜索 `GET /api/v3/songs`，然后通过 `GET /api/v3/songs/{song_id}/charts` 读取谱面与 NotesHub 匹配结果。未匹配的谱面仍可保留历史成绩。
