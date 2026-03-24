"""chunker のユニットテスト"""

import json
import tempfile
from pathlib import Path

from claude_memory_engine.chunker import Chunk, parse_transcript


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
