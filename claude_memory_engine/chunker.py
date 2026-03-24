"""transcript.jsonl を Q&A ペアに分割する"""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Chunk:
    user_text: str
    assistant_text: str
    timestamp: str
    session_id: str
    project: str


def _extract_text(content) -> str | None:
    """メッセージの content から text ブロックのみ抽出する。thinking/tool_use/tool_result は除外。"""
    if isinstance(content, str):
        return content.strip() or None
    if isinstance(content, list):
        texts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                texts.append(block.get("text", ""))
        combined = " ".join(texts).strip()
        return combined or None
    return None


def parse_transcript(path: str | Path, start_line: int = 0) -> tuple[list[Chunk], int]:
    """
    transcript.jsonl を読み込み、Q&A ペアのリストを返す。

    Args:
        path: .jsonl ファイルパス
        start_line: この行番号以降のみ処理する（差分保存用）

    Returns:
        (chunks, total_lines): Q&A ペアのリストと処理した総行数
    """
    path = Path(path).expanduser()
    if not path.exists():
        return [], 0

    lines = path.read_text(encoding="utf-8").splitlines()
    total_lines = len(lines)

    chunks: list[Chunk] = []
    pending_user_text: str | None = None
    pending_timestamp: str = ""
    pending_session_id: str = ""
    pending_project: str = ""

    for line in lines[start_line:]:
        line = line.strip()
        if not line:
            continue

        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        event_type = event.get("type")

        if event_type == "user":
            message = event.get("message", {})
            text = _extract_text(message.get("content"))
            if text:
                pending_user_text = text
                pending_timestamp = event.get("timestamp", "")
                pending_session_id = event.get("sessionId", "")
                pending_project = event.get("cwd", "")

        elif event_type == "assistant" and pending_user_text:
            message = event.get("message", {})
            text = _extract_text(message.get("content"))
            if text:
                chunks.append(Chunk(
                    user_text=pending_user_text,
                    assistant_text=text,
                    timestamp=pending_timestamp,
                    session_id=pending_session_id,
                    project=pending_project,
                ))
                pending_user_text = None

    return chunks, total_lines
