"""
Tests for merge_records module.
"""

import pytest
from merge_records import (
    merge_records,
    records_differ,
    compute_merged_score,
    _pick_better_string,
    _pick_better_number,
    _pick_better_age,
    _pick_better_gender,
    _pick_better_line_type,
)


class TestPickBetterString:
    def test_both_empty(self):
        assert _pick_better_string("", "") == ""

    def test_one_empty(self):
        assert _pick_better_string("", "new") == "new"
        assert _pick_better_string("existing", "") == "existing"

    def test_both_nonempty(self):
        assert _pick_better_string("short", "longer") == "longer"
        assert _pick_better_string("longer", "short") == "longer"


class TestPickBetterNumber:
    def test_both_zero(self):
        assert _pick_better_number(0, 0) == 0

    def test_one_zero(self):
        assert _pick_better_number(0, 100) == 100
        assert _pick_better_number(100, 0) == 100

    def test_both_nonzero(self):
        assert _pick_better_number(100, 200) == 200
        assert _pick_better_number(200, 100) == 200


class TestPickBetterAge:
    def test_both_zero(self):
        assert _pick_better_age(0, 0) == 0

    def test_one_zero(self):
        assert _pick_better_age(0, 30) == 30
        assert _pick_better_age(30, 0) == 30

    def test_reasonable_vs_unreasonable(self):
        assert _pick_better_age(150, 30) == 30
        assert _pick_better_age(30, 150) == 30

    def test_both_reasonable(self):
        # Prefers new when both reasonable
        assert _pick_better_age(30, 40) == 40


class TestPickBetterGender:
    def test_valid_vs_invalid(self):
        assert _pick_better_gender("Male", "") == "Male"
        assert _pick_better_gender("", "Female") == "Female"
        assert _pick_better_gender("Male", "unknown") == "Male"

    def test_both_valid(self):
        assert _pick_better_gender("Male", "Female") == "Female"  # prefers new


class TestPickBetterLineType:
    def test_mobile_wins(self):
        assert _pick_better_line_type("landline", "mobile") == "mobile"
        assert _pick_better_line_type("voip", "mobile") == "mobile"
        assert _pick_better_line_type("unknown", "mobile") == "mobile"

    def test_landline_beats_voip(self):
        assert _pick_better_line_type("voip", "landline") == "landline"

    def test_same_priority(self):
        assert _pick_better_line_type("mobile", "mobile") == "mobile"


class TestMergeRecords:
    def test_merge_new_phone(self):
        existing = None
        new = ("15551234567", "John", 30, "Male", 100000, 50000, 0, "", "j@e.com", "Own", "Own", 0, "", "mobile")
        # merge_records requires existing tuple, so test with minimal existing
        existing = ("15551234567", "", 0, "", 0, 0, 0, "", "", "", "", 0, "", "unknown")
        merged = merge_records(existing, new)
        assert merged[1] == "John"  # name from new
        assert merged[2] == 30      # age from new

    def test_merge_keeps_best(self):
        existing = ("15551234567", "John", 45, "Male", 500000, 200000, 300000, "2020-01-01", "john@old.com", "Owner", "Owner", 75, "良好", "mobile")
        new = ("15551234567", "John Doe", 0, "", 0, 250000, 0, "", "john@new.com", "", "Renter", 0, "", "landline")
        merged = merge_records(existing, new)

        # Should keep best of each
        assert merged[1] == "John Doe"      # longer name
        assert merged[2] == 45              # keeps existing reasonable age
        assert merged[3] == "Male"          # keeps existing valid gender
        assert merged[4] == 500000          # keeps existing higher value
        assert merged[5] == 250000          # takes new higher equity
        assert merged[6] == 300000          # keeps existing sale amount
        assert merged[7] == "2020-01-01"    # keeps existing date
        assert merged[8] == "john@old.com"  # keeps existing (same length)
        assert merged[9] == "Owner"         # keeps existing
        assert merged[10] == "Renter"       # takes new (longer)
        assert merged[13] == "mobile"       # mobile beats landline

    def test_records_differ(self):
        existing = ("15551234567", "John", 45, "Male", 500000, 200000, 300000, "2020-01-01", "john@old.com", "Owner", "Owner", 75, "良好", "mobile")
        new = ("15551234567", "John", 45, "Male", 500000, 200000, 300000, "2020-01-01", "john@old.com", "Owner", "Owner", 75, "良好", "mobile")
        assert not records_differ(existing, new)

        new2 = ("15551234567", "John Doe", 45, "Male", 500000, 200000, 300000, "2020-01-01", "john@old.com", "Owner", "Owner", 75, "良好", "mobile")
        assert records_differ(existing, new2)


class TestComputeMergedScore:
    def test_recomputes_score(self):
        merged = ("15551234567", "John Doe", 45, "Male", 500000, 250000, 300000, "2020-01-01", "john@new.com", "Owner", "Renter", 0, "", "mobile")
        score, band = compute_merged_score(merged)
        assert 0 <= score <= 100
        assert band in ["优质", "良好", "一般", "较弱"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])