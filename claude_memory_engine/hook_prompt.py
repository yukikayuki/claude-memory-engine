"""UserPromptSubmit hook: セッション途中の差分ingest + 検索・注入"""

import glob
import json
import sys
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path

from claude_memory_engine.config import SERVER_URL
from claude_memory_engine.ingest import local_ingest, server_ingest


def _find_transcript(session_id: str) -> str | None:
    """session_id から transcript のパスを探す。"""
    pattern = str(Path.home() / ".claude" / "projects" / "*" / f"{session_id}.jsonl")
    matches = glob.glob(pattern)
    return matches[0] if matches else None


def _format_results(results: list[dict]) -> str:
    if not results:
        return ""

    # プロジェクト名を集計
    projects = set()
    for r in results:
        p = r.get("project", "")
        if p:
            projects.add(p.rstrip("/").split("/")[-1])
    project_summary = "、".join(sorted(projects)) if projects else ""
    summary = f"過去の記憶から {len(results)} 件を参照中"
    if project_summary:
        summary += f"（{project_summary}）"

    lines = [
        "<memory-context>",
        summary,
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


def _server_search(query: str, exclude_session_id: str | None = None, current_project: str | None = None) -> list[dict] | None:
    """サーバーに検索を委譲する。失敗なら None。"""
    try:
        payload = {"query": query, "limit": 5}
        if exclude_session_id:
            payload["exclude_session_id"] = exclude_session_id
        if current_project:
            payload["current_project"] = current_project
        body = json.dumps(payload).encode()
        req = urllib.request.Request(f"{SERVER_URL}/search", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
            return data.get("results", [])
    except (urllib.error.URLError, ConnectionRefusedError, OSError):
        return None


def _local_search(query: str, conn=None, exclude_session_id: str | None = None, current_project: str | None = None) -> list[dict]:
    """サーバーなし時のフォールバック: FTS5 のみで検索。"""
    from claude_memory_engine.config import SCORE_THRESHOLD
    from claude_memory_engine.retriever import search
    from claude_memory_engine.storage import get_connection, init_db

    own_conn = conn is None
    if own_conn:
        conn = get_connection()
    try:
        init_db(conn)
        results = search(conn, query, limit=5, use_vector=False, exclude_session_id=exclude_session_id, current_project=current_project, use_rerank=False)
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
        if own_conn:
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

    # セッション途中の差分 ingest
    session_id = data.get("session_id")
    current_project = data.get("cwd")
    transcript_path = data.get("transcript_path") or (_find_transcript(session_id) if session_id else None)

    if transcript_path and session_id:
        if not server_ingest(transcript_path, session_id, timeout=10):
            # フォールバック: DB接続を ingest と search で共有
            from claude_memory_engine.storage import get_connection

            conn = get_connection()
            try:
                local_ingest(transcript_path, session_id, conn=conn)
                results = _local_search(prompt, conn=conn, exclude_session_id=session_id, current_project=current_project)
            finally:
                conn.close()
            output = _format_results(results)
            if output:
                print(output)
            return

    # サーバー経由の検索
    results = _server_search(prompt, exclude_session_id=session_id, current_project=current_project)
    if results is None:
        results = _local_search(prompt, exclude_session_id=session_id, current_project=current_project)

    output = _format_results(results)
    if output:
        print(output)


if __name__ == "__main__":
    main()
