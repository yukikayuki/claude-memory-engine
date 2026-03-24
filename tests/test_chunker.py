"""chunker のユニットテスト"""

import json
import tempfile
from pathlib import Path

from claude_memory_engine.chunker import Chunk, _score_importance, parse_transcript
from claude_memory_engine.config import PINNED_IMPORTANCE


def _write_jsonl(lines: list[dict]) -> Path:
    f = tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False)
    for line in lines:
        f.write(json.dumps(line) + "\n")
    f.close()
    return Path(f.name)


def test_basic_qa_pair():
    path = _write_jsonl([
        {
            "type": "user",
            "message": {"role": "user", "content": "Pythonでhello worldを書いて"},
            "sessionId": "sess1",
            "cwd": "/home/user/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "print('Hello, World!')"},
                ],
            },
        },
    ])
    chunks, total = parse_transcript(path)
    assert len(chunks) == 1
    assert chunks[0].user_text == "Pythonでhello worldを書いて"
    assert chunks[0].assistant_text == "print('Hello, World!')"
    assert chunks[0].session_id == "sess1"
    assert total == 2


def test_skip_tool_use_only():
    path = _write_jsonl([
        {
            "type": "user",
            "message": {"role": "user", "content": "ファイルを読んで"},
            "sessionId": "sess2",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "name": "Read", "input": {"path": "/a.txt"}},
                ],
            },
        },
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "content": "file contents"}],
            },
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "ファイルの中身は以下の通りです"},
                ],
            },
        },
    ])
    chunks, total = parse_transcript(path)
    assert len(chunks) == 1
    assert chunks[0].user_text == "ファイルを読んで"
    assert "ファイルの中身" in chunks[0].assistant_text


def test_skip_thinking_only():
    path = _write_jsonl([
        {
            "type": "user",
            "message": {"role": "user", "content": "考えて"},
            "sessionId": "sess3",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "内部思考..."},
                ],
            },
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "更に考える..."},
                    {"type": "text", "text": "結論はこうです"},
                ],
            },
        },
    ])
    chunks, total = parse_transcript(path)
    assert len(chunks) == 1
    assert chunks[0].assistant_text == "結論はこうです"


def test_start_line_offset():
    path = _write_jsonl([
        {
            "type": "user",
            "message": {"role": "user", "content": "最初の質問"},
            "sessionId": "sess4",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "最初の回答"}],
            },
        },
        {
            "type": "user",
            "message": {"role": "user", "content": "2番目の質問"},
            "sessionId": "sess4",
            "cwd": "/project",
            "timestamp": "2026-03-20T11:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "2番目の回答"}],
            },
        },
    ])
    chunks, total = parse_transcript(path, start_line=2)
    assert len(chunks) == 1
    assert chunks[0].user_text == "2番目の質問"
    assert total == 4


def test_start_line_offset_inherits_context():
    """start_line > 0 でも前方スキャンで直前の Q&A が context に入る。"""
    path = _write_jsonl([
        {
            "type": "user",
            "message": {"role": "user", "content": "最初の質問"},
            "sessionId": "sess-ctx-offset",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "最初の回答"}],
            },
        },
        {
            "type": "user",
            "message": {"role": "user", "content": "2番目の質問"},
            "sessionId": "sess-ctx-offset",
            "cwd": "/project",
            "timestamp": "2026-03-20T11:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "2番目の回答"}],
            },
        },
    ])
    chunks, _ = parse_transcript(path, start_line=2)
    assert len(chunks) == 1
    assert chunks[0].user_text == "2番目の質問"
    # 前方スキャンで1番目の Q&A が context に入っている
    assert "最初の質問" in chunks[0].context
    assert "最初の回答" in chunks[0].context


def test_skip_progress_and_snapshot():
    path = _write_jsonl([
        {"type": "file-history-snapshot", "snapshot": {}},
        {"type": "progress", "data": {}},
        {
            "type": "user",
            "message": {"role": "user", "content": "質問"},
            "sessionId": "sess5",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "回答"}],
            },
        },
    ])
    chunks, total = parse_transcript(path)
    assert len(chunks) == 1
    assert total == 4


def test_empty_file():
    path = _write_jsonl([])
    chunks, total = parse_transcript(path)
    assert len(chunks) == 0
    assert total == 0


def test_importance_low_for_short_ack():
    """短い相槌は低スコア。"""
    assert _score_importance("ok", "了解しました") == 0.3
    assert _score_importance("はい", "続けます") == 0.3
    assert _score_importance("thanks", "どういたしまして") == 0.3


def test_importance_high_for_keywords():
    """重要キーワードを含む質問は高スコア。"""
    score = _score_importance("この設計の理由を教えて", "理由は...")
    assert score >= 1.5


def test_importance_high_for_long_input():
    """長い入力は加点される。"""
    long_text = "a" * 201
    score = _score_importance(long_text, "回答")
    assert score >= 1.3


def test_importance_code_block_boost():
    """コードブロックを含む応答は加点される。"""
    score = _score_importance("関数を書いて", "```python\ndef foo(): pass\n```")
    assert score >= 1.2


def test_importance_default_is_1():
    """通常の質問はデフォルト1.0。"""
    score = _score_importance("ファイルを読んで", "ファイルの中身は以下です")
    assert score == 1.0


def test_importance_pinned():
    """ピン留めキーワードで最大スコア。"""
    assert _score_importance("これを覚えて", "了解しました") == PINNED_IMPORTANCE
    assert _score_importance("忘れないでください", "メモしました") == PINNED_IMPORTANCE
    assert _score_importance("remember this", "OK") == PINNED_IMPORTANCE


def test_context_from_previous_qa():
    """2番目以降のチャンクに前の Q&A が context として付与される。"""
    path = _write_jsonl([
        {
            "type": "user",
            "message": {"role": "user", "content": "Rustについて教えて"},
            "sessionId": "sess-ctx",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "Rustはメモリ安全な言語です"}],
            },
        },
        {
            "type": "user",
            "message": {"role": "user", "content": "その方法で進めて"},
            "sessionId": "sess-ctx",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:01:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "了解しました"}],
            },
        },
    ])
    chunks, _ = parse_transcript(path)
    assert len(chunks) == 2
    # 1番目のチャンクは context なし
    assert chunks[0].context == ""
    # 2番目のチャンクに前の Q&A が context として入る
    assert "Rustについて教えて" in chunks[1].context
    assert "メモリ安全な言語" in chunks[1].context


def test_context_empty_for_first_chunk():
    """最初のチャンクの context は空。"""
    path = _write_jsonl([
        {
            "type": "user",
            "message": {"role": "user", "content": "質問です"},
            "sessionId": "sess-first",
            "cwd": "/project",
            "timestamp": "2026-03-20T10:00:00Z",
        },
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "回答です"}],
            },
        },
    ])
    chunks, _ = parse_transcript(path)
    assert len(chunks) == 1
    assert chunks[0].context == ""


def test_pinned_survives_time_decay():
    """ピン留めされた記憶は時間減衰がスキップされ、常にSCORE_THRESHOLDを超える。"""
    from claude_memory_engine.config import SCORE_THRESHOLD
    from claude_memory_engine.retriever import _rrf_score

    # ピン留めは decay=1.0。FTS5のみ rank=0 の最小ケース。
    score = _rrf_score(0) * 1.0 * PINNED_IMPORTANCE
    assert score >= SCORE_THRESHOLD
