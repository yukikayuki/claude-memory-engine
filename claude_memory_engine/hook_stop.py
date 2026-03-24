"""Stop hook: サーバー経由で保存（サーバー停止時は FTS5 のみで保存）"""

import json
import sys

from claude_memory_engine.ingest import local_ingest, server_ingest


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

    if not server_ingest(transcript_path, session_id, timeout=120):
        local_ingest(transcript_path, session_id)
