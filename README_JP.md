# JiETNG

[简体中文](README.md) · [English](README_EN.md) · [日本語](README_JP.md)

JiETNG は日本版と海外版のスコア同期、フレンド検索、画像生成、スクリーンショット認識、データの入出力に対応します。ウェブと各チャットでは共通のアカウント UUID で成績を管理します。

[ホーム](https://jietng.org) · [使い方](https://jietng.org/player/guide) · [API ドキュメント](https://jietng.org/player/api) · [管理画面](https://dashboard.jietng.org)

## 導入と開発

- [導入手順](deploy/PLATFORM.md)に沿って MySQL、楽曲データ、秘密情報、コンテナを準備します。移行前に既存のデータベースとファイルをバックアップしてください。
- [コア](modules/README.md)と[ゲートウェイ](docs/ja/channels-v3.md)を別々に起動します。LINE、[Discord](discord_bot/README.md)、[QQ](deploy/QQ.md)、WeChat は設定済みのものだけを有効にします。[公開設定](deploy/SITE.md)で内部 API への外部アクセスを遮断します。
- 外部アプリには PKCE を使う [OAuth v3](docs/ja/oauth-v3.md) と [Python SDK](client/README.md) を用意しています。インポートトークンはアップロード専用です。
- テストには `modules.application.create_app()` を使用します。`main` を読み込むとサービスが起動します。`ruff check .` と `python -m pytest tests -q` を実行してください。結合テストでは専用の `JIETNG_TEST_MYSQL_SOCKET` を設定し、Chromium を使う場合は `JIETNG_RENDER_TESTS=1` を指定します。

## コントリビューション

Issue と Pull Request の提出を歓迎します！

### 開発フロー

1. このリポジトリをフォーク
2. フィーチャーブランチを作成：`git checkout -b feature/your-feature`
3. 変更をコミット：`git commit -am 'Add some feature'`
4. ブランチをプッシュ：`git push origin feature/your-feature`
5. Pull Request を提出

### コード規約

- PEP 8 コーディング規約に従う
- 型アノテーションを追加
- docstring を記述
- 提出前にテストを実行（利用可能な場合）

---

## ライセンス

**Copyright © 2025 - 2026 Matsuki. All Rights Reserved.**

本ソフトウェアはプロプライエタリソフトウェアです。著作権者の明示的な書面による許可なく、本ソフトウェアの複製、変更、配布、使用は固く禁じられています。

詳細は [LICENSE](LICENSE) をご覧ください。

---

## 謝辞

- [LINE Messaging API](https://developers.line.biz/) - メッセージプラットフォーム
- [Maimai DX](https://maimai.sega.jp/) - SEGA オリジナルゲーム
- [DXRating](https://github.com/gekichumai/dxrating) - 楽曲データソース
- [arcade-songs](https://arcade-songs.zetaraku.dev) - アーケードゲーム楽曲データベース
- すべてのコントリビューターとユーザー

---

## お問い合わせ

- **プロジェクト**: https://github.com/Matsuk1/JiETNG
- **Issue**: https://github.com/Matsuk1/JiETNG/issues
- **LINE Bot**: [@299bylay](https://line.me/R/ti/p/@299bylay)

---

<div align="center">

**このプロジェクトが役に立ったら、ぜひ Star をください！**

製作者: [Matsuk1](https://github.com/Matsuk1)

</div>
