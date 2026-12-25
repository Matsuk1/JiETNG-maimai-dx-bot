# 使い方

LINE またはユーザー名でログインします。LINE で JiETNG を使っていた方は、同じ LINE アカウントでログインすると、これまでのスコアを引き継げます。

<div class="guide-steps">

## ゲームアカウントを連携

「アカウント詳細」で「連携・インポート」を開きます。国内版（JP）か海外版（INTL）を選び、SEGA ID でログインして Aime を選択します。連携済みなら次へ進んでください。

<a href="/player/security" target="_self">アカウント詳細</a>

## スコアを同期

プレイ後にホームの「スコア同期」をタップします。同期が終わると、プレイヤー情報の下に最終更新日時が表示されます。

<a href="/player/overview" target="_self">ホーム</a>

## スコアを確認

「全曲」では譜面ごとのベストスコアを、「最近」では直近のプレイ履歴を確認できます。カードをタップすると楽曲の詳細が開きます。

<a href="/player/records" target="_self">スコア管理</a>

</div>

## その他の使い方

<details>
<summary>SEGA ID を連携せずに取り込むには？</summary>

「連携・インポート」でインポートを選び、初回のみ表示される Import Token を保存します。[ブックマークレット](/bookmarklet)を登録し、ゲームの公式サイトにログインして実行します。トークンを入力して **Upload** をタップしてください。紛失した場合は新しいトークンを発行し、古いものを取り消してください。

</details>

<details>
<summary>LINE でスコア画像を作るには？</summary>

JiETNG を友だちに追加し、個別トークで `bind` を送信して連携します。連携済みなら `maimai update` で同期し、`b50` や `rct50` でスコア画像を作成できます。[コマンド一覧](/commands/)もご覧ください。

<LineFriendButton />

</details>

<details>
<summary>連携を更新・解除するには？</summary>

「アカウント詳細」で「連携を更新」を選ぶとログイン情報を変更できます。ゲーム連携を解除するとログイン情報とインポートトークンが削除され、アプリの認可が取り消されます。過去のスコアは残ります。

</details>

[よくある質問](/more/faq) · [サポート](/more/support)
