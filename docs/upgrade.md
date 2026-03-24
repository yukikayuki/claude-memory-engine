# アップグレードガイド

## 基本手順

```bash
cd ~/.claude/memory-engine
git pull
uv sync
launchctl unload ~/Library/LaunchAgents/com.claude.memory-engine.plist
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist
uv run claude-memory setup
```

DB マイグレーションはサーバー起動時に自動実行される。

## バージョン別の注意事項

### v0.1.0 → 最新

初期リリースからのアップグレード。以下の変更が含まれる:

#### DB マイグレーション（自動）

`memories` テーブルに `importance` カラムが追加される。既存データは `importance = 1.0`（デフォルト）で動作する。マイグレーションはサーバー起動時に自動実行される。

#### 新規モジュール

- `ingest.py` — hook の共通 ingest ロジック
- `reranker.py` — Cross-Encoder リランキング（~130MB のモデルが初回起動時にダウンロードされる）

#### hooks の更新

`hook_prompt.py` の動作が変更されている（差分 ingest + セッション除外 + プロジェクトブースト）。hooks を再設定する:

```bash
uv run --directory ~/.claude/memory-engine claude-memory setup
```

#### 既存セッションの取り込み

bulk-ingest コマンドが追加された。まだ DB に入っていない過去のセッションを一括取り込みできる:

```bash
uv run --directory ~/.claude/memory-engine claude-memory bulk-ingest
```

#### embedding フォーマットの変更

新規 ingest では前の Q&A を文脈として embedding に含めるようになった（`{context} {user_text} {assistant_text}`）。既存の embedding は `{user_text} {assistant_text}` のまま。

全件を新フォーマットで再 embedding したい場合は、DB をリセットして bulk-ingest を再実行する:

```bash
# 注意: 既存データが削除される
rm ~/.claude/memory-engine/data/memory.db
uv run --directory ~/.claude/memory-engine claude-memory bulk-ingest
```

#### メモリ使用量の増加

リランカーモデルの追加により、サーバーのメモリ使用量が ~300MB → ~430MB に増加する。

## トラブルシューティング

### アップグレード後にサーバーが起動しない

```bash
# ログ確認
cat /tmp/memory-engine-stderr.log

# 依存パッケージの再インストール
uv sync --reinstall

# サーバー再起動
launchctl unload ~/Library/LaunchAgents/com.claude.memory-engine.plist
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist
```

### hook がエラーになる

hooks のコマンドパスが古い場合がある。再設定で解決する:

```bash
uv run --directory ~/.claude/memory-engine claude-memory setup
```

### テストが失敗する

```bash
# 環境をクリーンにして再テスト
uv sync --reinstall
uv run --directory ~/.claude/memory-engine pytest tests/ -v
```

### リランカーモデルのダウンロードに失敗する

ネットワーク環境によっては Hugging Face からのダウンロードが失敗する。サーバーはリランカーなしでも起動する（警告ログが出力される）。

手動でダウンロードする場合:

```bash
uv run python -c "from sentence_transformers import CrossEncoder; CrossEncoder('hotchpotch/japanese-reranker-cross-encoder-small-v1')"
```
