# セットアップガイド

作成日: 2026-03-24
更新日: 2026-03-25

## 前提条件

- macOS（Darwin）
- [uv](https://docs.astral.sh/uv/) がインストール済み
- Python 3.13（uv が自動管理。`enable_load_extension` 対応済み）

### 前提条件の確認

```bash
# uv がインストールされているか
uv --version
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

30テストが全て PASSED になれば OK。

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

# ヘルスチェック（モデルロードに ~40秒かかる）
sleep 45 && curl -s http://127.0.0.1:7432/health
# → {"status": "ok"} なら OK
```

### 6. 既存セッションの一括取り込み

```bash
uv run --directory ~/.claude/memory-engine claude-memory bulk-ingest
```

`~/.claude/projects/` 配下の全セッション `.jsonl` を走査し DB に取り込む。サーバー起動中は embedding 付き、停止時は FTS5 のみ。

## アップデート

既にインストール済みの環境を最新に更新する:

```bash
cd ~/.claude/memory-engine
git pull
uv sync
launchctl unload ~/Library/LaunchAgents/com.claude.memory-engine.plist
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist
uv run claude-memory setup
```

DB マイグレーションはサーバー起動時に自動実行される。

## アンインストール

```bash
# hooks と launchd を解除（DBは保持）
uv run --directory ~/.claude/memory-engine claude-memory uninstall
```

## ファイル構成

```
~/.claude/memory-engine/
├── .python-version              # Python 3.13 指定
├── pyproject.toml               # 依存定義 + エントリーポイント
├── uv.lock                      # ロックファイル（自動生成）
├── README.md                    # プロジェクト概要
├── claude_memory_engine/
│   ├── __init__.py
│   ├── server.py                # HTTP サーバー（モデル常駐）
│   ├── chunker.py               # transcript → Q&A チャンク分割 + 重要度スコアリング
│   ├── embedder.py              # ベクトル化（512文字切り詰め）
│   ├── storage.py               # SQLite CRUD
│   ├── retriever.py             # ハイブリッド検索（RRF + 時間減衰 + 重要度 + ブースト → リランキング）
│   ├── reranker.py              # Cross-Encoder リランキング
│   ├── config.py                # 共通設定（PORT, SCORE_THRESHOLD, PROJECT_BOOST, PINNED_IMPORTANCE, RERANK_*）
│   ├── ingest.py                # 共通 ingest ロジック（server_ingest / local_ingest）
│   ├── hook_stop.py             # Stop hook（ingest.py を呼び出す）
│   ├── hook_prompt.py           # Prompt hook（差分 ingest + 検索）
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
    ├── setup.md                  # セットアップガイド（本ファイル）
    └── ops.md                    # 運用ガイド

~/Library/LaunchAgents/
└── com.claude.memory-engine.plist  # launchd 自動起動設定
```
