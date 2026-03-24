# Tips

## 記憶を効果的に使うコツ

### ピン留めで重要な情報を永続化する

「覚えて」「忘れないで」「remember this」を含む発言は自動的にピン留めされ、時間減衰をスキップする。設計判断やルールを確実に残したいときに使う。

```
このプロジェクトではテストを必ず書くルールにしている。覚えて。
```

ピン留めされた記憶は半年、1年経っても検索結果に残り続ける。

### 重要度が高くなる発言パターン

以下のキーワードを含むと重要度が自動的に上がる:

- 「理由」「なぜ」 → 設計判断の根拠
- 「設計」「方針」「決定」 → アーキテクチャの決定事項
- 「ルール」「規約」「禁止」 → コーディング規約
- 長い説明（200文字超） → 詳細な指示
- コードブロック付きの応答 → 具体的な実装

### 重要度が低くなる発言パターン

短い相槌（「ok」「はい」「thanks」等）は自動的に低スコアになり、検索結果に出にくくなる。

### 検索結果が思い通りでないとき

手動検索で確認できる:

```
/memory-search 設計方針 認証
```

キーワードは日本語でも英語でも検索可能。3文字以上で検索される（FTS5 trigram の制約）。

## チューニング

### スコア閾値を調整する

`config.py` の `SCORE_THRESHOLD` を変更する:

```python
# 厳しくする（ノイズを減らす、ヒット数が減る）
SCORE_THRESHOLD = 0.01

# 緩くする（ヒット数が増える、ノイズも増える）
SCORE_THRESHOLD = 0.003
```

変更後はサーバー再起動が必要。

### プロジェクトブーストを調整する

`config.py` の `PROJECT_BOOST` を変更する:

```python
# 同一プロジェクトをより強く優先（2倍）
PROJECT_BOOST = 2.0

# プロジェクトブーストを無効化
PROJECT_BOOST = 1.0
```

### リランキングを無効化する

応答速度を優先したい場合、`server.py` の `main()` でリランカーのロードをスキップできる:

```python
# _config.RERANK_ENABLED = True  # この行をコメントアウト
```

リランキングなしでも FTS5 + ベクトル検索 + RRF は動作する。応答が 200〜500ms 速くなる。

## よくある質問

### Q: 特定の記憶を削除したい

現時点では CLI コマンドはない。SQLite を直接操作する:

```bash
# 特定のキーワードを含む記憶を確認
sqlite3 ~/.claude/memory-engine/data/memory.db \
  "SELECT id, substr(user_text, 1, 50) FROM memories WHERE user_text LIKE '%キーワード%'"

# 削除
sqlite3 ~/.claude/memory-engine/data/memory.db \
  "DELETE FROM memories WHERE id = 123"
```

FTS5 インデックスはトリガーで自動同期される。

### Q: DB が大きくなりすぎた

```bash
# サイズ確認
ls -lh ~/.claude/memory-engine/data/memory.db

# 古い記憶を削除（例: 90日以上前）
sqlite3 ~/.claude/memory-engine/data/memory.db \
  "DELETE FROM memories WHERE created_at < unixepoch() - 90*86400"

# DB を圧縮
sqlite3 ~/.claude/memory-engine/data/memory.db "VACUUM"
```

### Q: 別のマシンに記憶を移行したい

```bash
# エクスポート（DB ファイルをコピー）
cp ~/.claude/memory-engine/data/memory.db /path/to/backup/

# インポート（新しいマシンで）
cp /path/to/backup/memory.db ~/.claude/memory-engine/data/
```

### Q: サーバーなしでも使える？

使える。サーバーが停止していると FTS5 キーワード検索のみで動作する。ベクトル検索・リランキングは無効になるが、基本的な検索は機能する。

### Q: 複数のプロジェクトで共有される？

はい。全プロジェクトの記憶が1つの DB に保存される。検索時は同一プロジェクトの記憶が 1.5 倍ブーストされるが、他プロジェクトの記憶も検索対象に含まれる。

### Q: セッション途中の会話も検索される？

はい（マルチターン対応）。プロンプト送信時に差分 ingest が走り、直前までの Q&A が DB に保存される。ただし現在セッションの記憶は検索結果から除外される。
