# 開発者 API

外部アプリには OAuth 2.0 の認可コードと PKCE（S256）を使います。個人用の Import Token はスコアの送信専用です。

<a href="/player/api" target="_self">API ドキュメント →</a> · <a href="/player/developer" target="_self">OAuth 2.0 →</a> · [認可コードと PKCE の手順](./oauth-v3.md)

| JiETNG | URL |
| --- | --- |
| OAuth | `https://jietng.org/oauth/authorize` |
| Token | `https://endpoint.jietng.org/oauth/token` |
| API | `https://endpoint.jietng.org/api/v3` |

## ブックマークレット画像

```http
POST /api/web/session-image
Content-Type: application/json
```

ブックマークレットの JSON を受け取り、`image/jpeg` を返します。開発者 Token は不要です。

主な body：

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

`version` は `jp` または `intl` のみです。`cmd_type` は `best50`、`best40`、`best35`、`best15`、`allb35`、`allb50`、`apb50`、`fdxb50`、`idlb50`、`sun50` に対応し、`command` には `-lv 14` などのフィルターを指定します。`profile` と、1 件以上の有効な `records.best` が必要です。

画像内の言語はサーバーバージョンで固定されます。`jp` は日本語、`intl` は英語で描画され、ユーザーの言語設定やリクエスト内の他の言語フィールドでは変更できません。

このエンドポイントは画像生成のみです。保存には Import API を使います。

## 成績インポート

ユーザーは `settings` ページで Import Token を作成します。平文は一度だけ表示されます。

```http
POST /api/v2/import/records
Authorization: Bearer <import_token>
Content-Type: application/json
```

例：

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

`rating_block_path` はアップロード不要です。サーバーが `rating` から計算します。

置き換え規則：

- `"records": {"best": []}` は Best を空にします。
- `"records": {"recent": []}` は Recent を空にします。
- セクションを省略すると既存データを保持します。

成功レスポンス：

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

本番 API は次のオリジンを許可しています。

- `https://maimaidx.jp`
- `https://maimaidx-eng.com`
- `https://dxrating.net`

ローカル開発では `http://localhost:5173` と `http://127.0.0.1:5173` も許可されます。
