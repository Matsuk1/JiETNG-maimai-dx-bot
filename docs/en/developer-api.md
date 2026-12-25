# Developer API

Use OAuth 2.0 authorization code with PKCE (S256). Personal Import Tokens are for uploading scores only.

<a href="/player/api" target="_self">API reference →</a> · <a href="/player/developer" target="_self">OAuth 2.0 →</a> · [OAuth flow and PKCE](./oauth-v3.md)

| JiETNG | URL |
| --- | --- |
| OAuth | `https://jietng.org/oauth/authorize` |
| Token | `https://endpoint.jietng.org/oauth/token` |
| API | `https://endpoint.jietng.org/api/v3` |

## Bookmarklet Image Endpoint

```http
POST /api/web/session-image
Content-Type: application/json
```

Receives bookmarklet JSON and returns `image/jpeg`. It does not require a developer token.

Core body:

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

`version` accepts only `jp` or `intl`. `cmd_type` accepts `best50`, `best40`, `best35`, `best15`, `allb35`, `allb50`, `apb50`, `fdxb50`, `idlb50`, or `sun50`; use `command` for filters such as `-lv 14`. `profile` and at least one valid item in `records.best` are required.

Image labels are fixed by server version: `jp` renders Japanese and `intl` renders English. User language preferences and other language fields in the request do not override the image language.

This endpoint generates an image only. Use Import API to save records.

## Import Records

Users create Import Tokens from the `settings` page. Plaintext is shown only once.

```http
POST /api/v2/import/records
Authorization: Bearer <import_token>
Content-Type: application/json
```

Example:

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

`rating_block_path` does not need to be uploaded; the server derives it from `rating`.

Replacement rules:

- `"records": {"best": []}` clears Best.
- `"records": {"recent": []}` clears Recent.
- Omitting a section keeps existing server data.

Success:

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

The production API allows these origins:

- `https://maimaidx.jp`
- `https://maimaidx-eng.com`
- `https://dxrating.net`

Local development also allows `http://localhost:5173` and `http://127.0.0.1:5173`.
