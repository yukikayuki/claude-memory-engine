"""ハイブリッド検索: FTS5 + ベクトル → RRF 統合 + 時間減衰"""

import sqlite3
import sys
import time
from dataclasses import dataclass

import claude_memory_engine.config as _config
from claude_memory_engine.storage import fts_search, vector_search


@dataclass
class SearchResult:
    id: int
    session_id: str
    project: str
    user_text: str
    assistant_text: str
    timestamp: str
    created_at: float
    score: float


def _rrf_score(rank: int, k: int = 60) -> float:
    """Reciprocal Rank Fusion スコア。rank は 0 始まり。"""
    return 1.0 / (k + rank)


def _time_decay(created_at: float, half_life_days: int = 30) -> float:
    """時間減衰係数。半減期 30 日。"""
    elapsed = time.time() - created_at
    half_life_seconds = half_life_days * 86400
    return 0.5 ** (elapsed / half_life_seconds)


def _has_embeddings(conn: sqlite3.Connection) -> bool:
    """DB にベクトル埋め込みデータが存在するか。"""
    row = conn.execute(
        "SELECT 1 FROM memories WHERE embedding IS NOT NULL LIMIT 1"
    ).fetchone()
    return row is not None


def _build_result(rid: int, row: dict, score: float) -> SearchResult:
    return SearchResult(
        id=rid,
        session_id=row["session_id"],
        project=row["project"] or "",
        user_text=row["user_text"],
        assistant_text=row["assistant_text"],
        timestamp=row["timestamp"],
        created_at=row["created_at"],
        score=score,
    )


def search(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 5,
    half_life_days: int = 30,
    use_vector: bool = True,
    exclude_session_id: str | None = None,
    current_project: str | None = None,
    use_rerank: bool | None = None,
) -> list[SearchResult]:
    """
    検索を実行する。

    use_vector=True かつ DB にベクトルデータがある場合、ベクトル検索を併用する。
    exclude_session_id を指定すると、そのセッションの結果を除外する。
    current_project を指定すると、同一プロジェクトの結果をブーストする。
    use_rerank=None で config.RERANK_ENABLED を参照。False で明示的に無効化。
    """
    if use_rerank is None:
        use_rerank = _config.RERANK_ENABLED

    scores: dict[int, float] = {}
    items: dict[int, dict] = {}

    def _accumulate(results: list[dict]) -> None:
        rank = 0
        for row in results:
            if exclude_session_id and row["session_id"] == exclude_session_id:
                continue
            rid = row["id"]
            scores[rid] = scores.get(rid, 0.0) + _rrf_score(rank)
            items[rid] = row
            rank += 1

    # FTS5 キーワード検索
    _accumulate(fts_search(conn, query, limit=20))

    # ベクトル検索
    if use_vector and _has_embeddings(conn):
        from claude_memory_engine.embedder import embed_query
        query_vec = embed_query(query)
        _accumulate(vector_search(conn, query_vec, limit=20))

    # 時間減衰 × 重要度 × プロジェクトブーストを適用
    final: list[tuple[int, float]] = []
    for rid, rrf in scores.items():
        row = items[rid]
        importance = row.get("importance", 1.0)
        decay = 1.0 if importance >= _config.PINNED_IMPORTANCE else _time_decay(row["created_at"], half_life_days)
        project_boost = _config.PROJECT_BOOST if current_project and row.get("project") == current_project else 1.0
        final.append((rid, rrf * decay * importance * project_boost))

    final.sort(key=lambda x: x[1], reverse=True)

    # リランキング: 上位候補を Cross-Encoder で並び替え（スコアは RRF のものを保持）
    if use_rerank and len(final) > 1:
        try:
            rerank_candidates = final[:_config.RERANK_TOP_N]
            documents = [f"{items[rid]['user_text']} {items[rid]['assistant_text']}" for rid, _ in rerank_candidates]

            from claude_memory_engine.reranker import rerank
            reranked = rerank(query, documents, top_n=limit)
            results = []
            for idx, _ in reranked:
                rid, rrf_score = rerank_candidates[idx]
                results.append(_build_result(rid, items[rid], rrf_score))
            return results
        except Exception as e:
            print(f"reranking failed, falling back to RRF: {e}", file=sys.stderr)

    return [_build_result(rid, items[rid], score) for rid, score in final[:limit]]
