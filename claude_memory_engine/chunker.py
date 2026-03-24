"""transcript.jsonl を Q&A ペアに分割する"""

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Chunk:
    user_text: str
    assistant_text: str
    timestamp: str
    session_id: str
    project: str
    importance: float = 1.0
    context: str = ""  # 前の Q&A の要約。embedding 生成時に使用


# ピン留め: ユーザーが明示的に記憶を要求 → 時間減衰に抗する高スコア
_PIN_PATTERNS = re.compile(
    r"覚えて|忘れないで|記憶して|メモして|remember\s+this",
    re.IGNORECASE,
)

# 重要度を上げるキーワード（ユーザーテキスト内）
_HIGH_IMPORTANCE_PATTERNS = re.compile(
    r"理由|なぜ|設計|方針|決定|ルール|規約|注意|重要|禁止",
)

# 低重要度と判定する短い応答パターン
_LOW_IMPORTANCE_PATTERNS = re.compile(
    r"^(はい|ok|yes|了解|わかりました|続けて|お願い|ありがとう|thx|thanks)$",
    re.IGNORECASE,
)

_CODE_BLOCK_RE = re.compile(r"```")


def _score_importance(user_text: str, assistant_text: str) -> float:
    """Q&Aペアの重要度をスコアリングする。ピン留め時は PINNED_IMPORTANCE を返す。"""
    from claude_memory_engine.config import PINNED_IMPORTANCE
    # ピン留め → 時間減衰に抗する高スコア
    if _PIN_PATTERNS.search(user_text):
        return PINNED_IMPORTANCE

    score = 1.0

    # ユーザー入力が短い雑談・相槌 → 低スコア
    user_stripped = user_text.strip()
    if len(user_stripped) < 10 and _LOW_IMPORTANCE_PATTERNS.match(user_stripped):
        return 0.3

    # 重要キーワードを含む → 加点
    if _HIGH_IMPORTANCE_PATTERNS.search(user_text):
        score += 0.5

    # ユーザー入力が長い（詳細な説明・指示）→ 加点
    if len(user_text) > 200:
        score += 0.3

    # アシスタント応答にコードブロックがある → 加点
    if _CODE_BLOCK_RE.search(assistant_text):
        score += 0.2

    return min(score, 2.0)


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
    prev_user_text: str = ""
    prev_assistant_text: str = ""

    # start_line > 0 の場合、それ以前の最後の Q&A をスキャンして context を引き継ぐ
    if start_line > 0:
        scan_pending: str | None = None
        for prev_line in lines[:start_line]:
            prev_line = prev_line.strip()
            if not prev_line:
                continue
            try:
                prev_event = json.loads(prev_line)
            except json.JSONDecodeError:
                continue
            prev_type = prev_event.get("type")
            if prev_type == "user":
                t = _extract_text(prev_event.get("message", {}).get("content"))
                if t:
                    scan_pending = t
            elif prev_type == "assistant" and scan_pending:
                t = _extract_text(prev_event.get("message", {}).get("content"))
                if t:
                    prev_user_text = scan_pending
                    prev_assistant_text = t
                    scan_pending = None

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
                # 前の Q&A を文脈として付与（embedding 精度向上用）
                context = f"Q: {prev_user_text[:100]} A: {prev_assistant_text[:100]}" if prev_user_text else ""
                chunks.append(Chunk(
                    user_text=pending_user_text,
                    assistant_text=text,
                    timestamp=pending_timestamp,
                    session_id=pending_session_id,
                    project=pending_project,
                    importance=_score_importance(pending_user_text, text),
                    context=context,
                ))
                prev_user_text = pending_user_text
                prev_assistant_text = text
                pending_user_text = None

    return chunks, total_lines
