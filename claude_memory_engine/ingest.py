"""共通 ingest ロジック（hook_stop / hook_prompt 共用）"""

import json
import sys
import urllib.request
import urllib.error

from claude_memory_engine.config import SERVER_URL


def server_ingest(transcript_path: str, session_id: str, timeout: int = 120) -> bool:
    """サーバー経由で差分 ingest。成功なら True。"""
    try:
        body = json.dumps({"transcript_path": transcript_path, "session_id": session_id}).encode()
        req = urllib.request.Request(f"{SERVER_URL}/ingest", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            result = json.loads(resp.read())
            inserted = result.get("inserted", 0)
            if inserted:
                print(f"ingest: saved {inserted} chunks", file=sys.stderr)
            return True
    except (urllib.error.URLError, ConnectionRefusedError, OSError):
        return False


def local_ingest(transcript_path: str, session_id: str, conn=None) -> None:
    """サーバーなし時のフォールバック: FTS5 のみで差分 ingest。

    conn を渡すと接続を再利用する（呼び出し側で close すること）。
    """
    from claude_memory_engine.chunker import parse_transcript
    from claude_memory_engine.storage import get_connection, get_last_line, init_db, save_chunks, update_last_line

    own_conn = conn is None
    if own_conn:
        conn = get_connection()
    try:
        init_db(conn)
        last_line = get_last_line(conn, session_id)
        chunks, total_lines = parse_transcript(transcript_path, start_line=last_line)
        if chunks:
            inserted = save_chunks(conn, chunks)
            print(f"ingest: saved {inserted} chunks (FTS5 only)", file=sys.stderr)
        update_last_line(conn, session_id, total_lines)
    finally:
        if own_conn:
            conn.close()
