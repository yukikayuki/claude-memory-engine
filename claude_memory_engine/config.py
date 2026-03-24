"""共通設定"""

PORT = 7432
SERVER_URL = f"http://127.0.0.1:{PORT}"

# 検索結果のスコア閾値。これ未満の結果はプロンプトに注入しない。
# RRF(rank=0) ≈ 0.0167、時間減衰1.0 の場合 → 単一ソースで1位のスコア ≈ 0.0167
# 両ソース（FTS5+vector）で1位 → ≈ 0.0333
# 閾値 0.005 は片方のソースで上位10位程度に入る結果まで許容する。
SCORE_THRESHOLD = 0.005

# 同一プロジェクトの記憶に掛けるブースト係数。
# 1.5 = 同一プロジェクトの結果を 50% 優先する。
PROJECT_BOOST = 1.5

# ピン留めされた記憶のスコア。この値以上の importance は時間減衰をスキップする。
PINNED_IMPORTANCE = 10.0

# リランキング: Cross-Encoder で上位候補を再スコアリングする。
# デフォルト False。サーバー起動時に True にする（テスト・CLI でモデルロードを防ぐ）。
RERANK_ENABLED = False
RERANK_MODEL = "hotchpotch/japanese-reranker-cross-encoder-small-v1"
RERANK_TOP_N = 10  # RRF 後の上位 N 件をリランキング対象にする
