"""Milestone 2: turn fetch.py's QLD1 CSVs into one tidy 5-minute table plus daily metrics.

Input  (from fetch.py):  data/interim/qld_*_{date}.csv and qld_unit_lookup.csv
Output (via storage.py, local folder or Azure Blob depending on STORAGE_BACKEND):
                         qld_5min_{date}.parquet   - the tidy table
                         daily_metrics.csv         - one row per date
Plus a local CSV copy of the tidy table in data/processed/ to open in Excel.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe src\\clean.py --date 2026-10-18

Definitions (see CLAUDE.md Decisions log):
- interval_end: END of each 5-minute interval, Australia/Brisbane time; a day = 00:05 ... 00:00.
- Negative-price interval: price <= $0/MWh (zero counts). Strictly negative is reported too.
- Rooftop PV (30-min) is repeated onto the 6 five-minute intervals it covers.
- Supply = generating units (coal, gas, hydro, wind, utility solar, other) + rooftop PV.
  Battery discharge is NOT supply (stored energy, would double count). Imports are excluded.
- Units registered as "Load" report POSITIVE MW while consuming (battery charging, pumping).
- Energy (MWh) = MW x 5/60 for each 5-minute interval.
"""

import argparse
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import storage

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INTERIM_DIR = PROJECT_ROOT / "data" / "interim"
LOCAL_COPY_DIR = PROJECT_ROOT / "data" / "processed"   # Excel-friendly CSV copy, always local
METRICS_NAME = "daily_metrics.csv"

TZ = "Australia/Brisbane"
INTERVALS_5MIN = 288
HOURS_PER_INTERVAL = 5 / 60          # MWh = MW x 5/60

# Unit fuel group -> tidy-table column. Battery bidirectional units are split by sign separately.
GROUP_COLUMNS = {
    "solar_utility": "solar_utility_mw",
    "wind": "wind_mw",
    "hydro": "hydro_mw",
    "coal": "coal_mw",
    "gas": "gas_mw",
    "other": "other_mw",                           # known minor fuels, e.g. Kerosene (Mt Stuart)
    "unknown": "other_mw",                         # unrecognised labels: also logged as a WARNING
    "battery_discharge": "battery_discharge_mw",   # old-style battery generator unit
    "battery_charge": "battery_charge_mw",         # old-style battery load unit
    "scheduled_load": "scheduled_load_mw",         # non-battery loads, e.g. Wivenhoe pumps
}
GENERATION_COLUMNS = ["coal_mw", "gas_mw", "hydro_mw", "wind_mw", "solar_utility_mw", "other_mw"]
UNIT_COLUMNS = GENERATION_COLUMNS + ["battery_discharge_mw", "battery_charge_mw", "scheduled_load_mw"]

log = logging.getLogger("clean")


class ValidationError(Exception):
    """Raised when the day's data fails a check; nothing is saved."""


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------
def read_interim(name):
    path = INTERIM_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"{path} not found - run src/fetch.py for this date first")
    df = pd.read_csv(path)
    log.info("Loaded %s (%d rows)", name, len(df))
    return df


def to_brisbane_time(series):
    """fetch.py saved timestamps with a +10:00 offset; turn them back into Brisbane datetimes."""
    return pd.to_datetime(series).dt.tz_convert(TZ)


# ---------------------------------------------------------------------------
# Fuel groups
# ---------------------------------------------------------------------------
def fuel_group(fuel, descriptor, dispatch_type):
    """Map AEMO's registration labels for one unit to our fuel group."""
    fuel, descriptor, dispatch_type = (str(x).strip().lower() for x in (fuel, descriptor, dispatch_type))
    if fuel == "battery storage":
        if dispatch_type == "load":
            return "battery_charge"
        if dispatch_type == "generating unit":
            return "battery_discharge"
        return "battery_bidirectional"
    if dispatch_type == "load":
        return "scheduled_load"
    if fuel == "solar":
        return "solar_utility"
    if fuel == "wind":
        return "wind"
    if fuel == "hydro":
        return "hydro"
    if fuel == "fossil" and descriptor == "black coal":
        return "coal"
    if fuel == "fossil" and descriptor in ("natural gas", "coal seam methane"):
        return "gas"
    if fuel == "fossil" and descriptor == "kerosene":
        return "other"
    return "unknown"


def unit_mw_by_column(units, lookup):
    """Sum unit MW into one column per fuel group, one row per interval."""
    m = units.merge(lookup, left_on="DUID", right_on="duid", how="left")
    m["group"] = [fuel_group(f, d, t) for f, d, t in
                  zip(m["fuel_source_primary"], m["fuel_source_descriptor"], m["dispatch_type"])]

    unknown = sorted(m.loc[m["group"] == "unknown", "DUID"].unique())
    if unknown:
        log.warning("Units with unrecognised fuel labels, counted as 'other': %s", ", ".join(unknown))

    positive = m["INITIALMW"].clip(lower=0)      # tiny negatives (auxiliary load at night) -> 0
    negative = (-m["INITIALMW"]).clip(lower=0)   # bidirectional battery charging
    simple = m["group"].isin(GROUP_COLUMNS)
    bidirectional = m["group"] == "battery_bidirectional"

    long = pd.concat([
        pd.DataFrame({"interval_end": m.loc[simple, "interval_end"],
                      "column": m.loc[simple, "group"].map(GROUP_COLUMNS),
                      "mw": positive[simple]}),
        pd.DataFrame({"interval_end": m.loc[bidirectional, "interval_end"],
                      "column": "battery_discharge_mw", "mw": positive[bidirectional]}),
        pd.DataFrame({"interval_end": m.loc[bidirectional, "interval_end"],
                      "column": "battery_charge_mw", "mw": negative[bidirectional]}),
    ])
    wide = long.pivot_table(index="interval_end", columns="column", values="mw", aggfunc="sum")
    return wide.reindex(columns=UNIT_COLUMNS, fill_value=0.0).reset_index()


# ---------------------------------------------------------------------------
# Build, validate, summarise
# ---------------------------------------------------------------------------
def build_tidy(region, units, rooftop, lookup):
    region = region.rename(columns={"SETTLEMENTDATE": "interval_end", "RRP": "price_aud_mwh",
                                    "TOTALDEMAND": "demand_mw"})
    region["interval_end"] = to_brisbane_time(region["interval_end"])
    units["interval_end"] = to_brisbane_time(units["SETTLEMENTDATE"])
    rooftop = rooftop.rename(columns={"INTERVAL_DATETIME": "half_hour_end", "POWER": "rooftop_pv_mw"})
    rooftop["half_hour_end"] = to_brisbane_time(rooftop["half_hour_end"])

    tidy = region[["interval_end", "price_aud_mwh", "demand_mw"]].copy()
    # A 5-min interval ending 10:05 lies inside the half-hour ending 10:30.
    tidy["half_hour_end"] = tidy["interval_end"].dt.ceil("30min")
    tidy = tidy.merge(rooftop[["half_hour_end", "rooftop_pv_mw"]], on="half_hour_end", how="left")
    tidy = tidy.drop(columns="half_hour_end")
    tidy = tidy.merge(unit_mw_by_column(units, lookup), on="interval_end", how="left")

    tidy["total_supply_mw"] = tidy[GENERATION_COLUMNS].sum(axis=1) + tidy["rooftop_pv_mw"]
    tidy["solar_share_pct"] = 100 * (tidy["solar_utility_mw"] + tidy["rooftop_pv_mw"]) / tidy["total_supply_mw"]
    numeric = tidy.columns.drop("interval_end")
    tidy[numeric] = tidy[numeric].round(3)
    return tidy.sort_values("interval_end").reset_index(drop=True)


def validate(tidy, day):
    """Protection relay: stop (save nothing) if the day isn't complete and clean."""
    problems = []
    if tidy["interval_end"].duplicated().any():
        problems.append(f"{tidy['interval_end'].duplicated().sum()} duplicate intervals")

    first = pd.Timestamp(datetime.combine(day, datetime.min.time()), tz=TZ) + pd.Timedelta(minutes=5)
    expected = pd.date_range(first, periods=INTERVALS_5MIN, freq="5min")
    missing = expected.difference(tidy["interval_end"])
    extra = pd.DatetimeIndex(tidy["interval_end"]).difference(expected)
    if len(missing):
        problems.append(f"{len(missing)} missing intervals (first: {missing[0]})")
    if len(extra):
        problems.append(f"{len(extra)} intervals outside {day} (first: {extra[0]})")

    blanks = tidy.drop(columns="interval_end").isna().sum()
    for column, count in blanks[blanks > 0].items():
        problems.append(f"{count} blank values in {column}")

    if problems:
        for p in problems:
            log.error("Validation failed: %s", p)
        raise ValidationError(f"{day}: {len(problems)} problem(s), nothing saved")
    log.info("Validation passed: %d intervals, no duplicates, gaps or blanks", len(tidy))


def daily_metrics(tidy, day):
    """One row answering the dashboard's four questions."""
    mwh = lambda column: tidy[column].sum() * HOURS_PER_INTERVAL
    trough = tidy.loc[tidy["demand_mw"].idxmin()]
    n = len(tidy)
    n_le_0 = int((tidy["price_aud_mwh"] <= 0).sum())
    supply = mwh("total_supply_mw")
    charge, discharge = mwh("battery_charge_mw"), mwh("battery_discharge_mw")
    return {
        "date": day.isoformat(),
        "min_demand_mw": round(trough["demand_mw"], 1),
        "min_demand_time": trough["interval_end"].isoformat(),     # interval END
        "n_intervals": n,
        "n_intervals_price_le_0": n_le_0,
        "pct_intervals_price_le_0": round(100 * n_le_0 / n, 1),
        "n_intervals_price_lt_0": int((tidy["price_aud_mwh"] < 0).sum()),
        "supply_mwh": round(supply, 1),
        "solar_share_pct": round(100 * (mwh("rooftop_pv_mw") + mwh("solar_utility_mw")) / supply, 1),
        "rooftop_pv_share_pct": round(100 * mwh("rooftop_pv_mw") / supply, 1),
        "utility_solar_share_pct": round(100 * mwh("solar_utility_mw") / supply, 1),
        "battery_charge_mwh": round(charge, 1),
        "battery_discharge_mwh": round(discharge, 1),
        "battery_net_mwh": round(discharge - charge, 1),           # negative = charged more than discharged
    }


def save(tidy, metrics, day):
    """Tidy table and metrics go through storage.py; a CSV copy of the tidy table stays local."""
    storage.save_parquet(tidy, f"qld_5min_{day}.parquet")

    row = pd.DataFrame([metrics])
    if storage.exists(METRICS_NAME):
        history = storage.load_csv(METRICS_NAME)
        row = pd.concat([history[history["date"] != metrics["date"]], row])   # re-run replaces the day
    storage.save_csv(row.sort_values("date"), METRICS_NAME)
    log.info("%s now holds %d day(s)", METRICS_NAME, len(row))

    LOCAL_COPY_DIR.mkdir(parents=True, exist_ok=True)
    csv_copy = LOCAL_COPY_DIR / f"qld_5min_{day}.csv"
    tidy.to_csv(csv_copy, index=False)
    log.info("Local CSV copy for Excel: %s", csv_copy)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def yesterday_brisbane():
    return datetime.now(ZoneInfo(TZ)).date() - timedelta(days=1)


def main():
    parser = argparse.ArgumentParser(description="Clean one day of QLD1 data and compute daily metrics.")
    parser.add_argument("--date", type=date.fromisoformat, default=yesterday_brisbane(),
                        help="Calendar day in Brisbane time, YYYY-MM-DD (default: yesterday)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")

    clean_day(args.date)
    log.info("Done.")


def clean_day(day):
    """Build, validate, summarise and save one day (fetch.py must have run for it first)."""
    log.info("Cleaning QLD1 data for %s; saving to %s", day, storage.describe())
    tidy = build_tidy(read_interim(f"qld_region_5min_{day}.csv"),
                      read_interim(f"qld_units_5min_{day}.csv"),
                      read_interim(f"qld_rooftop_pv_30min_{day}.csv"),
                      read_interim("qld_unit_lookup.csv"))
    validate(tidy, day)
    metrics = daily_metrics(tidy, day)
    for key, value in metrics.items():
        log.info("  %-26s %s", key, value)
    save(tidy, metrics, day)
    return metrics


if __name__ == "__main__":
    main()
