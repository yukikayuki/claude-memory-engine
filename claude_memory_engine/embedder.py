"""Ruri v3-310m によるテキストベクトル化"""

import numpy as np
from sentence_transformers import SentenceTransformer

MODEL_NAME = "cl-nagoya/ruri-v3-310m"
MAX_CHARS = 512

_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def embed_documents(texts: list[str]) -> np.ndarray:
    """ドキュメント保存用: 「文章: 」プレフィックス付きでエンコードする。"""
    model = _get_model()
    prefixed = [f"文章: {t[:MAX_CHARS]}" for t in texts]
    return model.encode(prefixed, normalize_embeddings=True, batch_size=8)


def embed_query(query: str) -> np.ndarray:
    """検索クエリ用: 「クエリ: 」プレフィックス付きでエンコードする。"""
    model = _get_model()
    return model.encode(f"クエリ: {query[:MAX_CHARS]}", normalize_embeddings=True)
