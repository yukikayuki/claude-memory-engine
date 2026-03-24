# claude-memory-engine

Claude Code の長期記憶エンジン。セッション間で失われる会話の文脈を、自動で保存・検索可能にする。

## 特徴

- **自動保存**: 会話終了時に Q&A ペアを自動でDBに保存
- **自動注入**: プロンプト送信時に関連する過去の記憶をコンテキストに注入
- **ハイブリッド検索**: FTS5 キーワード検索 + Ruri v3-310m ベクトル検索
- **サーバー常駐**: embedding モデルを1プロセスに常駐（~300MB RSS）
- **フォールバック**: サーバー停止時は FTS5 のみで動作

## 前提条件

- macOS
- [uv](https://docs.astral.sh/uv/)
- Python 3.13（Homebrew推奨 — `enable_load_extension` が必要）
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code)

## インストール

```bash
# リポジトリをクローン
git clone https://github.com/yukikayuki/claude-memory-engine.git ~/.claude/memory-engine

# 依存パッケージをインストール
uv sync --directory ~/.claude/memory-engine

# セットアップ（hooks, launchd, skill を自動設定）
uv run --directory ~/.claude/memory-engine claude-memory setup

# サーバーを起動（初回のみ。以降はMac起動時に自動起動）
launchctl load ~/Library/LaunchAgents/com.claude.memory-engine.plist
```

## 使い方

インストール後は特に操作不要。Claude Code で会話するだけで自動的に動作する。

### 手動検索

```
/memory-search GraphQL Permission
```

### 状態確認

```bash
uv run --directory ~/.claude/memory-engine claude-memory status
```

### embedding バックフィル

サーバーが起動している状態で、FTS5 のみで保存された既存データに embedding を付与する:

```bash
uv run --directory ~/.claude/memory-engine claude-memory-backfill
```

## アンインストール

```bash
uv run --directory ~/.claude/memory-engine claude-memory uninstall
```

## アーキテクチャ

```
Claude Code hooks → HTTP → memory-engine server (常駐)
                              ├── chunker: transcript.jsonl → Q&A ペア
                              ├── embedder: Ruri v3-310m (512文字切り詰め)
                              ├── storage: SQLite + FTS5 + sqlite-vec
                              └── retriever: RRF + 時間減衰
```

詳細は [docs/architecture.md](docs/architecture.md) を参照。

## ライセンス

MIT
