"""手動検索 CLI（Skill 用）"""

import json
import sys
from datetime import datetime

from claude_memory_engine.retriever import search
from claude_memory_engine.storage import get_connection, init_db


def main() -> None:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw)
        query = data.get("query", "")
    except (json.JSONDecodeError, ValueError):
        query = ""

    if not query:
        print("検索クエリが指定されていません。", file=sys.stderr)
        sys.exit(1)

    conn = get_connection()
    init_db(conn)

    results = search(conn, query, limit=5)
    conn.close()

    if not results:
        print("関連する記憶は見つかりませんでした。")
        return

    for i, r in enumerate(results, 1):
        try:
            dt = datetime.fromisoformat(r.timestamp.replace("Z", "+00:00"))
            date_str = dt.strftime("%Y-%m-%d %H:%M")
        except (ValueError, AttributeError):
            date_str = "不明"

        project_name = r.project.rstrip("/").split("/")[-1] if r.project else ""
        print(f"## {i}. {date_str} (score: {r.score:.4f})")
        if project_name:
            print(f"プロジェクト: {project_name}")
        print(f"**Q**: {r.user_text[:300]}")
        print(f"**A**: {r.assistant_text[:500]}")
        print()


if __name__ == "__main__":
    main()
