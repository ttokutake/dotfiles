---
name: personal-app-bootstrap
description: 個人向けWebアプリの新規作成・初回デプロイ・共通構成や設計の見直しに使う。既存アプリの軽微な日常改修・障害対応・通常再配信では、必要な設計・検証の項目だけを参照する。
---

# 個人アプリの立ち上げ

依頼された範囲の工程だけを進める。準備や設計だけの依頼では公開しない。既存アプリの構成見直しで初回公開の手順を再実行しない。

## 1. 実装前に7アプリの現行 main を比較する

`ttokutake` の次のリポジトリで参照した SHA を控え、機能ごとに近い検証済みの構成を選ぶ。

- `podcast-player` は音声とRSSの直接取得、必要時だけの制限付き中継、保存済み音声・履歴の保全。
- `rss-feed-reader` は公開フィードの検査と通信量制限、画像の直接表示、購読の保存と部分失敗。
- `weather-forecast` は静的アセット配信、ブラウザからの直接取得、表示パターンの網羅。
- `supermarket-flyers` は限定公開、埋め込みWorkerの実動作、PWA復帰時の再認証と紙面の鮮度。上流の保存指定を守り、認証切れでも読める永続キャッシュを作らない。
- `nba-scores` は共有DOのキャッシュ・外部API利用上限、試合・選手データの再利用。
- `shared-shopping-list` は限定公開、SQLite DOのスキーマ・期限削除・通知、合成データによるローカル再現。
- `photo-backup` は限定公開、会員別の目録、外部ストレージ、明示的な配信許可。

README・仕様・設計と、Node・pnpmの指定、package.json、ロックファイル、Actions、Wrangler、必要な infra を照合する。Dependency Review・CodeQL・Renovateの設定と、実際の必須チェック・実行履歴・Botの稼働は分けて確認する。

### 文書のバージョン表記

README・docs 配下・AGENTS.md に Node・pnpm・Wrangler などのランタイムやツールの固定版を転記しない。版の参照元は `.node-version`、`package.json`、ロックファイル、CI の実設定に絞り、文書から該当箇所へ案内する。

定期点検では各アプリの同じ main SHA で上記文書のツール名を検索し、前後の説明・表・コマンドを設定と照合する。重複する版番号だけを修正候補にする。API・プロトコル・スキーマの版、互換性の制約、過去の検証を再現する条件、コマンドの実行に不可欠な版指定は、必要な理由を添えて残す。

### 共通設定と定期点検

共通構成の見直しと既存の定期点検では、Cloud の dotfiles ルートで既存の Python・PyYAML・認証済み gh を使う。

```sh
python -X utf8 .agents/skills/personal-app-bootstrap/check.py
```

7件の main を SHA で固定し、CI のジョブ・起動条件・登録名の参照と GitHub 実設定を読み取り比較する。Renovate は JSON の内容を過半数と比較する。全件共通の誤りや Bot の稼働は別途確認する。差分・未確認はどちらも終了コード 1。

**Windows では Python を起動せず、追加インストールを求めない。** 自動インストールもしない。PC の利用が許可されているときだけ、Cloud の 403・非開示項目を既存の認証済み gh で補う。対象の `$repo` は `ttokutake/リポジトリ名`。先に `gh api "repos/$repo/branches/main" --jq .commit.sha` で SHA の一致を確認する。異なる場合は新しい main で比較し直す。

- 登録名だけを `gh variable list -R $repo --json name` と `gh secret list -R $repo --json name` で取得する。Environment は各コマンドに `--env cloudflare-production` を足し、限定公開では `--env cloudflare-read` も別に調べる。check.py の期待名・スコープと出力の参照先を照合する。値・会員情報・生の一覧応答は取得、保存、表示しない。
- 管理項目は `gh api "repos/$repo/<未確認のパス>" --method GET` で必要な項目だけに絞る。`code-scanning/default-setup` は `--jq '{state,schedule,languages}'` で configured・weekly・Actions と JS/TS を確認する。リポジトリ本体は `--jq '[.security_and_analysis | .secret_scanning.status, .secret_scanning_push_protection.status]'` で両方 enabled を確認する。
- `vulnerability-alerts` は `--silent` で成功（204）、`automated-security-fixes` は `--jq .enabled` で false を確認する。後者の 404 は前者で管理アクセスを確認できた場合だけ無効と扱う。

報告では Cloud の差分・Windows で補った結果・残る未確認を SHA と項目別に分ける。アクセス不能や非開示を「登録なし」と解釈せず、差分・未確認が残れば合格にしない。

新規作成時は `ci.yml`（CI）の `verify`、CodeQL Default setup、main 限定の `cloudflare-production` を基本にする。限定公開だけ `cloudflare-read` と `access-audit.yml`（Production Access audit）を追加する。旧名は送信側・必須チェックの両方を確認する。

- 写真と買い物リストの認証用 Secret は `cloudflare-production` の `ACCESS_ALLOWED_EMAILS_JSON`。写真では先行登録を許容し、配信時は必須とする。旧 `MEMBERS` が登録や参照に残れば移行中の差分とする。
- 写真の `PHOTO_BACKUP_MODE` は未登録なら OFF。登録時だけ gh 内で分類し、生の値を出さない。`PHOTO_BACKUP_TARGET` は両環境の Secret とし、片側だけの登録や旧リポジトリ変数の残存を検出する。リポジトリ変数は `CLOUDFLARE_ACCOUNT_ID` と初回監査後の `PHOTO_BACKUP_PIN`。App ID・ホスト・UUID は自動取得する。

## 2. 実行環境と機能の境界で構成する

CUPIDを基本に、Nuxtのクライアント・サーバー・共通コードの分離、Next.jsの機能単位の近接配置、Rails/Laravelの定位置とseed、SvelteKitの近接テスト、Honoの簡潔なAPI設計を参考にする。フレームワークの新規導入や既存構成の一括変更を目的にしない。

- `src/`: ブラウザの画面、スタイル、処理。大きくなった機能だけサブディレクトリに分ける。
- `server/`: Worker、API、DO。サーバー不要のアプリでは作らない。
- `shared/`: 両者で実際に使う型・純粋関数のみ。ブラウザやWorker専用コードへ依存させない。
- `data/`: ビルドや実行時に利用する静的データ。 `public/`: 固定URLの資材。既存の認証・配信制限を保つ。
- `scripts/`: 開発・ビルド・seedなどのコマンド。 `infra/`: 実際の配信・監査用処理。 `docs/`: 設計・データ仕様。ルートには既存の設定と依存定義を置く。
- 単体テストは原則対象と同じ場所の `*.test.ts`。共有の合成データは `tests/fixtures/`、利用者経路は `e2e/`。
- SQLを実際に使うDOは `server/db/schema.ts` と必要な移行・永続化処理を近くに置く。seedは開発専用の明示コマンドと合成データで再現し、実データや本番DBに触れない。KVSにSQLテーブルを強制しない。

既に小さく理解しやすい構成はそのままでよい。空ディレクトリ、不要な汎用パターン、間接層は増やさない。URL・設定・配信物・テスト・依存方向を確認し、実害のある差から順に整える。

## 3. 最初のPRで配信物を試す

Linuxのクリーン環境で `pnpm install --frozen-lockfile`、既存のチェックとテスト、`pnpm build` を通す。Biome・TypeScript・Knip・Vitest・Playwrightは既存のスクリプトにまとめる。Node・pnpmの指定とCI実行値の差は理由を調べ、一律更新しない。

固定版Wranglerでdry-runし、実際のエントリ、アセット、APIを配信時の構成で検証する。Workerはworkerd等で動かし、検証済みファイルと配信入力のSHA-256を照合する。Viteでの成功だけで済ませない。

## 4. 公開範囲と配信経路を決める

保護された main のGitHub Actionsから検証済み成果物をWranglerで直接配信する。PRからの配信と公開プレビューは無効にし、二重配信・再実行・古いSHAからの配信を防ぐ。旧チェック名に合わせてWorkers Buildsを復活させない。

- 公開アプリに不要なAccessやデモモードを足さない。架空データは試験内に限る。
- 限定アプリはHTML・アセット・API・PDFの全経路を保護する。保護された main で配信前・日次・手動の監査を行い、自アプリの Access 設定・ポリシー・Worker の紐付けだけを読み取り専用で照合する。監査が成功した場合だけ配信する。写真の日次監査は配信 ON かつ必要な設定がそろったときだけ実行する。PR 後の `workflow_run` や PR 用ステータスの書き込み、共有ポリシー全体の重複監査は行わない。
- 配信用トークンは対象Workerの最小権限に絞り、読み取り用は必要時だけ分ける。本人の設定作業は場所・変数名・権限・確認方法をまとめて示し、秘密値は求めない。

## 5. 利用者の入口で確認する

既存の起動手順とPlaywrightを使い、準備完了を確認してから隔離データでスマホ幅の通常操作を試す。未認証アクセス、期限切れ、再読み込みと保存状態、登録の部分失敗、通信失敗など対象に効く境界も試す。

初回・再訪・通常リロード・画面切替・復帰の変更前後で、通信件数・転送量・キャッシュ・外部API消費・表示速度を確認する。外部APIは冷温キャッシュ、期限、同時要求、失敗時の再試行、日次/月次上限を意識し、計測は固定入力・モックを優先する。既存の検証値や変更のない経路は再測定せず、未確認の経路を明記する。UX・鮮度・認証・利用者データを犠牲にする最適化は見送る。

本番反映時は同じmain SHAで verify・CodeQL・必要なAccess監査・配信の成功を確かめ、本番入口で操作する。SHA・操作・観測結果を残し、実機やログイン後など未確認の範囲を明記する。

## 6. 参照を追って片付ける

アプリ・CI・運用手順から参照をたどり、移行確認後に仮ファイル・仮リンク・旧手順を消す。Knipやdistだけで判断せず、CSS・画像・スクリプト・Actions・動的参照も確認する。使用中でも余分な中継・通信・重複処理は削減する。

過去の不具合はまず構造を簡単にし、再現例が既存の型・lint・CI・テストで失敗するか試す。見逃す場合だけ既存工程に最小の検査を加え、修正後の成功まで示す。機械で保証できた内容の重複説明は省き、設計理由・復旧・安全性・保存データ互換に必要な判断は残す。定期メンテは既存の枠を使う。
