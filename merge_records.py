#!/usr/bin/env python3
"""Smart record merging for phone records deduplication.

Merges new record with existing record, keeping the best/most complete data for each field.
"""

from typing import Optional

# Column indices matching COLUMNS in server.py/import_data.py
IDX_PHONE = 0
IDX_NAME = 1
IDX_AGE = 2
IDX_GENDER = 3
IDX_EST_VALUE = 4
IDX_EST_EQUITY = 5
IDX_LAST_SALE_AMT = 6
IDX_LAST_SALE_DATE = 7
IDX_EMAIL = 8
IDX_OWNERSHIP = 9
IDX_OCCUPANCY = 10
IDX_LEAD_SCORE = 11
IDX_SCORE_BAND = 12
IDX_LINE_TYPE = 13


def _to_int(val) -> int:
    """Safely convert value to int, handling strings and None."""
    if val is None or val == "":
        return 0
    try:
        return int(val)
    except (ValueError, TypeError):
        return 0


def _pick_better_string(existing: str, new: str) -> str:
    """Pick the better string: prefer non-empty, longer, more informative."""
    if not existing and not new:
        return ""
    if not existing:
        return new
    if not new:
        return existing
    # Prefer longer (more info), but cap at reasonable length
    if len(new) > len(existing):
        return new
    return existing


def _pick_better_number(existing, new) -> int:
    """Pick the better number: prefer non-zero, higher value for money fields."""
    existing = _to_int(existing)
    new = _to_int(new)
    if existing == 0 and new == 0:
        return 0
    if existing == 0:
        return new
    if new == 0:
        return existing
    # For money fields, prefer higher (more complete data)
    return max(existing, new)


def _pick_better_age(existing, new) -> int:
    """Pick the better age: prefer non-zero, more reasonable (18-100)."""
    existing = _to_int(existing)
    new = _to_int(new)
    if existing == 0 and new == 0:
        return 0
    if existing == 0:
        return new if 18 <= new <= 100 else 0
    if new == 0:
        return existing
    # Both non-zero, prefer the one in reasonable range
    existing_ok = 18 <= existing <= 100
    new_ok = 18 <= new <= 100
    if existing_ok and not new_ok:
        return existing
    if new_ok and not existing_ok:
        return new
    # Both ok or both not ok, prefer newer (assume newer import is more recent)
    return new


def _pick_better_gender(existing: str, new: str) -> str:
    """Pick the better gender: prefer valid values."""
    valid = {"male", "female", "m", "f"}
    e = existing.strip().lower()
    n = new.strip().lower()
    if e in valid and n not in valid:
        return existing
    if n in valid and e not in valid:
        return new
    return new if n else existing


def _pick_better_line_type(existing: str, new: str) -> str:
    """Pick the better line type: mobile > landline > voip > unknown."""
    priority = {"mobile": 3, "landline": 2, "voip": 1, "unknown": 0}
    e = existing.strip().lower()
    n = new.strip().lower()
    if priority.get(n, 0) > priority.get(e, 0):
        return new
    return existing


def merge_records(existing: tuple, new: tuple) -> tuple:
    """Merge new record into existing, keeping best data for each field.

    Args:
        existing: Current record from DB (14 fields)
        new: New record from import (14 fields)

    Returns:
        Merged record (14 fields)
    """
    if not existing or len(existing) < 14:
        return new
    if not new or len(new) < 14:
        return existing

    # Phone should be the same
    phone = existing[IDX_PHONE] or new[IDX_PHONE]

    merged = list(existing)
    merged[IDX_PHONE] = phone
    merged[IDX_NAME] = _pick_better_string(existing[IDX_NAME], new[IDX_NAME])
    merged[IDX_AGE] = _pick_better_age(existing[IDX_AGE], new[IDX_AGE])
    merged[IDX_GENDER] = _pick_better_gender(existing[IDX_GENDER], new[IDX_GENDER])
    merged[IDX_EST_VALUE] = _pick_better_number(existing[IDX_EST_VALUE], new[IDX_EST_VALUE])
    merged[IDX_EST_EQUITY] = _pick_better_number(existing[IDX_EST_EQUITY], new[IDX_EST_EQUITY])
    merged[IDX_LAST_SALE_AMT] = _pick_better_number(existing[IDX_LAST_SALE_AMT], new[IDX_LAST_SALE_AMT])
    merged[IDX_LAST_SALE_DATE] = _pick_better_string(existing[IDX_LAST_SALE_DATE], new[IDX_LAST_SALE_DATE])
    merged[IDX_EMAIL] = _pick_better_string(existing[IDX_EMAIL], new[IDX_EMAIL])
    merged[IDX_OWNERSHIP] = _pick_better_string(existing[IDX_OWNERSHIP], new[IDX_OWNERSHIP])
    merged[IDX_OCCUPANCY] = _pick_better_string(existing[IDX_OCCUPANCY], new[IDX_OCCUPANCY])
    # For computed fields, recompute after merge
    merged[IDX_LINE_TYPE] = _pick_better_line_type(existing[IDX_LINE_TYPE], new[IDX_LINE_TYPE])

    return tuple(merged)


def records_differ(existing: tuple, new: tuple) -> bool:
    """Check if two records have meaningful differences (ignoring computed fields)."""
    if not existing or not new:
        return True
    # Compare only source fields (not lead_score, score_band which are computed)
    source_indices = [
        IDX_NAME, IDX_AGE, IDX_GENDER, IDX_EST_VALUE, IDX_EST_EQUITY,
        IDX_LAST_SALE_AMT, IDX_LAST_SALE_DATE, IDX_EMAIL,
        IDX_OWNERSHIP, IDX_OCCUPANCY, IDX_LINE_TYPE
    ]
    for i in source_indices:
        e = existing[i]
        n = new[i]
        # Normalize for comparison
        if isinstance(e, str) and isinstance(n, str):
            if e.strip() != n.strip():
                return True
        elif e != n:
            return True
    return False


def compute_merged_score(record: tuple) -> tuple[int, str]:
    """Recompute lead_score and score_band after merge."""
    from lead_scoring import compute_score
    return compute_score(
        name=record[IDX_NAME] or "",
        email=record[IDX_EMAIL] or "",
        age=int(record[IDX_AGE] or 0),
        estimated_value=int(record[IDX_EST_VALUE] or 0),
        estimated_equity=int(record[IDX_EST_EQUITY] or 0),
        touch_category=None,  # Will be fetched separately if needed
        line_type=record[IDX_LINE_TYPE] or "unknown",
    )


if __name__ == "__main__":
    # Test merge
    existing = (
        "15551234567", "John", 45, "Male", 500000, 200000, 300000, "2020-01-01",
        "john@old.com", "Owner", "Owner", 75, "良好", "mobile"
    )
    new = (
        "15551234567", "John Doe", 0, "", 0, 250000, 0, "",
        "john@new.com", "", "Renter", 0, "", "landline"
    )
    merged = merge_records(existing, new)
    print("Existing:", existing)
    print("New:", new)
    print("Merged:", merged)
    print("Differ:", records_differ(existing, merged))
    score, band = compute_merged_score(merged)
    print(f"Recomputed score: {score}, band: {band}")