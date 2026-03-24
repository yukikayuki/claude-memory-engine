"""SQLite + FTS5 + sqlite-vec によるデータ永続化"""

import hashlib
import sqlite3
import time
from pathlib import Path

import numpy as np
import sqlite_vec

from claude_memory_engine.chunker import Chunk

DB_DIR = Path.home() / ".claude" / "memory-engine" / "data"
DB_PATH = DB_DIR / "memory.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id     TEXT NOT NULL,
    project        TEXT,
    user_text      TEXT NOT NULL,
    assistant_text TEXT NOT NULL,
    chunk_hash     TEXT NOT NULL UNIQUE,
    timestamp      TEXT NOT NULL,
    created_at     REAL NOT NULL,
    importance     REAL NOT NULL DEFAULT 1.0,
    embedding      BLOB
);

CREATE INDEX IF NOT EXISTS idx_memories_session ON memories(session_id);
CREATE INDEX IF NOT EXISTS idx_memories_hash ON memories(chunk_hash);

CREATE TABLE IF NOT EXISTS processed_sessions (
    session_id     TEXT PRIMARY KEY,
    last_line      INTEGER NOT NULL DEFAULT 0
);
"""

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    user_text,
    assistant_text,
    content=memories,
    content_rowid=id,
    tokenize='trigram'
);
"""

_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, user_text, assistant_text)
    VALUES (new.id, new.user_text, new.assistant_text);
END;

CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, user_text, assistant_text)
    VALUES ('delete', old.id, old.user_text, old.assistant_text);
END;

CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, user_text, assistant_text)
    VALUES ('delete', old.id, old.user_text, old.assistant_text);
    INSERT INTO memories_fts(rowid, user_text, assistant_text)
    VALUES (new.id, new.user_text, new.assistant_text);
END;
"""


def _chunk_hash(session_id: str, user_text: str) -> str:
    return hashlib.sha256(f"{session_id}:{user_text}".encode()).hexdigest()


def vec_to_blob(vec: np.ndarray) -> bytes:
    """numpy 配列を sqlite-vec が読める float32 バイナリに変換する。"""
    return vec.astype(np.float32).tobytes()


def blob_to_vec(blob: bytes) -> np.ndarray:
    """float32 バイナリを numpy 配列に復元する。"""
    return np.frombuffer(blob, dtype=np.float32)


def get_connection() -> sqlite3.Connection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    conn.executescript(_FTS_SCHEMA)
    conn.executescript(_TRIGGERS)
    # マイグレーション: 既存DBに importance カラムがなければ追加
    columns = [row[1] for row in conn.execute("PRAGMA table_info(memories)").fetchall()]
    if "importance" not in columns:
        conn.execute("ALTER TABLE memories ADD COLUMN importance REAL NOT NULL DEFAULT 1.0")
    conn.commit()


def get_last_line(conn: sqlite3.Connection, session_id: str) -> int:
    row = conn.execute(
        "SELECT last_line FROM processed_sessions WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return row["last_line"] if row else 0


def update_last_line(conn: sqlite3.Connection, session_id: str, last_line: int) -> None:
    conn.execute(
        """INSERT INTO processed_sessions (session_id, last_line)
           VALUES (?, ?)
           ON CONFLICT(session_id) DO UPDATE SET last_line = excluded.last_line""",
        (session_id, last_line),
    )
    conn.commit()


def save_chunks(
    conn: sqlite3.Connection,
    chunks: list[Chunk],
    embeddings: np.ndarray | None = None,
) -> int:
    """チャンクを DB に保存する。重複はスキップ。挿入件数を返す。"""
    inserted = 0
    now = time.time()

    for i, chunk in enumerate(chunks):
        h = _chunk_hash(chunk.session_id, chunk.user_text)
        emb_blob = vec_to_blob(embeddings[i]) if embeddings is not None else None
        try:
            conn.execute(
                """INSERT INTO memories
                   (session_id, project, user_text, assistant_text, chunk_hash, timestamp, created_at, importance, embedding)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    chunk.session_id,
                    chunk.project,
                    chunk.user_text,
                    chunk.assistant_text,
                    h,
                    chunk.timestamp,
                    now,
                    chunk.importance,
                    emb_blob,
                ),
            )
            inserted += 1
        except sqlite3.IntegrityError:
            pass

    conn.commit()
    return inserted


def fts_search(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[dict]:
    """FTS5 trigram キーワード検索。"""
    try:
        rows = conn.execute(
            """SELECT m.id, m.session_id, m.project, m.user_text, m.assistant_text,
                      m.timestamp, m.created_at, m.importance, rank AS score
               FROM memories_fts
               JOIN memories m ON memories_fts.rowid = m.id
               WHERE memories_fts MATCH ?
               ORDER BY rank
               LIMIT ?""",
            (query, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        return []


def vector_search(
    conn: sqlite3.Connection, query_vec: np.ndarray, limit: int = 20
) -> list[dict]:
    """sqlite-vec によるコサイン距離検索。"""
    blob = vec_to_blob(query_vec)
    rows = conn.execute(
        """SELECT id, session_id, project, user_text, assistant_text,
                  timestamp, created_at, importance,
                  vec_distance_cosine(embedding, ?) AS distance
           FROM memories
           WHERE embedding IS NOT NULL
           ORDER BY distance ASC
           LIMIT ?""",
        (blob, limit),
    ).fetchall()
    return [dict(r) for r in rows]
