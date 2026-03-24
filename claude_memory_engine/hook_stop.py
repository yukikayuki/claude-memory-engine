"""Stop hook: サーバー経由で保存（サーバー停止時は FTS5 のみで保存）"""

import json
import sys
import urllib.request
import urllib.error

from claude_memory_engine.config import SERVER_URL


def _server_ingest(transcript_path: str, session_id: str) -> bool:
    """サーバーに保存を委譲する。成功なら True。"""
    try:
        body = json.dumps({"transcript_path": transcript_path, "session_id": session_id}).encode()
        req = urllib.request.Request(f"{SERVER_URL}/ingest", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read())
            print(f"server: saved {result.get('inserted', 0)} chunks", file=sys.stderr)
            return True
    except (urllib.error.URLError, ConnectionRefusedError, OSError):
        return False


def _local_ingest(transcript_path: str, session_id: str) -> None:
    """サーバーなし時のフォールバック: FTS5 のみで保存。"""
    from claude_memory_engine.chunker import parse_transcript
    from claude_memory_engine.storage import get_connection, get_last_line, init_db, save_chunks, update_last_line

    conn = get_connection()
    try:
        init_db(conn)
        last_line = get_last_line(conn, session_id)
        chunks, total_lines = parse_transcript(transcript_path, start_line=last_line)

        if not chunks:
            update_last_line(conn, session_id, total_lines)
            return

        inserted = save_chunks(conn, chunks)
        update_last_line(conn, session_id, total_lines)
        print(f"local: saved {inserted} chunks (FTS5 only)", file=sys.stderr)
    finally:
        conn.close()


def main() -> None:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return

    transcript_path = data.get("transcript_path")
    session_id = data.get("session_id")
    if not transcript_path or not session_id:
        return

    if not _server_ingest(transcript_path, session_id):
        _local_ingest(transcript_path, session_id)
