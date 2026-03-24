# CLAUDE.md

## プロジェクト概要

Claude Code の長期記憶エンジン。セッション間の会話コンテキストを SQLite に保存し、FTS5 キーワード検索 + Ruri v3-310m ベクトル検索のハイブリッドで自動検索・注入する。

## 技術スタック

- Python 3.13（uv が自動管理。`enable_load_extension` 対応済み）
- uv（Python・パッケージ管理）
- SQLite + FTS5 + sqlite-vec
- sentence-transformers（Ruri v3-310m）
- pytest

## 開発コマンド

```bash
# テスト
uv run --directory ~/.claude/memory-engine pytest tests/ -v

# サーバー起動（フォアグラウンド）
uv run --directory ~/.claude/memory-engine claude-memory-server

# 状態確認
uv run --directory ~/.claude/memory-engine claude-memory status

# セットアップ（hooks + launchd + skill）
uv run --directory ~/.claude/memory-engine claude-memory setup

# 既存セッションの一括取り込み
uv run --directory ~/.claude/memory-engine claude-memory bulk-ingest
```

## アーキテクチャ

```
Claude Code hooks → HTTP → memory-engine server (常駐, port 7432)
                              ├── chunker → 重要度スコアリング → storage (SQLite)
                              ├── embedder (Ruri v3-310m, 512文字切り詰め)
                              ├── reranker (Cross-Encoder リランキング)
                              └── retriever (FTS5 + vector → RRF + 時間減衰 + 重要度 + プロジェクトブースト → リランキング)
```

- **サーバー**: 1プロセス常駐でモデルをメモリに保持（~430MB RSS: Ruri 300MB + Reranker 130MB）
- **hook**: HTTP通信のみ。サーバー停止時はFTS5のみでフォールバック（モデルロードしない）
- **DB接続**: サーバー内で1接続を再利用（シングルスレッド）

## モジュール構成

| モジュール | 責務 |
|-----------|------|
| `server.py` | HTTPサーバー。/ingest, /search, /backfill, /health |
| `chunker.py` | transcript.jsonl → Q&Aペア + 重要度スコアリング。thinking/tool_use/tool_resultはスキップ |
| `storage.py` | SQLite CRUD + FTS5 + sqlite-vec |
| `retriever.py` | ハイブリッド検索。RRFスコア統合 + Cross-Encoderリランキング + 時間減衰 + 重要度 |
| `reranker.py` | Cross-Encoder（japanese-reranker-cross-encoder-small-v1）によるリランキング |
| `embedder.py` | Ruri v3-310m。テキスト512文字切り詰め、batch_size=8 |
| `config.py` | PORT, SERVER_URL, SCORE_THRESHOLD, PROJECT_BOOST, PINNED_IMPORTANCE, RERANK_* の一元管理 |
| `ingest.py` | 共通 ingest ロジック。server_ingest / local_ingest |
| `hook_stop.py` | Stop hook。ingest.py を呼び出す |
| `hook_prompt.py` | Prompt hook。差分ingest + 検索。フォールバック時はDB接続を共有 |
| `cli.py` | setup / status / uninstall CLI |
| `backfill.py` | 既存データへのembedding一括付与（サーバー経由） |
| `search_cli.py` | /memory-search スキル用CLI |

## コーディング規約

- hookスクリプト（hook_stop.py, hook_prompt.py）では重いモジュール（numpy, sqlite_vec）をトップレベルでインポートしない。フォールバック関数内で遅延インポートする
- サーバーのDB接続はグローバルシングルトン `_get_conn()` で管理
- `config.py` の SERVER_URL / PORT を使う。ハードコードしない
- FTS5クエリは `sqlite3.OperationalError` をキャッチする（特殊文字対策）

## テスト

```bash
uv run --directory ~/.claude/memory-engine pytest tests/ -v
```

30テスト: chunker(16), retriever(9), storage(5)
