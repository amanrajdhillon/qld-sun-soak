"""Tests for common.parse_date_param: reading ?date= from the web address safely."""

from common import parse_date_param

# A small fake list of the days that have data. 2026-03-10 is deliberately left out,
# like the real AEMO gap.
AVAIL = ["2025-10-30", "2026-03-09", "2026-03-11", "2026-12-13"]
LATEST = "2026-12-13"


def test_parse_date_param_valid():
    assert parse_date_param("2026-03-09", AVAIL, LATEST) == "2026-03-09"


def test_parse_date_param_bad_or_missing_falls_back_to_latest():
    for value in [None, "", "abc", "2026-13-40", "2024-01-01", "2027-01-01"]:
        assert parse_date_param(value, AVAIL, LATEST) == LATEST


def test_parse_date_param_keeps_gap_day_so_page_can_explain():
    assert parse_date_param("2026-03-10", AVAIL, LATEST) == "2026-03-10"
    