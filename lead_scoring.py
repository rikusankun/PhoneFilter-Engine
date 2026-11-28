#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lead scoring module for PhoneFilter-Engine.

Computes 0-100 lead score and score band for phone records.
"""

import os
import time
import threading
from typing import Optional

from import_data import connect, DATABASE

# Default weights (can be overridden via environment variables or scoring_config table)
DEFAULT_WEIGHTS = {
    "profile_complete": 30,
    "equity": 25,
    "age_fit": 15,
    "touch_history": 20,
    "line_type": 10,
}

# Score bands: (min_score, max_score, label)
SCORE_BANDS = [
    (80, 100, "优质"),
    (60, 79, "良好"),
    (40, 59, "一般"),
    (0, 39, "较弱"),
]

TOUCH_SCORES = {
    "触达已开客": 20,
    "触达有效": 15,
    "触达无效": 0,
    "已触达": 10,
    "": 5,
}

LINE_TYPE_SCORES = {
    "mobile": 10,
    "landline": 5,
    "voip": 5,
    "unknown": 0,
}


# Weights cache
_weights_cache: dict[str, int] = {}
_weights_cache_time = 0.0
_weights_cache_lock = threading.Lock()
WEIGHTS_CACHE_TTL = 60  # seconds


def _load_weights_from_db() -> dict[str, int]:
    """Load weights from ClickHouse scoring_config table."""
    try:
        db = connect("")
        rows = db.query_rows(
            f"SELECT name, weight FROM {DATABASE}.scoring_config FINAL"
        )
        weights = {row[0]: int(row[1]) for row in rows}
        # Validate all required keys present
        for key in DEFAULT_WEIGHTS:
            if key not in weights:
                weights[key] = DEFAULT_WEIGHTS[key]
        return weights
    except Exception:
        # Fallback to env vars or defaults
        return {
            "profile_complete": int(os.environ.get("LEAD_SCORE_PROFILE_WEIGHT", str(DEFAULT_WEIGHTS["profile_complete"]))),
            "equity": int(os.environ.get("LEAD_SCORE_EQUITY_WEIGHT", str(DEFAULT_WEIGHTS["equity"]))),
            "age_fit": int(os.environ.get("LEAD_SCORE_AGE_WEIGHT", str(DEFAULT_WEIGHTS["age_fit"]))),
            "touch_history": int(os.environ.get("LEAD_SCORE_TOUCH_WEIGHT", str(DEFAULT_WEIGHTS["touch_history"]))),
            "line_type": int(os.environ.get("LEAD_SCORE_LINE_TYPE_WEIGHT", str(DEFAULT_WEIGHTS["line_type"]))),
        }


def get_weights() -> dict[str, int]:
    """Get current weights (cached, refreshed every 60s)."""
    global _weights_cache, _weights_cache_time
    now = time.time()
    with _weights_cache_lock:
        if not _weights_cache or (now - _weights_cache_time) > WEIGHTS_CACHE_TTL:
            _weights_cache = _load_weights_from_db()
            _weights_cache_time = now
        return _weights_cache.copy()


def invalidate_weights_cache() -> None:
    """Force cache refresh on next get_weights() call."""
    global _weights_cache_time
    with _weights_cache_lock:
        _weights_cache_time = 0.0


SCORE_BANDS = [
    (80, 100, "优质"),
    (60, 79, "良好"),
    (40, 59, "一般"),
    (0, 39, "较弱"),
]

TOUCH_SCORES = {
    "触达已开客": 20,
    "触达有效": 15,
    "触达无效": 0,
    "已触达": 10,
    "": 5,
}

LINE_TYPE_SCORES = {
    "mobile": 10,
    "landline": 5,
    "voip": 5,
    "unknown": 0,
}


def _profile_completeness(
    name: str,
    email: str,
    age: int,
    estimated_value: int,
) -> int:
    """Calculate profile completeness score."""
    weights = get_weights()
    fields = [
        bool(name and name.strip()),
        bool(email and email.strip()),
        age > 0,
        estimated_value > 0,
    ]
    complete = sum(fields)
    if complete == 4:
        return weights["profile_complete"]
    return int(weights["profile_complete"] * complete / 4)


def _equity_score(estimated_equity: int) -> int:
    """Calculate equity score (0-25). Normalize: 0-500k -> 0-25, >500k -> 25."""
    weights = get_weights()
    if estimated_equity <= 0:
        return 0
    if estimated_equity >= 500_000:
        return weights["equity"]
    return int(weights["equity"] * estimated_equity / 500_000)


def _age_fit_score(age: int) -> int:
    """Calculate age fit score. Peak at 45, taper outside 30-65."""
    weights = get_weights()
    if age <= 0:
        return 0
    if 30 <= age <= 65:
        distance = abs(age - 45)
        max_distance = 15
        return max(0, int(weights["age_fit"] * (1 - distance / max_distance)))
    if age < 30:
        return int(weights["age_fit"] * max(0, (age - 18) / 12))
    return max(0, int(weights["age_fit"] * max(0, (80 - age) / 15)))


def _touch_history_score(touch_category: Optional[str]) -> int:
    """Calculate touch history score."""
    weights = get_weights()
    base_score = TOUCH_SCORES.get(touch_category or "", 5)
    # Scale by weight (default 20)
    return int(base_score * weights["touch_history"] / 20)


def _line_type_score(line_type: Optional[str]) -> int:
    """Calculate line type score."""
    weights = get_weights()
    base_score = LINE_TYPE_SCORES.get(line_type.lower() if line_type else "unknown", 0)
    # Scale by weight (default 10)
    return int(base_score * weights["line_type"] / 10)


def _score_band(score: int) -> str:
    """Map score to band label."""
    for min_score, max_score, label in SCORE_BANDS:
        if min_score <= score <= max_score:
            return label
    return "较弱"


def compute_score(
    name: str,
    email: str,
    age: int,
    estimated_value: int,
    estimated_equity: int,
    touch_category: Optional[str] = None,
    line_type: Optional[str] = None,
) -> tuple[int, str]:
    """Compute lead score and band for a phone record.

    Args:
        name: Contact name
        email: Contact email
        age: Contact age
        estimated_value: Property estimated value
        estimated_equity: Property estimated equity
        touch_category: Touch result category from touch_results
        line_type: Phone line type (mobile/landline/voip)

    Returns:
        Tuple of (score, band)
    """
    score = 0
    score += _profile_completeness(name, email, age, estimated_value)
    score += _equity_score(estimated_equity)
    score += _age_fit_score(age)
    score += _touch_history_score(touch_category)
    score += _line_type_score(line_type)

    score = max(0, min(100, score))
    band = _score_band(score)
    return score, band


if __name__ == "__main__":
    test_cases = [
        {
            "name": "John Doe",
            "email": "john@example.com",
            "age": 45,
            "estimated_value": 500000,
            "estimated_equity": 250000,
            "touch_category": "触达有效",
            "line_type": "mobile",
        },
        {
            "name": "",
            "email": "",
            "age": 0,
            "estimated_value": 0,
            "estimated_equity": 0,
            "touch_category": None,
            "line_type": None,
        },
        {
            "name": "Jane Smith",
            "email": "jane@example.com",
            "age": 35,
            "estimated_value": 800000,
            "estimated_equity": 600000,
            "touch_category": "触达已开客",
            "line_type": "mobile",
        },
        {
            "name": "Bob Wilson",
            "email": "bob@example.com",
            age: 55,
            "estimated_value": 300000,
            "estimated_equity": 100000,
            "touch_category": "触达无效",
            "line_type": "landline",
        },
        {
            "name": "Alice Brown",
            "email": "alice@example.com",
            "age": 28,
            "estimated_value": 400000,
            "estimated_equity": 50000,
            "touch_category": "已触达",
            "line_type": "voip",
        },
        {
            "name": "",
            "email": "",
            "age": 0,
            "estimated_value": 0,
            "estimated_equity": 0,
            "touch_category": None,
            "line_type": None,
        },
    ]

    print("Testing compute_score():")
    for i, tc in enumerate(test_cases):
        score, band = compute_score(**tc)
        print(f"  Test {i+1}: score={score}, band={band}")
        print(f"    Input: {tc}")