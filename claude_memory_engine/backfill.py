"""既存データにembeddingをバックフィルする（サーバー経由）"""

import json
import urllib.request

from claude_memory_engine.config import SERVER_URL


def main():
    body = json.dumps({}).encode()
    req = urllib.request.Request(
        f"{SERVER_URL}/backfill",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        result = json.loads(resp.read())
        print(f"updated: {result.get('updated', 0)} records")


if __name__ == "__main__":
    main()
