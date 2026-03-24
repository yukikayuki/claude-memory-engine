"""Cross-Encoder によるリランキング"""

from __future__ import annotations

from typing import TYPE_CHECKING

from claude_memory_engine.config import RERANK_MODEL

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder

_model: CrossEncoder | None = None


def _get_model() -> CrossEncoder:
    global _model
    if _model is None:
        from sentence_transformers import CrossEncoder
        _model = CrossEncoder(RERANK_MODEL)
    return _model


def rerank(query: str, documents: list[str], top_n: int = 5) -> list[tuple[int, float]]:
    """query と documents のペアを Cross-Encoder でスコアリングし、上位 top_n のインデックスとスコアを返す。"""
    if not documents:
        return []
    model = _get_model()
    pairs = [[query, doc] for doc in documents]
    scores = model.predict(pairs)
    ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
    return ranked[:top_n]
