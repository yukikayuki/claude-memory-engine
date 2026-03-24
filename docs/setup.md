# セットアップガイド

作成日: 2026-03-24
更新日: 2026-03-24

## 前提条件

- macOS（Darwin）
- [uv](https://docs.astral.sh/uv/) がインストール済み
- Python 3.13（Homebrew 経由）が `enable_load_extension` をサポートしていること
  - システム Python 3.11.6 は非対応

### 前提条件の確認

```bash
# uv がインストールされているか
uv --version

# Python 3.13 が利用可能か
uv python list --only-installed | grep 3.13

# sqlite3 拡張ロードのサポート確認
uv run --python 3.13 python -c "import sqlite3; c=sqlite3.connect(':memory:'); print(hasattr(c, 'enable_load_extension'))"
# → True なら OK
```

## インストール

### 1. リポジトリのクローン

```bash
git clone https://github.com/yukikayuki/claude-memory-engine.git ~/.claude/memory-engine
```

### 2. 依存パッケージのインストール

```bash
uv sync --directory ~/.claude/memory-engine
```

初回は PyTorch + Ruri v3-310m 等のダウンロードが発生するため数分かかる。

### 3. テスト実行

```bash
uv run --directory ~/.claude/memory-engine pytest tests/ -v
```

16テストが全て PASSED になれば OK。

### 4. セットアップ（自動）

```bash
uv run --directory ~/.claude/memory-engine claude-memory setup
```

このコマンドで以下が自動設定される:
- `~/.claude/settings.json` に Stop / UserPromptSubmit hooks を追加（既存hookは保持）
- `~/Library/LaunchAgents/com.claude.memory-engine.plist` を作成
- `~/.claude/skills/memory-search/SKILL.md` を作成

### 5. サーバーの起動

```bash
# launchd に登録（Mac 起動時に自動起動）
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist

# ヘルスチェック（モデルロードに ~30秒かかる）
sleep 35 && curl -s http://127.0.0.1:7432/health
# → {"status": "ok"} なら OK
```

## 既存セッションの一括取り込み

### サーバー経由（推奨）

サーバーが起動している状態で実行する。embedding 付きで保存される。

```bash
#!/bin/bash
# bulk_ingest.sh

DIR="$HOME/.claude/projects"

for project_dir in "$DIR"/*/; do
    for f in "$project_dir"*.jsonl; do
        [ -f "$f" ] || continue
        session_id=$(basename "$f" .jsonl)
        echo "{\"transcript_path\": \"$f\", \"session_id\": \"$session_id\"}" \
            | uv run --directory ~/.claude/memory-engine claude-memory-stop
    done
done
```

### embedding の一括付与（バックフィル）

FTS5 のみで保存された既存データに embedding を付与する:

```bash
uv run --directory ~/.claude/memory-engine claude-memory-backfill
```

### 結果確認

```bash
uv run --directory ~/.claude/memory-engine claude-memory status
```

## 使い方

### 自動保存

特に操作不要。Claude Code で会話するだけで、応答完了時に自動的にメモリが蓄積される。
サーバー起動中は embedding 付きで保存、サーバー停止時は FTS5 のみで保存。

### 自動注入

特に操作不要。プロンプト送信時に関連する過去の記憶が自動で検索され、Claude のコンテキストに注入される。
サーバー起動中はハイブリッド検索（FTS5 + ベクトル）、サーバー停止時は FTS5 のみ。
5文字未満のプロンプトはスキップされる。

### 手動検索

Claude Code のセッション内で:

```
/memory-search GraphQL Permission
```

## サーバー管理

### サーバーの状態確認

```bash
# ヘルスチェック
curl -s http://127.0.0.1:7432/health

# 全体の状態
uv run --directory ~/.claude/memory-engine claude-memory status

# プロセス確認
ps aux | grep claude-memory-server | grep -v grep

# メモリ使用量（RSS）
ps aux | grep claude-memory-server | grep -v grep | awk '{printf "PID: %s, RSS: %.0f MB\n", $2, $6/1024}'
```

### サーバーの手動起動

```bash
# フォアグラウンド（デバッグ用）
uv run --directory ~/.claude/memory-engine claude-memory-server

# バックグラウンド
nohup uv run --directory ~/.claude/memory-engine claude-memory-server > /tmp/memory-engine-server.log 2>&1 &
```

### サーバーの停止

```bash
# launchd 経由で停止（自動復旧も無効化）
launchctl unload ~/Library/LaunchAgents/com.claude.memory-engine.plist

# プロセスを直接停止（launchd の KeepAlive により自動復旧する）
lsof -ti:7432 | xargs kill
```

### サーバーの再起動

```bash
launchctl unload ~/Library/LaunchAgents/com.claude.memory-engine.plist
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist
```

### ログの確認

```bash
cat /tmp/memory-engine-stderr.log
```

## hooks の無効化

### 一時的に無効化

`~/.claude/settings.json` の hooks セクションを削除またはコメントアウトする。

### Stop hook のみ無効化（保存を停止）

Stop セクションを削除する。自動注入は引き続き動作する。

### UserPromptSubmit hook のみ無効化（自動注入を停止）

UserPromptSubmit セクションを削除する。保存は引き続き動作する。手動検索（`/memory-search`）は引き続き利用可能。

## アンインストール

```bash
# hooks と launchd を解除（DBは保持）
uv run --directory ~/.claude/memory-engine claude-memory uninstall
```

## DB のリセット

```bash
rm ~/.claude/memory-engine/data/memory.db
```

次回の hook 実行時に自動的に再作成される。

## トラブルシューティング

### サーバーが起動しない

```bash
# ログ確認
cat /tmp/memory-engine-stderr.log

# ポートが使用中の場合
lsof -ti:7432 | xargs kill -9
launchctl unload ~/Library/LaunchAgents/com.claude.memory-engine.plist
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist
```

### hook が動作しない

```bash
# hook コマンドを手動実行してエラーを確認
echo '{"transcript_path": "/path/to/transcript.jsonl", "session_id": "test"}' \
    | uv run --directory ~/.claude/memory-engine claude-memory-stop
```

### `enable_load_extension` エラー

```
AttributeError: 'sqlite3.Connection' object has no attribute 'enable_load_extension'
```

→ Python 3.13 (Homebrew) を使用する。`.python-version` が `3.13` になっていることを確認:

```bash
cat ~/.claude/memory-engine/.python-version
# → 3.13
```

### メモリが保存されない

1. サーバーが起動しているか確認: `curl -s http://127.0.0.1:7432/health`
2. transcript.jsonl にテキスト形式の user/assistant メッセージが含まれているか確認
3. 状態を確認: `uv run --directory ~/.claude/memory-engine claude-memory status`

### 検索結果が 0 件

- FTS5 trigram 検索は**3文字以上**のクエリが必要（trigram = 3文字単位）
- 半角英数は大文字・小文字が区別される
- 日本語は部分一致で検索可能
- サーバー停止時はベクトル検索が無効になり、同義語での検索ができない

### メモリ使用量が異常に大きい

通常のサーバープロセスは ~300MB RSS。それ以上の場合:

```bash
# 全プロセス停止
lsof -ti:7432 | xargs kill -9

# launchd 再起動
launchctl unload ~/Library/LaunchAgents/com.claude.memory-engine.plist
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist
```

## ファイル構成

```
~/.claude/memory-engine/
├── .python-version              # Python 3.13 指定
├── .mise.toml                   # mise 環境設定
├── pyproject.toml               # 依存定義 + エントリーポイント
├── uv.lock                      # ロックファイル（自動生成）
├── README.md                    # プロジェクト概要
├── claude_memory_engine/
│   ├── __init__.py
│   ├── server.py                # HTTP サーバー（モデル常駐）
│   ├── chunker.py               # transcript → Q&A チャンク分割
│   ├── embedder.py              # ベクトル化（512文字切り詰め）
│   ├── storage.py               # SQLite CRUD
│   ├── retriever.py             # ハイブリッド検索
│   ├── config.py                # 共通設定（PORT, SERVER_URL）
│   ├── hook_stop.py             # 保存ロジック（HTTP + FTS5 フォールバック）
│   ├── hook_prompt.py           # 注入ロジック（HTTP + FTS5 フォールバック）
│   ├── search_cli.py            # 手動検索 CLI
│   ├── cli.py                   # セットアップ・管理 CLI
│   └── backfill.py              # embedding 一括付与
├── tests/
│   ├── __init__.py
│   ├── test_chunker.py
│   ├── test_storage.py
│   └── test_retriever.py
├── data/
│   └── memory.db                # SQLite データベース（自動作成）
└── docs/
    ├── architecture.md           # アーキテクチャドキュメント
    └── setup.md                  # セットアップガイド（本ファイル）

~/Library/LaunchAgents/
└── com.claude.memory-engine.plist  # launchd 自動起動設定
```
