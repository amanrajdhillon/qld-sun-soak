"""Get one day of Queensland (QLD1) data from NEMWEB and AEMO.

Downloads the files it needs into data/raw/ (re-using any already there), keeps only
QLD1, and saves four small CSVs into data/interim/. It does NOT group by fuel type or
compute metrics; that is clean.py's job.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe src\\fetch.py                      # yesterday (Brisbane)
    .\\.venv\\Scripts\\python.exe src\\fetch.py --date 2026-10-18
    .\\.venv\\Scripts\\python.exe src\\fetch.py --archive-raw        # also copy raw files to storage raw/

Where the files come from (checked on nemweb.com.au, 2026-11-19):
- PUBLIC_DAILY (one zip per market day): Reports/Current/Daily_Reports/ for ~60 days, then
  Reports/Archive/Daily_Reports/PUBLIC_DAILY_YYYYMM01.zip, a monthly bundle of the same daily zips.
- Rooftop PV MEASUREMENT: Reports/Current/ROOFTOP_PV/ACTUAL/ holds one small zip per
  half-hour for ~2 weeks; Reports/Archive/ROOFTOP_PV/ACTUAL/ holds weekly bundles of them.
- Registration list (unit -> fuel type): aemo.com.au, downloaded fresh on every run.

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
import re
import time as clock
import zipfile
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

import storage

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
ARCHIVE_DIR = RAW_DIR / "archive"        # monthly / weekly NEMWEB bundles
ROOFTOP_DIR = RAW_DIR / "rooftop"        # half-hourly rooftop PV files
OUT_DIR = PROJECT_ROOT / "data" / "interim"

REGION = "QLD1"
TZ = "Australia/Brisbane"            # NEM time = AEST (UTC+10), no daylight saving
INTERVALS_5MIN = 288                 # 24 h x 12 per hour
INTERVALS_30MIN = 48
NEM_TIME_FORMAT = "%Y/%m/%d %H:%M:%S"
REGISTRATION_FILE = "NEM Registration and Exemption List.xlsx"
REGISTRATION_SHEET = "PU and Scheduled Loads"

NEMWEB = "https://nemweb.com.au/Reports"
CURRENT_DAILY = f"{NEMWEB}/Current/Daily_Reports/"
ARCHIVE_DAILY = f"{NEMWEB}/Archive/Daily_Reports/"
CURRENT_ROOFTOP = f"{NEMWEB}/Current/ROOFTOP_PV/ACTUAL/"
ARCHIVE_ROOFTOP = f"{NEMWEB}/Archive/ROOFTOP_PV/ACTUAL/"
ROOFTOP_PREFIX = "PUBLIC_ROOFTOP_PV_ACTUAL_MEASUREMENT_"
REGISTRATION_URL = ("https://www.aemo.com.au/-/media/files/electricity/nem/participant_information/"
                    "nem-registration-and-exemption-list.xlsx")

HTTP = requests.Session()
HTTP.headers["User-Agent"] = "qld-grid-pulse/0.1 (portfolio data pipeline)"
RETRIES = 3

log = logging.getLogger("fetch")


# ---------------------------------------------------------------------------
# Downloading (protection relay: retry a few times, then stop with a clear error)
# ---------------------------------------------------------------------------
def with_retries(action, what):
    """Run action(); retry network errors up to RETRIES times. A 404 means 'not there'."""
    for attempt in range(1, RETRIES + 1):
        try:
            return action()
        except requests.HTTPError as error:
            if error.response is not None and error.response.status_code == 404:
                raise FileNotFoundError(f"{what}: not found on the server") from None
            failure = error
        except requests.RequestException as error:
            failure = error
        if attempt < RETRIES:
            log.warning("%s failed (%s); retry %d of %d in %d s", what, failure, attempt, RETRIES - 1, 10 * attempt)
            clock.sleep(10 * attempt)
    raise ConnectionError(f"{what} failed after {RETRIES} attempts: {failure}")


@lru_cache(maxsize=None)
def list_folder(url):
    """Names of the .zip files in a NEMWEB folder listing (cached for the run)."""
    def get():
        response = HTTP.get(url, timeout=60)
        response.raise_for_status()
        return response.text
    html = with_retries(get, f"Listing {url}")
    return sorted({href.rsplit("/", 1)[-1] for href in re.findall(r'href="([^"]+\.zip)"', html, flags=re.I)})


def download(url, dest, quiet=False):
    """Download url to dest via a .part file, so a broken download never looks complete."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    def get():
        with HTTP.get(url, timeout=120, stream=True) as response:
            response.raise_for_status()
            with open(part, "wb") as f:
                for chunk in response.iter_content(chunk_size=1 << 20):
                    f.write(chunk)
        part.replace(dest)

    with_retries(get, f"Download {dest.name}")
    log.log(logging.DEBUG if quiet else logging.INFO, "Downloaded %s (%.1f MB)", dest.name, dest.stat().st_size / 1e6)
    return dest


def cached_or_download(url, dest, quiet=False):
    return dest if dest.exists() else download(url, dest, quiet)


def get_daily_zip(market_day):
    """PUBLIC_DAILY zip for one market day: local cache, else NEMWEB Current, else Archive."""
    prefix = f"PUBLIC_DAILY_{market_day:%Y%m%d}0000_"
    cached = sorted(RAW_DIR.glob(prefix + "*.zip"))
    if cached:
        return cached[-1]

    current = [n for n in list_folder(CURRENT_DAILY) if n.startswith(prefix)]
    if current:
        return download(CURRENT_DAILY + current[-1], RAW_DIR / current[-1])

    bundle_name = f"PUBLIC_DAILY_{market_day:%Y%m}01.zip"
    if bundle_name in list_folder(ARCHIVE_DAILY):
        bundle = cached_or_download(ARCHIVE_DAILY + bundle_name, ARCHIVE_DIR / bundle_name)
        with zipfile.ZipFile(bundle) as zf:
            members = sorted(n for n in zf.namelist() if Path(n).name.startswith(prefix))
            if members:
                dest = RAW_DIR / Path(members[-1]).name
                dest.write_bytes(zf.read(members[-1]))
                log.info("Extracted %s from %s", dest.name, bundle_name)
                return dest

    raise FileNotFoundError(
        f"PUBLIC_DAILY for market day {market_day} is not on NEMWEB (Current or Archive). "
        "A market day's file is published at about 04:05 the next morning.")


def get_rooftop_zips(day):
    """Rooftop PV files covering calendar day `day`: Current half-hourly files while they
    are still there, otherwise the weekly Archive bundle(s)."""
    first = datetime.combine(day, time(0, 0))
    last = first + timedelta(days=1, hours=1)
    current = []
    for name in list_folder(CURRENT_ROOFTOP):
        match = re.fullmatch(re.escape(ROOFTOP_PREFIX) + r"(\d{14})_\d+\.zip", name)
        if match and first <= datetime.strptime(match.group(1), "%Y%m%d%H%M%S") <= last:
            current.append(name)
    if len(current) >= INTERVALS_30MIN:
        paths = [cached_or_download(CURRENT_ROOFTOP + n, ROOFTOP_DIR / n, quiet=True) for n in current]
        log.info("Rooftop PV: %d half-hourly files from NEMWEB Current", len(paths))
        return paths

    weekly = []
    for name in list_folder(ARCHIVE_ROOFTOP):
        match = re.fullmatch(re.escape(ROOFTOP_PREFIX) + r"(\d{8})\.zip", name)
        # A weekly bundle starting on S covers S ... S+6; the next one may hold the interval ending 00:00.
        if match and day - timedelta(days=7) < datetime.strptime(match.group(1), "%Y%m%d").date() <= day + timedelta(days=1):
            weekly.append(name)
    if weekly:
        return [cached_or_download(ARCHIVE_ROOFTOP + n, ARCHIVE_DIR / n) for n in weekly]

    raise FileNotFoundError(f"Rooftop PV for {day} is not on NEMWEB (Current or Archive)")


def get_registration_list():
    """Always download a fresh copy: new units register often. A failure stops the run."""
    return download(REGISTRATION_URL, RAW_DIR / REGISTRATION_FILE)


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
        raise ValueError(f"Table {table}.{sub_table} v{version} not found in {Path(zip_path).name}")
    log.info("Read %s.%s v%s from %s: %d rows", table, sub_table, version, Path(zip_path).name, len(rows))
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


def fetch_units(day, daily_zips, qld_duids, all_duids):
    """5-minute MW (INITIALMW) for every QLD1 generating unit and battery."""
    df = pd.concat([read_nemweb_table(p, "DUNIT", "", "3") for p in daily_zips])
    df = df[df["INTERVENTION"] == "0"].copy()
    df["INITIALMW"] = df["INITIALMW"].astype(float)

    # Protection relay: units in dispatch that AEMO's list doesn't know at all (any region).
    # Most are placeholders that never run (demand response, ancillary-only, etc.), so only
    # units that actually produced or consumed power get a WARNING.
    unknown = df[~df["DUID"].isin(all_duids)]
    peak_mw = unknown.groupby("DUID")["INITIALMW"].agg(lambda s: s.abs().max())
    active = peak_mw[peak_mw > 0].sort_values(ascending=False)
    if len(active):
        log.warning("%d active unit(s) are not in AEMO's registration list (any region), so they're "
                    "missing from the fuel mix: %s", len(active),
                    ", ".join(f"{duid} (max {mw:.1f} MW)" for duid, mw in active.items()))
    log.info("%d other unlisted units had zero output all day (ignored)", len(peak_mw) - len(active))

    df = df[df["DUID"].isin(qld_duids)]
    df = df[["SETTLEMENTDATE", "DUID", "INITIALMW"]].copy()
    df["SETTLEMENTDATE"] = to_brisbane_time(df["SETTLEMENTDATE"])

    start, end = calendar_day_window(day, 5)
    df = df[df["SETTLEMENTDATE"].between(start, end)]
    df = df.drop_duplicates(["SETTLEMENTDATE", "DUID"]).sort_values(["SETTLEMENTDATE", "DUID"])
    log.info("Units: %d QLD1 DUIDs found in DUNIT (of %d QLD1 DUIDs in the registration list)",
             df["DUID"].nunique(), len(qld_duids))
    check_interval_count(df, "SETTLEMENTDATE", INTERVALS_5MIN, "Unit generation")
    return df


def fetch_rooftop(day, rooftop_zips):
    """QLD1 30-minute rooftop PV estimate (MW), type MEASUREMENT."""
    df = pd.concat([read_nemweb_table(p, "ROOFTOP", "ACTUAL", "2") for p in rooftop_zips])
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


def load_unit_lookup(path):
    """AEMO's registration list -> (QLD1 lookup table, set of every DUID in any region)."""
    df = pd.read_excel(path, sheet_name=REGISTRATION_SHEET)
    df.columns = [str(c).strip() for c in df.columns]
    # AEMO's labels have stray spaces, e.g. "Scheduled " vs "Scheduled".
    # Strip text values only; numbers in mixed columns are left untouched.
    df = df.map(lambda v: v.strip() if isinstance(v, str) else v)
    df = df[df["DUID"].notna() & (df["DUID"] != "-")]
    all_duids = set(df["DUID"])

    df = df[df["Region"] == REGION]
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
    log.info("Registration list: %d QLD1 DUIDs (%d in all regions)", len(df), len(all_duids))
    return df, all_duids


# ---------------------------------------------------------------------------
# Raw archive (only in blob mode: copies the raw inputs to <container>/raw/...)
# ---------------------------------------------------------------------------
def archive_raw(daily_zips, rooftop_zips, registration_path=None):
    if storage.backend() != "blob":
        log.info("Raw archive skipped: local backend, raw files are already in %s", RAW_DIR)
        return
    files = ([(p, "raw/daily") for p in daily_zips] + [(p, "raw/rooftop") for p in rooftop_zips])
    for path, folder in files:
        if not storage.exists(path.name, folder):     # each raw file is uploaded once
            storage.save_file(path, path.name, folder)
    if registration_path is not None:
        archive_registration(registration_path)


def archive_registration(registration_path):
    """One registration-list snapshot per month (overwritten during the month)."""
    if storage.backend() == "blob":
        storage.save_file(registration_path, f"{date.today():%Y-%m}.xlsx", "raw/registration")


# ---------------------------------------------------------------------------
# One day, end to end
# ---------------------------------------------------------------------------
def fetch_day(day, registration_path, archive=False, archive_registration_snapshot=True, unit_lookup=None):
    """Download (if needed) and extract one calendar day. Returns the paths of the raw files used.
    unit_lookup: an already-loaded (lookup, all_duids) pair, so a backfill reads the Excel file once."""
    lookup, all_duids = unit_lookup or load_unit_lookup(registration_path)
    daily_zips = [get_daily_zip(day - timedelta(days=1)), get_daily_zip(day)]
    rooftop_zips = get_rooftop_zips(day)

    outputs = {
        f"qld_region_5min_{day}.csv": fetch_region(day, daily_zips),
        f"qld_units_5min_{day}.csv": fetch_units(day, daily_zips, set(lookup["duid"]), all_duids),
        f"qld_rooftop_pv_30min_{day}.csv": fetch_rooftop(day, rooftop_zips),
        "qld_unit_lookup.csv": lookup,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, df in outputs.items():
        df.to_csv(OUT_DIR / name, index=False)
        log.info("Saved %s (%d rows)", OUT_DIR / name, len(df))

    if archive:
        archive_raw(daily_zips, rooftop_zips, registration_path if archive_registration_snapshot else None)
    return daily_zips, rooftop_zips


def yesterday_brisbane():
    return datetime.now(ZoneInfo(TZ)).date() - timedelta(days=1)


def main():
    parser = argparse.ArgumentParser(description="Download and extract one day of QLD1 data from NEMWEB.")
    parser.add_argument("--date", type=date.fromisoformat, default=yesterday_brisbane(),
                        help="Calendar day in Brisbane time, YYYY-MM-DD (default: yesterday)")
    parser.add_argument("--archive-raw", action="store_true",
                        help="Also copy the raw files used to storage raw/ (blob mode only)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")

    log.info("Fetching QLD1 data for %s (Brisbane calendar day)", args.date)
    fetch_day(args.date, get_registration_list(), archive=args.archive_raw)
    log.info("Done.")


if __name__ == "__main__":
    main()
