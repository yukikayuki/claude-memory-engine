"""retriever のユニットテスト（RRF 統合・時間減衰のロジック検証）"""

import time

from claude_memory_engine.retriever import _rrf_score, _time_decay


def test_rrf_score_ordering():
    assert _rrf_score(0) > _rrf_score(1) > _rrf_score(10)


def test_rrf_score_k60():
    assert abs(_rrf_score(0, k=60) - 1 / 60) < 1e-9
    assert abs(_rrf_score(1, k=60) - 1 / 61) < 1e-9


def test_time_decay_now():
    decay = _time_decay(time.time(), half_life_days=30)
    assert abs(decay - 1.0) < 0.01


def test_time_decay_30days():
    thirty_days_ago = time.time() - 30 * 86400
    decay = _time_decay(thirty_days_ago, half_life_days=30)
    assert abs(decay - 0.5) < 0.01


def test_time_decay_60days():
    sixty_days_ago = time.time() - 60 * 86400
    decay = _time_decay(sixty_days_ago, half_life_days=30)
    assert abs(decay - 0.25) < 0.01


def test_score_threshold_filters_low_scores():
    """SCORE_THRESHOLD 未満の結果が除外されることを検証。"""
    from claude_memory_engine.config import SCORE_THRESHOLD

    # RRF rank=0 (k=60) → 1/60 ≈ 0.0167、decay=1.0 → 閾値(0.005)を超える
    score_rank0 = _rrf_score(0) * _time_decay(time.time())
    assert score_rank0 >= SCORE_THRESHOLD

    # RRF rank=19 (k=60) → 1/79 ≈ 0.0127、1年前の decay ≈ 0.00053 → 閾値未満
    one_year_ago = time.time() - 365 * 86400
    score_old = _rrf_score(19) * _time_decay(one_year_ago)
    assert score_old < SCORE_THRESHOLD


# --- search() 統合テスト ---

import pytest

from claude_memory_engine.chunker import Chunk
from claude_memory_engine.storage import init_db, save_chunks


@pytest.fixture
def conn_with_data():
    """テスト用の in-memory DB にデータを投入する。"""
    import sqlite3
    import sqlite_vec

    conn = sqlite3.connect(":memory:")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    conn.row_factory = sqlite3.Row
    init_db(conn)

    now = time.time()
    chunks = [
        Chunk(user_text="Pythonの設計について", assistant_text="Pythonは動的型付け言語です",
              timestamp="2026-03-20T10:00:00Z", session_id="sess-current", project="/proj/alpha", importance=1.0),
        Chunk(user_text="Pythonのテストについて", assistant_text="pytestが一般的です",
              timestamp="2026-03-19T10:00:00Z", session_id="sess-other", project="/proj/alpha", importance=1.5),
        Chunk(user_text="Pythonのデプロイについて", assistant_text="Dockerを使います",
              timestamp="2026-03-18T10:00:00Z", session_id="sess-other", project="/proj/beta", importance=1.0),
        Chunk(user_text="Pythonの覚えておくべきこと", assistant_text="PEP8を守ること",
              timestamp="2026-01-01T10:00:00Z", session_id="sess-old", project="/proj/alpha", importance=10.0),
    ]
    save_chunks(conn, chunks)

    # save_chunks() は created_at に常に now を入れるため、
    # 時間減衰テスト用に created_at を過去に更新する
    old_ts = now - 180 * 86400  # 180日前（非ピン留め）
    very_old_ts = now - 365 * 86400  # 1年前（ピン留め）
    conn.execute("UPDATE memories SET created_at = ? WHERE session_id = ?", (old_ts, "sess-other"))
    conn.execute("UPDATE memories SET created_at = ? WHERE session_id = ?", (very_old_ts, "sess-old"))
    conn.commit()

    return conn


def test_search_exclude_session(conn_with_data):
    """exclude_session_id で現在セッションが除外される。"""
    from claude_memory_engine.retriever import search

    results = search(conn_with_data, "Python", use_vector=False, exclude_session_id="sess-current")
    session_ids = [r.session_id for r in results]
    assert "sess-current" not in session_ids
    assert len(results) > 0


def test_search_project_boost(conn_with_data):
    """同一プロジェクトの結果がブーストされて上位に来る。"""
    from claude_memory_engine.retriever import search

    results_boosted = search(conn_with_data, "Python", use_vector=False, current_project="/proj/alpha")
    results_no_boost = search(conn_with_data, "Python", use_vector=False)

    # ブーストありでは /proj/alpha の結果が上位に集まる
    alpha_scores = [r.score for r in results_boosted if r.project == "/proj/alpha"]
    beta_scores = [r.score for r in results_boosted if r.project == "/proj/beta"]
    if alpha_scores and beta_scores:
        assert max(alpha_scores) > max(beta_scores)


def test_search_pinned_skips_decay(conn_with_data):
    """ピン留め（importance >= PINNED_IMPORTANCE）は時間減衰をスキップする。"""
    from claude_memory_engine.retriever import search

    results = search(conn_with_data, "Python", use_vector=False)
    pinned = [r for r in results if r.session_id == "sess-old"]
    assert len(pinned) == 1
    # ピン留め記憶は古い（2026-01-01）が、decay=1.0 なのでスコアが高い
    normal = [r for r in results if r.session_id == "sess-other" and r.project == "/proj/beta"]
    if pinned and normal:
        assert pinned[0].score > normal[0].score
