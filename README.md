# claude-memory-engine

Claude Code の長期記憶エンジン。セッション間で失われる会話の文脈を、自動で保存・検索可能にする。

## 特徴

- **自動保存**: 会話終了時に Q&A ペアを自動でDBに保存
- **マルチターン対応**: セッション途中でも差分 ingest し、直前の Q&A を即座に検索可能
- **自動注入**: プロンプト送信時に関連する過去の記憶をコンテキストに注入
- **ハイブリッド検索**: FTS5 キーワード検索 + Ruri v3-310m ベクトル検索
- **Cross-Encoder リランキング**: 上位候補を日本語特化 Cross-Encoder で再スコアリング
- **文脈付き embedding**: 前の Q&A を文脈として embedding に含め、文脈依存の発言も検索可能
- **重要度スコアリング**: Q&A の内容に応じた重要度判定（設計判断 > 一般質問 > 相槌）
- **ピン留め**: 「覚えて」「remember this」等で記憶を永続化（時間減衰をスキップ）
- **プロジェクト優先**: 同一プロジェクトの記憶を 1.5 倍ブースト
- **サーバー常駐**: embedding + reranker モデルを1プロセスに常駐（~430MB RSS）
- **フォールバック**: サーバー停止時は FTS5 のみで動作。リランカー失敗時も RRF にフォールバック

## 前提条件

- macOS
- [uv](https://docs.astral.sh/uv/)（Python 3.13 は uv が自動管理）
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

# 既存セッションを一括取り込み（サーバー起動後に実行）
uv run --directory ~/.claude/memory-engine claude-memory bulk-ingest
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
                              ├── chunker: transcript.jsonl → Q&A ペア + 重要度 + 文脈付与
                              ├── embedder: Ruri v3-310m (512文字切り詰め)
                              ├── reranker: Cross-Encoder リランキング
                              ├── storage: SQLite + FTS5 + sqlite-vec
                              └── retriever: RRF + 時間減衰 + 重要度 + ブースト → リランキング
```

| ドキュメント | 内容 |
|-------------|------|
| [docs/architecture.md](docs/architecture.md) | アーキテクチャ・検索アルゴリズム・DB設計 |
| [docs/setup.md](docs/setup.md) | インストール・セットアップ・アンインストール |
| [docs/ops.md](docs/ops.md) | 運用・サーバー管理・トラブルシューティング |
| [docs/tips.md](docs/tips.md) | 使いこなしのコツ・チューニング・FAQ |
| [docs/upgrade.md](docs/upgrade.md) | アップグレード手順・バージョン別の注意事項 |

## ライセンス

MIT
