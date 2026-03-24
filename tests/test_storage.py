"""storage のユニットテスト"""

import sqlite3
import time

import numpy as np

from claude_memory_engine.chunker import Chunk
from claude_memory_engine.storage import (
    fts_search,
    get_last_line,
    init_db,
    save_chunks,
    update_last_line,
    vec_to_blob,
    vector_search,
)


def _in_memory_conn() -> sqlite3.Connection:
    """テスト用のインメモリ DB を返す。"""
    import sqlite_vec

    conn = sqlite3.connect(":memory:")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    conn.row_factory = sqlite3.Row
    return conn


def _make_chunk(user_text: str, assistant_text: str, session_id: str = "s1") -> Chunk:
    return Chunk(
        user_text=user_text,
        assistant_text=assistant_text,
        timestamp="2026-03-20T10:00:00Z",
        session_id=session_id,
        project="/project",
    )


def test_init_and_save():
    conn = _in_memory_conn()
    init_db(conn)

    chunks = [_make_chunk("質問1", "回答1")]
    dim = 16
    embeddings = np.random.randn(1, dim).astype(np.float32)

    inserted = save_chunks(conn, chunks, embeddings)
    assert inserted == 1

    row = conn.execute("SELECT count(*) as cnt FROM memories").fetchone()
    assert row["cnt"] == 1


def test_duplicate_skip():
    conn = _in_memory_conn()
    init_db(conn)

    chunks = [_make_chunk("同じ質問", "回答A")]
    dim = 16
    emb = np.random.randn(1, dim).astype(np.float32)

    assert save_chunks(conn, chunks, emb) == 1
    assert save_chunks(conn, chunks, emb) == 0

    row = conn.execute("SELECT count(*) as cnt FROM memories").fetchone()
    assert row["cnt"] == 1


def test_fts_search():
    conn = _in_memory_conn()
    init_db(conn)

    chunks = [
        _make_chunk("GraphQLのPermission設定方法", "permissionディレクティブを追加します"),
        _make_chunk("Pythonのリスト操作", "appendメソッドを使います"),
    ]
    save_chunks(conn, chunks)

    results = fts_search(conn, "Permission")
    assert len(results) >= 1
    assert "Permission" in results[0]["user_text"]


def test_vector_search():
    conn = _in_memory_conn()
    init_db(conn)

    dim = 16
    chunks = [
        _make_chunk("ベクトル検索テスト", "これはテスト用回答です"),
    ]
    emb = np.array([[1.0] + [0.0] * (dim - 1)], dtype=np.float32)
    save_chunks(conn, chunks, emb)

    query_vec = np.array([1.0] + [0.0] * (dim - 1), dtype=np.float32)
    results = vector_search(conn, query_vec, limit=5)
    assert len(results) == 1
    assert results[0]["distance"] < 0.01


def test_processed_sessions():
    conn = _in_memory_conn()
    init_db(conn)

    assert get_last_line(conn, "sess1") == 0
    update_last_line(conn, "sess1", 42)
    assert get_last_line(conn, "sess1") == 42
    update_last_line(conn, "sess1", 100)
    assert get_last_line(conn, "sess1") == 100
