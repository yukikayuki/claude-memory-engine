"""ハイブリッド検索: FTS5 + ベクトル → RRF 統合 + 時間減衰"""

import sqlite3
import time
from dataclasses import dataclass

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


def search(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 5,
    half_life_days: int = 30,
    use_vector: bool = True,
    exclude_session_id: str | None = None,
    current_project: str | None = None,
) -> list[SearchResult]:
    """
    検索を実行する。

    use_vector=True かつ DB にベクトルデータがある場合、ベクトル検索を併用する。
    exclude_session_id を指定すると、そのセッションの結果を除外する。
    current_project を指定すると、同一プロジェクトの結果をブーストする。
    """
    scores: dict[int, float] = {}
    items: dict[int, dict] = {}

    # FTS5 キーワード検索
    fts_results = fts_search(conn, query, limit=20)
    for rank, row in enumerate(fts_results):
        if exclude_session_id and row["session_id"] == exclude_session_id:
            continue
        rid = row["id"]
        scores[rid] = scores.get(rid, 0.0) + _rrf_score(rank)
        items[rid] = row

    # ベクトル検索
    if use_vector and _has_embeddings(conn):
        from claude_memory_engine.embedder import embed_query
        query_vec = embed_query(query)
        vec_results = vector_search(conn, query_vec, limit=20)
        for rank, row in enumerate(vec_results):
            if exclude_session_id and row["session_id"] == exclude_session_id:
                continue
            rid = row["id"]
            scores[rid] = scores.get(rid, 0.0) + _rrf_score(rank)
            items[rid] = row

    # 時間減衰 × 重要度 × プロジェクトブーストを適用
    from claude_memory_engine.chunker import PINNED_IMPORTANCE
    from claude_memory_engine.config import PROJECT_BOOST

    final: list[tuple[int, float]] = []
    for rid, rrf in scores.items():
        row = items[rid]
        importance = row.get("importance", 1.0)
        # ピン留めされた記憶は時間減衰をスキップ
        decay = 1.0 if importance >= PINNED_IMPORTANCE else _time_decay(row["created_at"], half_life_days)
        project_boost = PROJECT_BOOST if current_project and row.get("project") == current_project else 1.0
        final.append((rid, rrf * decay * importance * project_boost))

    final.sort(key=lambda x: x[1], reverse=True)

    results = []
    for rid, score in final[:limit]:
        row = items[rid]
        results.append(SearchResult(
            id=rid,
            session_id=row["session_id"],
            project=row["project"] or "",
            user_text=row["user_text"],
            assistant_text=row["assistant_text"],
            timestamp=row["timestamp"],
            created_at=row["created_at"],
            score=score,
        ))

    return results
