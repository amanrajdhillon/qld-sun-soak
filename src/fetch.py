"""Milestone 1: get one day of Queensland (QLD1) data out of the raw NEMWEB files.

Reads the zips you downloaded into data/raw/, keeps only QLD1, and saves four small
CSVs into data/interim/. It does NOT group by fuel type or compute metrics; that is
clean.py's job (Milestone 2). Downloading from NEMWEB automatically comes in Milestone 5.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe src\\fetch.py --date 2026-10-18

Facts checked against AEMO's MMS Data Model report (nemweb.com.au, 2026-11-18):
- SETTLEMENTDATE (DREGION, DUNIT) is the END of the 5-minute interval; the market day
  starts at 04:05. So calendar day D = intervals ending 00:05 on D ... 00:00 on D+1 (288),
  and it spans two PUBLIC_DAILY files (market days D-1 and D).
- DUNIT INITIALMW = unit MW at the START of the interval; negative when a bidirectional
  unit (battery) is charging.
- ROOFTOP_PV_ACTUAL INTERVAL_DATETIME = END of a 30-minute interval; POWER is in MW.
"""

import argparse
import csv
import io
import logging
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
OUT_DIR = PROJECT_ROOT / "data" / "interim"

REGION = "QLD1"
TZ = "Australia/Brisbane"            # NEM time = AEST (UTC+10), no daylight saving
INTERVALS_5MIN = 288                 # 24 h x 12 per hour
INTERVALS_30MIN = 48
NEM_TIME_FORMAT = "%Y/%m/%d %H:%M:%S"
REGISTRATION_FILE = "NEM Registration and Exemption List.xlsx"
REGISTRATION_SHEET = "PU and Scheduled Loads"

log = logging.getLogger("fetch")


# ---------------------------------------------------------------------------
# Generic NEMWEB reader
# ---------------------------------------------------------------------------
def iter_csv_texts(source):
    """Yield the text of every CSV inside a zip, also looking inside nested zips
    (the weekly rooftop PV zip contains 336 smaller zips)."""
    with zipfile.ZipFile(source) as zf:
        for name in zf.namelist():
            data = zf.read(name)
            if name.lower().endswith(".zip"):
                yield from iter_csv_texts(io.BytesIO(data))
            elif name.lower().endswith(".csv"):
                yield data.decode("utf-8")


def read_nemweb_table(zip_path, table, sub_table, version):
    """Return one table from a NEMWEB zip as a DataFrame (all values as text).

    NEMWEB CSVs stack many tables in one file. Each row starts with a record type:
      I = column header row, D = data row, C = comment.
    Columns 2-4 say which table and version the row belongs to, e.g. D,DREGION,,3,...
    """
    prefixes = (f"I,{table},", f"D,{table},")
    header, rows = None, []
    for text in iter_csv_texts(zip_path):
        for line in text.splitlines():
            if not line.startswith(prefixes):      # quick skip of other tables
                continue
            parts = next(csv.reader([line]))
            if parts[2] != sub_table or parts[3] != version:
                continue
            if parts[0] == "I":
                header = parts[4:]
            else:
                rows.append(parts[4:])
    if header is None:
        raise ValueError(f"Table {table}.{sub_table} v{version} not found in {zip_path.name}")
    log.info("Read %s.%s v%s from %s: %d rows", table, sub_table, version, zip_path.name, len(rows))
    return pd.DataFrame(rows, columns=header)


def to_brisbane_time(series):
    """Parse NEM timestamps (text) into timezone-aware Australia/Brisbane datetimes."""
    return pd.to_datetime(series, format=NEM_TIME_FORMAT).dt.tz_localize(TZ)


def calendar_day_window(day, minutes):
    """First and last interval-END timestamps that belong to calendar day `day`."""
    start = pd.Timestamp(datetime.combine(day, time(0, 0)), tz=TZ) + pd.Timedelta(minutes=minutes)
    end = pd.Timestamp(datetime.combine(day + timedelta(days=1), time(0, 0)), tz=TZ)
    return start, end


def check_interval_count(df, time_col, expected, label):
    """Protection relay: warn loudly if the day doesn't have the expected number of intervals."""
    n = df[time_col].nunique()
    if n == expected:
        log.info("%s: %d intervals (complete)", label, n)
    else:
        log.warning("%s: %d intervals, expected %d - data is INCOMPLETE", label, n, expected)


# ---------------------------------------------------------------------------
# Finding the raw files
# ---------------------------------------------------------------------------
def daily_zip_paths(day):
    """PUBLIC_DAILY zips for market days D-1 and D (together they cover calendar day D)."""
    paths = []
    for market_day in (day - timedelta(days=1), day):
        matches = sorted(RAW_DIR.glob(f"PUBLIC_DAILY_{market_day:%Y%m%d}0000_*.zip"))
        if matches:
            paths.append(matches[-1])
        else:
            log.warning("Missing PUBLIC_DAILY zip for market day %s in %s", market_day, RAW_DIR)
    if not paths:
        raise FileNotFoundError(f"No PUBLIC_DAILY zips found for {day} in {RAW_DIR}")
    return paths


# ---------------------------------------------------------------------------
# The four outputs
# ---------------------------------------------------------------------------
def fetch_region(day, daily_zips):
    """QLD1 5-minute price (RRP, $/MWh) and demand (TOTALDEMAND, MW)."""
    df = pd.concat([read_nemweb_table(p, "DREGION", "", "3") for p in daily_zips])
    df = df[(df["REGIONID"] == REGION) & (df["INTERVENTION"] == "0")]
    df = df[["SETTLEMENTDATE", "REGIONID", "RRP", "TOTALDEMAND"]].copy()
    df["SETTLEMENTDATE"] = to_brisbane_time(df["SETTLEMENTDATE"])
    df[["RRP", "TOTALDEMAND"]] = df[["RRP", "TOTALDEMAND"]].astype(float)

    start, end = calendar_day_window(day, 5)
    df = df[df["SETTLEMENTDATE"].between(start, end)]
    df = df.drop_duplicates("SETTLEMENTDATE").sort_values("SETTLEMENTDATE")
    check_interval_count(df, "SETTLEMENTDATE", INTERVALS_5MIN, "Region price/demand")
    return df


def fetch_units(day, daily_zips, qld_duids):
    """5-minute MW (INITIALMW) for every QLD1 generating unit and battery."""
    df = pd.concat([read_nemweb_table(p, "DUNIT", "", "3") for p in daily_zips])
    df = df[(df["INTERVENTION"] == "0") & (df["DUID"].isin(qld_duids))]
    df = df[["SETTLEMENTDATE", "DUID", "INITIALMW"]].copy()
    df["SETTLEMENTDATE"] = to_brisbane_time(df["SETTLEMENTDATE"])
    df["INITIALMW"] = df["INITIALMW"].astype(float)

    start, end = calendar_day_window(day, 5)
    df = df[df["SETTLEMENTDATE"].between(start, end)]
    df = df.drop_duplicates(["SETTLEMENTDATE", "DUID"]).sort_values(["SETTLEMENTDATE", "DUID"])
    log.info("Units: %d QLD1 DUIDs found in DUNIT (of %d QLD1 DUIDs in the registration list)",
             df["DUID"].nunique(), len(qld_duids))
    check_interval_count(df, "SETTLEMENTDATE", INTERVALS_5MIN, "Unit generation")
    return df


def fetch_rooftop(day):
    """QLD1 30-minute rooftop PV estimate (MW), type MEASUREMENT."""
    zips = sorted(RAW_DIR.glob("PUBLIC_ROOFTOP_PV_ACTUAL_MEASUREMENT_*.zip"))
    if not zips:
        raise FileNotFoundError(f"No rooftop PV zips found in {RAW_DIR}")
    df = pd.concat([read_nemweb_table(p, "ROOFTOP", "ACTUAL", "2") for p in zips])
    df = df[(df["REGIONID"] == REGION) & (df["TYPE"] == "MEASUREMENT")]
    df = df[["INTERVAL_DATETIME", "REGIONID", "POWER", "QI", "LASTCHANGED"]].copy()
    df["INTERVAL_DATETIME"] = to_brisbane_time(df["INTERVAL_DATETIME"])
    df[["POWER", "QI"]] = df[["POWER", "QI"]].astype(float)

    start, end = calendar_day_window(day, 30)
    df = df[df["INTERVAL_DATETIME"].between(start, end)]
    # If an interval appears in more than one file, keep the most recently updated value.
    df = (df.sort_values("LASTCHANGED")
            .drop_duplicates("INTERVAL_DATETIME", keep="last")
            .sort_values("INTERVAL_DATETIME")
            .drop(columns="LASTCHANGED"))
    check_interval_count(df, "INTERVAL_DATETIME", INTERVALS_30MIN, "Rooftop PV")
    return df


def load_unit_lookup():
    """QLD1 rows of AEMO's registration list: which DUID is solar, battery, coal, ..."""
    path = RAW_DIR / REGISTRATION_FILE
    if not path.exists():
        raise FileNotFoundError(f"Registration list not found: {path}")
    df = pd.read_excel(path, sheet_name=REGISTRATION_SHEET)
    df.columns = [str(c).strip() for c in df.columns]
    # AEMO's labels have stray spaces, e.g. "Scheduled " vs "Scheduled".
    # Strip text values only; numbers in mixed columns are left untouched.
    df = df.map(lambda v: v.strip() if isinstance(v, str) else v)

    df = df[(df["Region"] == REGION) & df["DUID"].notna() & (df["DUID"] != "-")]
    df = df.rename(columns={
        "DUID": "duid",
        "Station Name": "station_name",
        "Dispatch Type": "dispatch_type",
        "Classification": "classification",
        "Fuel Source - Primary": "fuel_source_primary",
        "Fuel Source - Descriptor": "fuel_source_descriptor",
        "Technology Type - Primary": "technology_type_primary",
        "Technology Type - Descriptor": "technology_type_descriptor",
        "Reg Cap generation (MW)": "reg_cap_generation_mw",
    })
    df = df[["duid", "station_name", "dispatch_type", "classification", "fuel_source_primary",
             "fuel_source_descriptor", "technology_type_primary", "technology_type_descriptor",
             "reg_cap_generation_mw"]]
    duplicates = df["duid"].duplicated().sum()
    if duplicates:
        log.warning("Registration list: %d duplicate DUID rows dropped", duplicates)
        df = df.drop_duplicates("duid")
    log.info("Registration list: %d QLD1 DUIDs", len(df))
    return df


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def yesterday_brisbane():
    return datetime.now(ZoneInfo(TZ)).date() - timedelta(days=1)


def main():
    parser = argparse.ArgumentParser(description="Extract one day of QLD1 data from NEMWEB zips.")
    parser.add_argument("--date", type=date.fromisoformat, default=yesterday_brisbane(),
                        help="Calendar day in Brisbane time, YYYY-MM-DD (default: yesterday)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")

    day = args.date
    log.info("Fetching QLD1 data for %s (Brisbane calendar day) from %s", day, RAW_DIR)

    lookup = load_unit_lookup()
    daily_zips = daily_zip_paths(day)
    outputs = {
        f"qld_region_5min_{day}.csv": fetch_region(day, daily_zips),
        f"qld_units_5min_{day}.csv": fetch_units(day, daily_zips, set(lookup["duid"])),
        f"qld_rooftop_pv_30min_{day}.csv": fetch_rooftop(day),
        "qld_unit_lookup.csv": lookup,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, df in outputs.items():
        df.to_csv(OUT_DIR / name, index=False)
        log.info("Saved %s (%d rows)", OUT_DIR / name, len(df))
    log.info("Done.")


if __name__ == "__main__":
    main()
