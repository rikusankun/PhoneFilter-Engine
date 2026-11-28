#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for lead_scoring module.
"""

import pytest
from lead_scoring import compute_score, _profile_completeness, _equity_score, _age_fit_score, _touch_history_score, _line_type_score, _score_band


class TestScoreBand:
    def test_excellent(self):
        assert _score_band(80) == "\u4f18\u8d28"
        assert _score_band(100) == "\u4f18\u8d28"
        assert _score_band(90) == "\u4f18\u8d28"

    def test_strong(self):
        assert _score_band(60) == "\u826f\u597d"
        assert _score_band(79) == "\u826f\u597d"
        assert _score_band(70) == "\u826f\u597d"

    def test_moderate(self):
        assert _score_band(40) == "\u4e00\u822c"
        assert _score_band(59) == "\u4e00\u822c"
        assert _score_band(50) == "\u4e00\u822c"

    def test_weak(self):
        assert _score_band(0) == "\u8f83\u5f31"
        assert _score_band(39) == "\u8f83\u5f31"
        assert _score_band(20) == "\u8f83\u5f31"


class TestProfileCompleteness:
    def test_full_profile(self):
        score = _profile_completeness("John Doe", "john@example.com", 45, 500000)
        assert score == 30

    def test_partial_profile(self):
        # Only name
        score = _profile_completeness("John Doe", "", 0, 0)
        assert score == 7  # 30 * 1/4 = 7.5 -> 7

        # Name + email
        score = _profile_completeness("John Doe", "john@example.com", 0, 0)
        assert score == 15  # 30 * 2/4 = 15

        # Name + email + age
        score = _profile_completeness("John Doe", "john@example.com", 45, 0)
        assert score == 22  # 30 * 3/4 = 22.5 -> 22

    def test_empty_profile(self):
        score = _profile_completeness("", "", 0, 0)
        assert score == 0


class TestEquityScore:
    def test_zero_equity(self):
        assert _equity_score(0) == 0

    def test_low_equity(self):
        # 100k equity -> 25 * 100/500 = 5
        assert _equity_score(100_000) == 5

    def test_mid_equity(self):
        # 250k equity -> 25 * 250/500 = 12
        assert _equity_score(250_000) == 12

    def test_high_equity(self):
        # 500k equity -> 25
        assert _equity_score(500_000) == 25

    def test_very_high_equity(self):
        # >500k equity -> 25 (capped)
        assert _equity_score(1_000_000) == 25


class TestAgeFitScore:
    def test_unknown_age(self):
        assert _age_fit_score(0) == 0

    def test_peak_age(self):
        # Age 45 is peak -> 15
        assert _age_fit_score(45) == 15

    def test_ages_30_65(self):
        # Within range but not peak - distance from 45
        assert _age_fit_score(30) == 0  # distance = 15, max = 15 -> 0
        assert _age_fit_score(65) == 0  # distance = 20, max = 15 -> 0
        assert _age_fit_score(40) == 10  # distance = 5, 15 * (1 - 5/15) = 10
        assert _age_fit_score(50) == 10  # distance = 5, 15 * (1 - 5/15) = 10

    def test_below_30(self):
        # Age 25 -> 15 * (25-18)/12 = 15 * 7/12 = 8.75 -> 8
        assert _age_fit_score(25) == 8
        assert _age_fit_score(18) == 0

    def test_above_65(self):
        # Age 70 -> 15 * (80-70)/15 = 10
        assert _age_fit_score(70) == 10
        assert _age_fit_score(80) == 0


class TestTouchHistoryScore:
    def test_opened_customer(self):
        assert _touch_history_score("\u89e6\u8fbe\u5df2\u5f00\u5ba2") == 20

    def test_valid(self):
        assert _touch_history_score("\u89e6\u8fbe\u6709\u6548") == 15

    def test_invalid(self):
        assert _touch_history_score("\u89e6\u8fbe\u65e0\u6548") == 0

    def test_touched_undecided(self):
        assert _touch_history_score("\u5df2\u89e6\u8fbe") == 10

    def test_untouched(self):
        assert _touch_history_score("") == 5
        assert _touch_history_score(None) == 5


class TestLineTypeScore:
    def test_mobile(self):
        assert _line_type_score("mobile") == 10

    def test_landline(self):
        assert _line_type_score("landline") == 5

    def test_voip(self):
        assert _line_type_score("voip") == 5

    def test_unknown(self):
        assert _line_type_score("unknown") == 0
        assert _line_type_score(None) == 0
        assert _line_type_score("") == 0


class TestComputeScore:
    def test_high_score_lead(self):
        """Test a high-quality lead with all positive signals."""
        score, band = compute_score(
            name="John Doe",
            email="john@example.com",
            age=45,
            estimated_value=500_000,
            estimated_equity=250_000,
            touch_category="\u89e6\u8fbe\u6709\u6548",
            line_type="mobile",
        )
        # Profile: 30, Equity: 12, Age: 15, Touch: 15, Line: 10 = 82
        assert score == 82
        assert band == "\u4f18\u8d28"

    def test_opened_customer(self):
        """Test an opened customer with high equity."""
        score, band = compute_score(
            name="Jane Smith",
            email="jane@example.com",
            age=35,
            estimated_value=800_000,
            estimated_equity=600_000,
            touch_category="\u89e6\u8fbe\u5df2\u5f00\u5ba2",
            line_type="mobile",
        )
        # Profile: 30, Equity: 25, Age: 5 (|35-45|=10, 15*(1-10/15)=5), Touch: 20, Line: 10 = 90
        assert score == 90
        assert band == "\u4f18\u8d28"

    def test_invalid_touch(self):
        """Test a lead with invalid touch."""
        score, band = compute_score(
            name="Bob Wilson",
            email="bob@example.com",
            age=55,
            estimated_value=300_000,
            estimated_equity=100_000,
            touch_category="\u89e6\u8fbe\u65e0\u6548",
            line_type="landline",
        )
        # Profile: 30, Equity: 5, Age: 5 (|55-45|=10), Touch: 0, Line: 5 = 45
        assert score == 45
        assert band == "\u4e00\u822c"

    def test_untouched_lead(self):
        """Test an untouched lead with partial profile."""
        score, band = compute_score(
            name="Alice Brown",
            email="alice@example.com",
            age=28,
            estimated_value=400_000,
            estimated_equity=50_000,
            touch_category="\u5df2\u89e6\u8fbe",
            line_type="voip",
        )
        # Profile: 30, Equity: 2, Age: 12 (28-18=10/12*15=12.5->12), Touch: 10, Line: 5 = 59
        assert score == 59
        assert band == "\u4e00\u822c"

    def test_empty_lead(self):
        """Test a completely empty lead."""
        score, band = compute_score(
            name="",
            email="",
            age=0,
            estimated_value=0,
            estimated_equity=0,
            touch_category=None,
            line_type=None,
        )
        # Profile: 0, Equity: 0, Age: 0, Touch: 5, Line: 0 = 5
        assert score == 5
        assert band == "\u8f83\u5f31"

    def test_score_bounds(self):
        """Test that score is bounded between 0 and 100."""
        # Max possible score
        score, _ = compute_score(
            name="John",
            email="j@example.com",
            age=45,
            estimated_value=1_000_000,
            estimated_equity=1_000_000,
            touch_category="\u89e6\u8fbe\u5df2\u5f00\u5ba2",
            line_type="mobile",
        )
        assert score <= 100

        # Min possible score
        score, _ = compute_score(
            name="",
            email="",
            age=0,
            estimated_value=0,
            estimated_equity=0,
            touch_category="\u89e6\u8fbe\u65e0\u6548",
            line_type="unknown",
        )
        assert score >= 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])