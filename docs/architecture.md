# アーキテクチャドキュメント

作成日: 2026-03-24
更新日: 2026-03-24

## 概要

Claude Code の長期記憶エンジン。セッション間で失われる会話の文脈を、自動で保存・検索可能にするシステム。

**設計原則**:
- SQLite 1 ファイルで完結（外部サービス不依存）
- LLM トークン消費ゼロ（バックグラウンド処理に LLM を使わない）
- 手動操作ゼロ（保存は自動、検索もプロンプト送信時に自動注入）

**参考**: [Claude Codeへの長期記憶実装](https://zenn.dev/noprogllama/articles/7c24b2c2410213)

## システム構成図

```
┌─────────────────────────────────────────────────────────────┐
│                     Claude Code                              │
│                                                              │
│  ┌──────────────┐              ┌───────────────────┐         │
│  │ UserPrompt   │── hook ──→  │ claude-memory-    │         │
│  │ Submit       │  ←── stdout ─│ prompt (HTTP検索)  │         │
│  └──────────────┘              └────────┬──────────┘         │
│                                         │ HTTP POST /search  │
│  ┌──────────────┐              ┌────────┴──────────┐         │
│  │ Stop         │── hook ──→  │ claude-memory-    │         │
│  │ (応答完了)    │              │ stop (HTTP保存)    │         │
│  └──────────────┘              └────────┬──────────┘         │
│                                         │ HTTP POST /ingest  │
│  ┌──────────────┐              ┌────────┴──────────┐         │
│  │ /memory-     │── skill ──→ │ claude-memory-    │         │
│  │ search       │              │ search (手動検索)  │         │
│  └──────────────┘              └────────┬──────────┘         │
│                                         │                    │
└─────────────────────────────────────────┼────────────────────┘
                                          │ HTTP
                    ┌─────────────────────▼──────────────────────┐
                    │     memory-engine server (常駐プロセス)       │
                    │     http://127.0.0.1:7432                   │
                    │     メモリ使用量: ~430MB (RSS)                │
                    │     (Ruri 300MB + Reranker 130MB)            │
                    │                                              │
                    │  ┌───────────┐    ┌──────────────────┐      │
                    │  │ chunker   │───→│ storage          │      │
                    │  │ (.jsonl   │    │ (SQLite+FTS5     │      │
                    │  │  → Q&A    │    │  +sqlite-vec)    │      │
                    │  │  +重要度  │    └────────┬─────────┘      │
                    │  │  +文脈)   │             │                 │
                    │  └───────────┘    ┌────────▼─────────┐      │
                    │                   │ retriever        │      │
                    │  ┌───────────┐    │ (RRF+時間減衰    │      │
                    │  │ embedder  │←──│  +重要度+ブースト│      │
                    │  │ (Ruri v3) │    │  →リランキング)  │      │
                    │  │ 常駐ロード │    └────────┬─────────┘      │
                    │  └───────────┘             │                 │
                    │  ┌───────────┐    ┌────────▼─────────┐      │
                    │  │ reranker  │←──│ Cross-Encoder    │      │
                    │  │ (常駐)    │    │ 再スコアリング    │      │
                    │  └───────────┘    └──────────────────┘      │
                    └──────────────────────────────────────────────┘
                                          │
                              ┌───────────▼────────────┐
                              │  ~/.claude/memory-     │
                              │  engine/data/memory.db │
                              │  (SQLite)              │
                              └────────────────────────┘
```

## サーバーアーキテクチャ

### 設計動機

embedding モデル（Ruri v3-310m + PyTorch）は約 300MB のメモリを消費する。hook は `uv run` で都度プロセスを起動するため、hook ごとにモデルをロードすると複数プロセスでメモリが爆発する（実測 27GB）。

**解決策**: モデルを 1 プロセスに常駐させ、hook は HTTP 通信のみ行う。

### サーバー（`claude_memory_engine/server.py`）

- `http://127.0.0.1:7432` で待機
- 起動時に Ruri v3-310m + Cross-Encoder を事前ロード（~40秒）
- リランカーのロードに失敗した場合は警告ログを出してリランキングなしで継続
- `launchd` でMac起動時に自動起動、クラッシュ時も自動復旧

| エンドポイント | メソッド | 機能 |
|--------------|---------|------|
| `/health` | GET | ヘルスチェック |
| `/ingest` | POST | トランスクリプト保存 + embedding 生成 |
| `/search` | POST | ハイブリッド検索（FTS5 + ベクトル） |
| `/backfill` | POST | 既存データへの embedding 一括付与 |

### hook のフォールバック戦略

hook はサーバーに HTTP リクエストを送信し、サーバーが停止している場合は **FTS5 のみ**でフォールバックする。フォールバック時は**モデルロードを一切行わない**。

```
hook 実行
  → HTTP POST to server
  → 成功: サーバーが処理（ベクトル検索あり）
  → 失敗 (ConnectionRefused等): ローカル FTS5 のみで処理（ベクトル検索なし）
```

## データフロー

### 保存フロー（Stop hook）

```
Claude 応答完了
  → Stop hook 発火
  → stdin から {session_id, transcript_path} を受け取る
  → HTTP POST /ingest をサーバーに送信
    → サーバー: processed_sessions テーブルから前回処理済み行番号を取得
    → transcript.jsonl の未処理行のみをパース
    → Q&A チャンク抽出 → テキスト 512 文字に切り詰め → embedding 生成
    → chunk_hash (SHA256) で重複チェック → 新規のみ INSERT
    → processed_sessions の last_line を更新
  → サーバー停止時: ローカルで FTS5 のみ保存（embedding なし）
```

### 検索フロー（UserPromptSubmit hook）

```
ユーザーがプロンプトを送信
  → UserPromptSubmit hook 発火
  → stdin から {session_id, prompt, cwd} を受け取る（5文字未満はスキップ）
  → 差分 ingest: セッション途中の新しい Q&A を先に保存（マルチターン対応）
  → HTTP POST /search をサーバーに送信
    → FTS5 trigram キーワード検索 (上位20件)
    → ベクトル類似度検索 (上位20件)
    → 現在セッションの結果を除外
    → RRF (Reciprocal Rank Fusion) でスコア統合
    → 時間減衰 (半減期30日) を適用（ピン留め記憶はスキップ）
    → 重要度スコアを乗算
    → 同一プロジェクトの記憶をブースト (×1.5)
    → 上位10件を Cross-Encoder でリランキング（順序のみ変更、スコアは RRF を保持）
    → スコア閾値 (0.005) 未満の結果を除外
    → 上位5件を返却
  → サーバー停止時: ローカルで FTS5 のみ検索（DB接続を ingest と共有）
  → 結果を Markdown に整形 → stdout に出力 → Claude のコンテキストに注入
```

## モジュール構成

### CLI エントリーポイント（`pyproject.toml [project.scripts]`）

| コマンド | モジュール | 役割 |
|---------|-----------|------|
| `claude-memory-server` | `server:main` | 常駐サーバー起動（launchd経由） |
| `claude-memory-stop` | `hook_stop:main` | 保存処理（Stop hook） |
| `claude-memory-prompt` | `hook_prompt:main` | 自動注入（UserPromptSubmit hook） |
| `claude-memory-search` | `search_cli:main` | 手動検索（`/memory-search` スキル） |
| `claude-memory-backfill` | `backfill:main` | 既存データへの embedding 付与 |
| `claude-memory` | `cli:main` | セットアップ・状態確認・アンインストール |

### コアモジュール（`claude_memory_engine/`）

| ファイル | 責務 |
|---------|------|
| `server.py` | HTTP サーバー。モデル常駐、保存・検索・バックフィルのエンドポイント提供 |
| `chunker.py` | transcript.jsonl → Q&A ペア分割 + 重要度スコアリング。user/assistant のテキストブロックのみ抽出し、thinking・tool_use・tool_result・progress はスキップ |
| `storage.py` | SQLite の初期化・CRUD。FTS5 全文検索インデックス管理。sqlite-vec によるベクトル検索。差分管理テーブル操作 |
| `retriever.py` | FTS5 + ベクトルのハイブリッド検索。RRF スコア統合、時間減衰、重要度、プロジェクトブースト、セッション除外、Cross-Encoder リランキング |
| `reranker.py` | Cross-Encoder（japanese-reranker-cross-encoder-small-v1）によるリランキング。遅延ロードで hook 安全 |
| `embedder.py` | Ruri v3-310m による埋め込みベクトル生成。テキストは 512 文字に切り詰め。サーバープロセスでのみ使用 |
| `ingest.py` | 共通 ingest ロジック（server_ingest / local_ingest）。hook_stop と hook_prompt で共用 |
| `hook_stop.py` | Stop hook: ingest.py を呼び出す |
| `hook_prompt.py` | Prompt hook: 差分 ingest + 検索。サーバー停止時は DB 接続を ingest と検索で共有 |
| `search_cli.py` | 手動検索の CLI。stdin から JSON を受け取り、整形結果を stdout に出力 |
| `config.py` | 共通設定（PORT, SERVER_URL, SCORE_THRESHOLD, PROJECT_BOOST, PINNED_IMPORTANCE, RERANK_*） |
| `cli.py` | セットアップ・状態確認・アンインストール CLI |
| `backfill.py` | 既存データへの embedding 一括付与（サーバー経由） |

## データベース設計

### memories テーブル

| カラム | 型 | 説明 |
|--------|-----|------|
| id | INTEGER PK | 自動採番 |
| session_id | TEXT | Claude Code セッション ID |
| project | TEXT | プロジェクトディレクトリパス (cwd) |
| user_text | TEXT | ユーザーの発言テキスト |
| assistant_text | TEXT | Claude の応答テキスト |
| chunk_hash | TEXT UNIQUE | `SHA256(session_id:user_text)` による重複防止キー |
| timestamp | TEXT | メッセージの ISO8601 タイムスタンプ |
| created_at | REAL | 保存時の Unix timestamp（時間減衰計算用） |
| importance | REAL | 重要度スコア（0.3〜2.0、ピン留め時は 10.0） |
| embedding | BLOB | float32 ベクトル 768次元（サーバー経由で付与、フォールバック保存時は NULL） |

### memories_fts テーブル（FTS5 仮想テーブル）

- `user_text` と `assistant_text` を全文検索対象とする
- `tokenize='trigram'` により日本語の部分一致検索が可能（形態素解析不要）
- `content=memories, content_rowid=id` で memories テーブルと同期
- INSERT/UPDATE/DELETE トリガーで自動同期

### processed_sessions テーブル

| カラム | 型 | 説明 |
|--------|-----|------|
| session_id | TEXT PK | セッション ID |
| last_line | INTEGER | 最後に処理した transcript の行番号 |

## 検索アルゴリズム

### FTS5 キーワード検索

- SQLite FTS5 の `MATCH` 演算子でキーワード検索
- trigram トークナイザーにより3文字単位の断片に分割
- BM25 スコアリング（`rank` カラム）で関連度順にソート

### ベクトル検索

- Ruri v3-310m（768 次元、日本語特化モデル）でテキストをベクトル化
- 保存時プレフィックス: `"文章: "` / 検索時プレフィックス: `"クエリ: "`
- テキストは 512 文字に切り詰め（長文での attention メモリ爆発防止）
- sqlite-vec の `vec_distance_cosine()` でコサイン距離を計算
- サーバー常駐プロセスでのみモデルロード（hook は HTTP 通信のみ）

### RRF（Reciprocal Rank Fusion）

```
rrf_score(rank) = 1 / (60 + rank)    ※ rank は 0 始まり
```

- FTS5 結果とベクトル検索結果それぞれに RRF スコアを付与
- 同一 ID が両方に出現した場合はスコアを**加算**
- 正規化が不要で、異なるスケールのスコアを統合できる

### 時間減衰

```
decay = 0.5 ^ (経過日数 / 30)
```

| 経過日数 | 減衰係数 |
|---------|---------|
| 0日（今日） | 1.0 |
| 30日 | 0.5 |
| 60日 | 0.25 |
| 90日 | 0.125 |

### 重要度スコアリング

Q&A ペアの内容に基づいて重要度（importance）を自動付与する:

| 条件 | importance |
|------|-----------|
| 「覚えて」「忘れないで」「remember this」等 | 10.0（ピン留め） |
| 「理由」「設計」「方針」等のキーワード | +0.5 |
| ユーザー入力が 200 文字超 | +0.3 |
| アシスタント応答にコードブロック | +0.2 |
| 通常の Q&A | 1.0 |
| 短い相槌（「はい」「ok」「thanks」等） | 0.3 |

ピン留めされた記憶は時間減衰をスキップし、永続的に検索結果に残る。

### プロジェクトブースト

検索時に `cwd`（現在のプロジェクトパス）と一致する記憶に `PROJECT_BOOST`（1.5 倍）を掛ける。他プロジェクトの記憶も検索対象のまま残る。

### スコア閾値

`SCORE_THRESHOLD`（0.005）未満の結果はプロンプトに注入しない。低関連度のノイズを除去する。

### セッション除外

現在セッションの Q&A は検索結果から除外する。ユーザーが既に文脈を持つ情報を重複注入しない。

### Cross-Encoder リランキング

RRF + 各種ブースト後の上位 `RERANK_TOP_N`（10件）を Cross-Encoder で再スコアリングし、最終的な順序を決定する。

- モデル: `hotchpotch/japanese-reranker-cross-encoder-small-v1`（日本語特化、~130MB）
- Cross-Encoder は query と document を同時に読むため、Bi-Encoder（Ruri）より精度が高い
- **順序のみ変更**。スコアは RRF のものを保持し、SCORE_THRESHOLD との整合性を維持
- `RERANK_ENABLED` はデフォルト False。サーバー起動時に True に切り替え
- リランカー失敗時は RRF 結果にフォールバック（stderr にログ）

### 文脈付き embedding

各チャンクの embedding 生成時に、前の Q&A ペアの要約（各100文字）を文脈として含める。

```
embedding テキスト = {前Q&Aの要約} {user_text} {assistant_text}
```

「その方法で進めて」のような文脈依存の発言も、前の Q&A の内容でベクトル検索にヒットする。差分 ingest（`start_line > 0`）でも前方スキャンで直前の Q&A を復元する。

### 最終スコア

**最終スコア** = `rrf_score × time_decay × importance × project_boost`

（ピン留め記憶の場合、time_decay = 1.0）

最終スコアで順位を決定した後、Cross-Encoder で並び替える。

## Claude Code 統合

### hooks（`~/.claude/settings.json`）

`claude-memory setup` コマンドで自動設定される。

| イベント | コマンド | タイムアウト |
|---------|---------|------------|
| Stop | `claude-memory-stop` | 120秒 |
| UserPromptSubmit | `claude-memory-prompt` | 30秒 |

### launchd（`~/Library/LaunchAgents/com.claude.memory-engine.plist`）

- Mac 起動時にサーバーを自動起動（`RunAtLoad`）
- クラッシュ時に自動復旧（`KeepAlive`）
- ログ: `/tmp/memory-engine-stdout.log`, `/tmp/memory-engine-stderr.log`

### スキル（`~/.claude/skills/memory-search/SKILL.md`）

- `/memory-search <検索クエリ>` で手動検索を実行
- 内部で `claude-memory-search` を呼び出し

## チャンキング戦略

transcript.jsonl の各行を以下のルールで Q&A ペアに変換する:

**抽出対象**:
- `type: "user"` で content にテキストを含むもの → ユーザー質問
- `type: "assistant"` で content に `type: "text"` ブロックを含むもの → アシスタント回答

**スキップ対象**:
- `type: "file-history-snapshot"` / `type: "progress"` / `type: "system"`
- `thinking` ブロックのみの assistant メッセージ
- `tool_use` のみの assistant メッセージ
- `tool_result` のみの user メッセージ

**ペアリング**: user → assistant の順に出現したペアを 1 チャンクとする。

**文脈（context）**: 各チャンクに前の Q&A ペアの要約（各100文字）を `context` フィールドとして付与。embedding 生成時に含める（DBには保存しない）。差分 ingest 時は前方スキャンで直前の Q&A を復元する。

## 技術スタック

| 項目 | 技術 |
|------|------|
| 言語 | Python 3.13（uv が自動管理） |
| パッケージ管理 | uv（Python・パッケージ管理） |
| データベース | SQLite（WAL モード） |
| 全文検索 | FTS5（trigram トークナイザー） |
| ベクトル検索 | sqlite-vec + Ruri v3-310m |
| 埋め込みモデル | cl-nagoya/ruri-v3-310m（768次元） |
| リランキング | hotchpotch/japanese-reranker-cross-encoder-small-v1 |
| HTTP サーバー | Python 標準ライブラリ http.server |
| プロセス管理 | macOS launchd |
| テスト | pytest |

## メモリ使用量

| コンポーネント | 使用量 |
|--------------|--------|
| サーバープロセス（Ruri v3-310m + Cross-Encoder + PyTorch） | ~430MB RSS |
| hook プロセス（HTTP 通信のみ） | ~30MB RSS（一時的） |
| SQLite DB（134レコード時点） | ~1MB |

## 制限事項・既知の課題

1. **サーバー停止時はベクトル検索・リランキングなし**: FTS5 のみのフォールバック。同義語・言い換えの検索精度が低下する
2. **テキスト 512 文字で切り詰め**: embedding 生成時にテキスト（context 含む）を切り詰めるため、長文の後半部分はベクトル検索に反映されない
3. **Stop hook は毎応答ごとに発火**: 差分管理で効率化しているが、長いセッションでは transcript 全体の読み込みが発生する
4. **短いプロンプト（5文字未満）は自動注入をスキップ**: ノイズ削減のため
5. **サーバー起動に ~40秒**: 2つのモデルロードのため。launchd の KeepAlive で自動復旧するが、起動直後はフォールバックモードになる
6. **embedding フォーマット混在**: 新規 ingest は `{context} {user_text} {assistant_text}` で embedding を生成するが、`/backfill` は `{user_text} {assistant_text}` のみ。DB 内でフォーマットが混在する
7. **リランキングは検索を +200〜500ms 遅くする**: Cross-Encoder の推論コスト。10件の再スコアリングで発生
