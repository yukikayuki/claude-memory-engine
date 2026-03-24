"""UserPromptSubmit hook: サーバー経由で検索・注入（サーバー停止時は FTS5 のみ）"""

import json
import sys
import urllib.request
import urllib.error
from datetime import datetime

from claude_memory_engine.config import SERVER_URL


def _format_results(results: list[dict]) -> str:
    if not results:
        return ""

    lines = [
        "<memory-context>",
        "以下は過去のセッションから自動取得した関連情報です。参考にしてください。",
        "",
    ]

    for r in results:
        try:
            ts = r.get("timestamp", "")
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            date_str = dt.strftime("%Y-%m-%d")
        except (ValueError, AttributeError):
            date_str = "不明"

        project = r.get("project", "")
        project_name = project.rstrip("/").split("/")[-1] if project else ""
        header = f"### {date_str}"
        if project_name:
            header += f" ({project_name})"
        lines.append(header)

        lines.append(f"**Q**: {r.get('user_text', '')[:200]}")
        lines.append(f"**A**: {r.get('assistant_text', '')[:200]}")
        lines.append("")

    lines.append("</memory-context>")
    return "\n".join(lines)


def _server_search(query: str) -> list[dict] | None:
    """サーバーに検索を委譲する。失敗なら None。"""
    try:
        body = json.dumps({"query": query, "limit": 5}).encode()
        req = urllib.request.Request(f"{SERVER_URL}/search", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
            return data.get("results", [])
    except (urllib.error.URLError, ConnectionRefusedError, OSError):
        return None


def _local_search(query: str) -> list[dict]:
    """サーバーなし時のフォールバック: FTS5 のみで検索。"""
    from claude_memory_engine.config import SCORE_THRESHOLD
    from claude_memory_engine.retriever import search
    from claude_memory_engine.storage import get_connection, init_db

    conn = get_connection()
    try:
        init_db(conn)
        results = search(conn, query, limit=5, use_vector=False)
        return [
            {
                "user_text": r.user_text,
                "assistant_text": r.assistant_text,
                "timestamp": r.timestamp,
                "project": r.project,
            }
            for r in results
            if r.score >= SCORE_THRESHOLD
        ]
    finally:
        conn.close()


def main() -> None:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return

    prompt = data.get("prompt", "")
    if not prompt or len(prompt) < 5:
        return

    results = _server_search(prompt)
    if results is None:
        results = _local_search(prompt)

    output = _format_results(results)
    if output:
        print(output)


if __name__ == "__main__":
    main()
