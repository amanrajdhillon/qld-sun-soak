"""Tests for src/player.py: the data the 'Watch the day' animation receives."""

import json
import math

import pandas as pd

from player import (MIN_STORY_INTERVALS, battery_level, build_payload, merge_short_runs,
                    story_index)

DAY = "2026-12-13"
OTHER_COLUMNS = ["gas_mw", "hydro_mw", "wind_mw", "solar_utility_mw", "other_mw",
                 "battery_discharge_mw", "battery_charge_mw", "scheduled_load_mw",
                 "total_supply_mw", "solar_share_pct"]


def curve(peak):
    """288 values: 0 at night, a sine bump from 06:00 to 18:30 that tops out at `peak`."""
    values = []
    for i in range(288):
        h = (i + 1) * 5 / 60                     # hour at the END of interval i
        values.append(peak * math.sin(math.pi * (h - 6) / 12.5) if 6 < h < 18.5 else 0)
    return values


def make_day(price=0, rooftop=0, coal=0, demand=5000):
    """A fake day shaped exactly like clean.py's output (same columns, 288 rows)."""
    df = pd.DataFrame({"interval_end": pd.date_range(f"{DAY} 00:05", periods=288, freq="5min",
                                                     tz="Australia/Brisbane")})
    df["price_aud_mwh"] = price
    df["demand_mw"] = demand
    df["rooftop_pv_mw"] = rooftop
    df["coal_mw"] = coal
    for column in OTHER_COLUMNS:
        df[column] = 0
    return df

def test_zero_price_counts_as_free():
    assert story_index(price=0, solar=0, wind_hydro=0, coal_gas=5000, charge=0, discharge=0) == 1
    assert story_index(price=-20, solar=4000, wind_hydro=0, coal_gas=3000, charge=600, discharge=0) == 0


def test_story_rules_in_order():
    assert story_index(80, 0, 500, 6000, 200, 0) == 2      # storing beats the sun rules
    assert story_index(250, 0, 500, 6000, 0, 300) == 3     # releasing
    assert story_index(60, 3000, 500, 4000, 0, 0) == 4     # solar 3000/7500 = 40% >= 30%
    assert story_index(60, 500, 500, 6000, 0, 0) == 5      # sun up, but only 7%
    assert story_index(60, 0, 500, 6000, 0, 0) == 6        # night


def test_activity_threshold_is_strictly_above_50_mw():
    assert story_index(80, 0, 500, 6000, 50, 0) == 6       # exactly 50 MW = resting
    assert story_index(80, 0, 500, 6000, 51, 0) == 2       # 51 MW = storing


def test_night_solar_noise_is_not_the_sun():
    # AEMO's solar reads up to ~30 MW at night (metering noise, 13 Dec 2026 02:00).
    assert story_index(80, 30, 500, 6000, 0, 0) == 6       # noise = no sun
    assert story_index(80, 100, 500, 6000, 0, 0) == 6      # exactly 100 MW = still no sun
    assert story_index(80, 101, 500, 6000, 0, 0) == 5      # above 100 MW = sun is up


def test_battery_rules_use_net_flow():
    # Overnight some batteries store while others release (10 Dec 2026: 67 MW in, 59 out).
    assert story_index(80, 0, 500, 6000, 67, 59) == 6      # net 8 MW = resting
    assert story_index(80, 0, 500, 6000, 300, 100) == 2    # net 200 MW in = storing
    assert story_index(80, 0, 500, 6000, 100, 300) == 3    # net 200 MW out = releasing
    assert story_index(-5, 0, 500, 6000, 67, 59) == 1      # <= $0 but batteries net resting


def test_merge_short_runs_removes_blips_and_keeps_length():
    blip = [2] * 20 + [5] + [2] * 20
    assert merge_short_runs(blip, 18) == [2] * 41


def test_merge_short_runs_joins_the_longer_neighbour():
    stories = [6] * 30 + [2] * 5 + [5] * 20
    assert merge_short_runs(stories, 18) == [6] * 35 + [5] * 20


def test_merge_short_runs_at_the_edges():
    assert merge_short_runs([3] * 2 + [6] * 30, 18) == [6] * 32
    assert merge_short_runs([6] * 30 + [3] * 2, 18) == [6] * 32


def test_merge_short_runs_leaves_long_runs_alone():
    stories = [6] * 18 + [2] * 18 + [6] * 18
    assert merge_short_runs(stories, 18) == stories


def test_payload_stories_have_no_short_chapters():
    df = make_day(price=80, coal=6000)
    df.loc[0:71, "battery_charge_mw"] = [0, 200] * 36      # midnight to 6 am, flips every 5 min
    stories = build_payload(df, DAY)["story"]
    assert len(stories) == 288
    runs, count = [], 1
    for previous, current in zip(stories, stories[1:]):
        if current == previous:
            count += 1
        else:
            runs.append(count)
            count = 1
    runs.append(count)
    assert min(runs) >= MIN_STORY_INTERVALS

def test_quiet_day_uses_only_sun_and_night_stories():
    df = make_day(price=80, rooftop=curve(peak=1500), coal=6000)   # never <= $0, no batteries
    p = build_payload(df, DAY)
    assert set(p["story"]) <= {4, 5, 6}


def test_battery_level_floors_at_zero_and_handles_no_charging():
    assert battery_level(pd.Series([0, 0, 600, 600]), pd.Series([300, 0, 0, 0])) == [0.0, 0.0, 0.5, 1.0]
    assert battery_level(pd.Series([0, 0]), pd.Series([0, 100])) == [0.0, 0.0]


def test_payload_shape_and_minutes():
    p = build_payload(make_day(price=50, coal=6000), DAY)
    assert p["minute"][0] == 5 and p["minute"][-1] == 1440 and len(p["minute"]) == 288
    assert all(len(p[k]) == 288 for k in ["demand", "price", "solar", "story", "battery"])
    assert p["date_label"] == "Sun 13 Dec 2026"
    json.dumps(p)                                  # fails if anything isn't JSON-ready


def test_start_minute_is_lowest_demand():
    df = make_day(price=50, coal=6000, demand=6000)
    df.loc[143, "demand_mw"] = 4000                # row 143 = the interval ending 12:00
    assert build_payload(df, DAY)["start_minute"] == 720