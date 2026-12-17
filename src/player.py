"""Data for the 'Watch the day' animation (app/components/day_player/).

Turns one day's tidy 5-minute table (clean.py output, 288 rows) into a small,
JSON-ready dict. The browser does all the animation; Python decides the facts,
including which story sentence is true at each moment, so the rules live in one
tested place.
"""

import pandas as pd

ACTIVE_MW = 50          # more than this counts as batteries storing or releasing
SOLAR_STORY_PCT = 30    # solar share (%) at or above which "a big share" is true
INTERVAL_HOURS = 5 / 60 # one dispatch interval, for MW -> MWh

# Each sentence must be true on any day it can appear (rule from 30 Nov 2026).
STORIES = [
    "Power is so plentiful it's free or cheaper. Big batteries are storing the spare.",
    "There's more power than Queensland needs right now, so the wholesale price is $0 or below.",
    "Big batteries are storing energy to use later.",
    "Big batteries are releasing the energy they stored.",
    "Solar is doing a big share of the work right now.",
    "The sun is up and solar is adding power.",
    "No sun right now, so coal, gas, wind and hydro keep the lights on.",
]


def story_index(price, solar, wind_hydro, coal_gas, charge, discharge):
    """Index into STORIES for one moment. First matching rule wins."""
    storing = charge > ACTIVE_MW
    if price <= 0 and storing:
        return 0
    if price <= 0:
        return 1
    if storing:
        return 2
    if discharge > ACTIVE_MW:
        return 3
    supply = solar + wind_hydro + coal_gas
    if supply > 0 and 100 * solar / supply >= SOLAR_STORY_PCT:
        return 4
    if solar > 0:
        return 5
    return 6


def battery_level(charge, discharge):
    """Illustrative battery fill (0-1) per interval: running MWh, floored at 0, scaled to the day's max."""
    levels, acc = [], 0.0
    for c, d in zip(charge, discharge):
        acc = max(0.0, acc + (c - d) * INTERVAL_HOURS)
        levels.append(acc)
    top = max(levels, default=0)
    if top == 0:
        return [0.0] * len(levels)
    return [round(level / top, 3) for level in levels]


def build_payload(df, day):
    """Everything the day player needs for one day, using only built-in types (JSON-ready)."""
    start = pd.Timestamp(day, tz="Australia/Brisbane")
    minute = ((df["interval_end"] - start) / pd.Timedelta(minutes=1)).round().astype(int)

    solar = df["rooftop_pv_mw"] + df["solar_utility_mw"]
    wind_hydro = df["wind_mw"] + df["hydro_mw"]
    coal_gas = df["coal_mw"] + df["gas_mw"] + df["other_mw"]

    stories = [story_index(*row) for row in zip(df["price_aud_mwh"], solar, wind_hydro, coal_gas,
                                                 df["battery_charge_mw"], df["battery_discharge_mw"])]

    def ints(series):
        return [int(round(v)) for v in series]

    return {
        "date_label": start.strftime("%a %d %b %Y"),
        "start_minute": int(minute[df["demand_mw"].idxmin()]),
        "stories": STORIES,
        "minute": minute.tolist(),
        "demand": ints(df["demand_mw"]),
        "price": ints(df["price_aud_mwh"]),
        "rooftop": ints(df["rooftop_pv_mw"]),
        "solar": ints(solar),
        "wind_hydro": ints(wind_hydro),
        "coal_gas": ints(coal_gas),
        "charge": ints(df["battery_charge_mw"]),
        "discharge": ints(df["battery_discharge_mw"]),
        "story": stories,
        "battery": battery_level(df["battery_charge_mw"], df["battery_discharge_mw"]),
    }
