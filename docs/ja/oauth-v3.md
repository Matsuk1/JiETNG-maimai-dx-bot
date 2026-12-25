# JiETNG Player API v3

<a href="/player/developer" target="_self">開発目的を記入して申請</a>し、管理者の承認後にアプリを登録して、クライアント ID とリダイレクト URI を用意します。リダイレクト URI は登録内容と完全一致させてください。HTTPS を使用し、クエリ、フラグメント、ワイルドカードは含めません。開発用の localhost では HTTP も利用できます。

読み取り専用アプリは審査不要です。`notices.vote`, `sync` または `records.write` には<a href="/player/developer" target="_self">書き込み権限の申請</a>が必要です。利用目的を記入してください。審査はアプリと権限ごとに行われ、承認後もプレイヤーの同意が必要です。

## 認可コードの取得

1. `https://endpoint.jietng.org/.well-known/oauth-authorization-server` から各エンドポイントを取得します。
2. 毎回新しい `state` と PKCE 用の `code_verifier` を生成し、利用者のセッションに保存します。ブラウザで `https://jietng.org/oauth/authorize` を開き、`response_type=code`、`client_id`、`redirect_uri`、空白区切りの `scope`、`state`、`code_challenge`、`code_challenge_method=S256` を渡します。
3. コールバックで `state` を照合します。`error=access_denied` の場合はここで終了します。認可コードは一度だけ、90 秒以内に交換できます。

## トークンの扱い

以下のリクエストは `https://endpoint.jietng.org` 宛てです。トークン操作にはフォーム形式を使います。

- `POST /oauth/token` に `grant_type=authorization_code`、`client_id`、`redirect_uri`、`code`、`code_verifier` を渡します。
- API リクエストには `Authorization: Bearer <access_token>` を付けます。アクセストークンの有効期間は最長 1 時間です。
- 更新時は同じ URL に `grant_type=refresh_token`、`client_id`、`refresh_token` を渡し、新しいトークンの組で置き換えます。更新は直列に実行してください。使用済みの更新トークンを再送すると認可が失効します。認可は最長 30 日間有効です。
- 解除するには `POST /oauth/revoke` に `client_id` と現在の `token` を渡します。プレイヤーもアカウント画面から解除できます。

## スコアの利用

<a href="/player/api" target="_self">API ドキュメント</a>で各権限とパラメーターを確認できます。たとえば `records` で `GET /api/v3/me/records?kind=b50` を取得できます。個人用の Import Token は `POST /api/v2/import/records` 専用です。アプリでインポートする場合は `records.write` の許可を得て `POST /api/v3/me/import` に JSON を送ります。インポートモードのプレイヤー情報とベストスコアが置き換わります。

ゲーム内フレンドには friends、画像認識には recognition が必要です。ocr・title・crop・manual を利用できます。お知らせは catalog で取得できます。チャット操作は各プラットフォーム専用です。

## スコアグループと絞り込み

自分のスコア、スコア画像、フレンドのスコアを取得するときは、`kind` に `b50` などを指定します。フレンドの場合は一覧から取得した `key` も必要です。`options` は最大 256 文字の文字列で、指定できるのは 1 回だけです。オプションと値をスペースで区切ると、すべての条件が適用されます。`best` と `recent` では `options` を省略してください。

たとえば `-diff master -lv 13+ -page 2` は MASTER 13+ の 2 ページ目を取得します。URL ではスペースを `%20`、`+` を `%2B` に変換します。書式と別名は OpenAPI の `x-score-options` と `x-score-kinds` に記載しています。

```http
GET /api/v3/me/records?kind=b50&options=-diff%20master%20-lv%2013%2B%20-page%202
```
