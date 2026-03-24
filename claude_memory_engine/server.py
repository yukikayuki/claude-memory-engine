"""memory-engine サーバー: モデルを常駐させ、HTTP で保存・検索を受け付ける"""

import json
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler

from claude_memory_engine.chunker import parse_transcript
from claude_memory_engine.config import PORT, SCORE_THRESHOLD
from claude_memory_engine.embedder import embed_documents, embed_query
from claude_memory_engine.retriever import search
from claude_memory_engine.storage import (
    get_connection,
    get_last_line,
    init_db,
    save_chunks,
    update_last_line,
    vec_to_blob,
)

_conn = None


def _get_conn():
    """サーバー全体で1つの接続を再利用する。"""
    global _conn
    if _conn is None:
        _conn = get_connection()
        init_db(_conn)
    return _conn


class MemoryHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(format % args, file=sys.stderr)

    def _read_body(self) -> dict | None:
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        if not body:
            return {}
        try:
            return json.loads(body)
        except (json.JSONDecodeError, ValueError):
            return None

    def _respond(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path == "/ingest":
            self._handle_ingest()
        elif self.path == "/search":
            self._handle_search()
        elif self.path == "/backfill":
            self._handle_backfill()
        else:
            self._respond(404, {"error": "not found"})

    def do_GET(self):
        if self.path == "/health":
            self._respond(200, {"status": "ok"})
        else:
            self._respond(404, {"error": "not found"})

    def _handle_ingest(self):
        data = self._read_body()
        if data is None:
            self._respond(400, {"error": "invalid JSON"})
            return

        transcript_path = data.get("transcript_path")
        session_id = data.get("session_id")
        if not transcript_path or not session_id:
            self._respond(400, {"error": "transcript_path and session_id required"})
            return

        conn = _get_conn()
        last_line = get_last_line(conn, session_id)
        chunks, total_lines = parse_transcript(transcript_path, start_line=last_line)

        if not chunks:
            update_last_line(conn, session_id, total_lines)
            self._respond(200, {"inserted": 0, "chunks": 0})
            return

        # ingest は {context} {user_text} {assistant_text} で embedding 生成。
        # /backfill は {user_text} {assistant_text} のみ（context 未保存のため）。
        # DB 内で embedding フォーマットが混在する点に注意。
        texts = [f"{c.context} {c.user_text} {c.assistant_text}".strip() for c in chunks]
        embeddings = embed_documents(texts)

        inserted = save_chunks(conn, chunks, embeddings)
        update_last_line(conn, session_id, total_lines)

        self._respond(200, {"inserted": inserted, "chunks": len(chunks)})

    def _handle_search(self):
        data = self._read_body()
        if data is None:
            self._respond(400, {"error": "invalid JSON"})
            return

        query = data.get("query", "")
        limit = data.get("limit", 5)
        if not query:
            self._respond(400, {"error": "query required"})
            return

        conn = _get_conn()
        try:
            min_score = float(data.get("min_score", SCORE_THRESHOLD))
        except (TypeError, ValueError):
            self._respond(400, {"error": "min_score must be a number"})
            return
        exclude_session = data.get("exclude_session_id")
        current_project = data.get("current_project")
        results = search(conn, query, limit=limit, exclude_session_id=exclude_session, current_project=current_project)

        self._respond(200, {
            "results": [
                {
                    "user_text": r.user_text,
                    "assistant_text": r.assistant_text,
                    "timestamp": r.timestamp,
                    "project": r.project,
                    "score": r.score,
                }
                for r in results
                if r.score >= min_score
            ]
        })

    def _handle_backfill(self):
        """embeddingがないレコードにembeddingを付与する。"""
        conn = _get_conn()
        batch_size = 32
        updated = 0

        while True:
            rows = conn.execute(
                "SELECT id, user_text, assistant_text FROM memories WHERE embedding IS NULL LIMIT ?",
                (batch_size,),
            ).fetchall()

            if not rows:
                break

            texts = [f"{r['user_text']} {r['assistant_text']}" for r in rows]
            embeddings = embed_documents(texts)
            conn.executemany(
                "UPDATE memories SET embedding = ? WHERE id = ?",
                [(vec_to_blob(embeddings[j]), row["id"]) for j, row in enumerate(rows)],
            )
            conn.commit()
            updated += len(rows)

        self._respond(200, {"updated": updated})


def main():
    print(f"memory-engine server starting on port {PORT}...", file=sys.stderr)

    print("loading embedding model...", file=sys.stderr)
    embed_query("warmup")
    print("embedding model loaded.", file=sys.stderr)

    import claude_memory_engine.config as _config
    _config.RERANK_ENABLED = True
    print("loading reranker model...", file=sys.stderr)
    try:
        from claude_memory_engine.reranker import rerank
        rerank("warmup", ["warmup"], top_n=1)
        print("reranker model loaded.", file=sys.stderr)
    except Exception as e:
        _config.RERANK_ENABLED = False
        print(f"warning: failed to load reranker: {e}", file=sys.stderr)
        print("continuing without reranking.", file=sys.stderr)

    _get_conn()
    print("database ready.", file=sys.stderr)

    server = HTTPServer(("127.0.0.1", PORT), MemoryHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    if _conn:
        _conn.close()
    print("server stopped.", file=sys.stderr)
