"""retriever のユニットテスト（RRF 統合・時間減衰のロジック検証）"""

import time

from claude_memory_engine.retriever import _rrf_score, _time_decay


def test_rrf_score_ordering():
    assert _rrf_score(0) > _rrf_score(1) > _rrf_score(10)


def test_rrf_score_k60():
    assert abs(_rrf_score(0, k=60) - 1 / 60) < 1e-9
    assert abs(_rrf_score(1, k=60) - 1 / 61) < 1e-9


def test_time_decay_now():
    decay = _time_decay(time.time(), half_life_days=30)
    assert abs(decay - 1.0) < 0.01


def test_time_decay_30days():
    thirty_days_ago = time.time() - 30 * 86400
    decay = _time_decay(thirty_days_ago, half_life_days=30)
    assert abs(decay - 0.5) < 0.01


def test_time_decay_60days():
    sixty_days_ago = time.time() - 60 * 86400
    decay = _time_decay(sixty_days_ago, half_life_days=30)
    assert abs(decay - 0.25) < 0.01


def test_score_threshold_filters_low_scores():
    """SCORE_THRESHOLD 未満の結果が除外されることを検証。"""
    from claude_memory_engine.config import SCORE_THRESHOLD

    # RRF rank=0 (k=60) → 1/60 ≈ 0.0167、decay=1.0 → 閾値(0.005)を超える
    score_rank0 = _rrf_score(0) * _time_decay(time.time())
    assert score_rank0 >= SCORE_THRESHOLD

    # RRF rank=19 (k=60) → 1/79 ≈ 0.0127、1年前の decay ≈ 0.00053 → 閾値未満
    one_year_ago = time.time() - 365 * 86400
    score_old = _rrf_score(19) * _time_decay(one_year_ago)
    assert score_old < SCORE_THRESHOLD
