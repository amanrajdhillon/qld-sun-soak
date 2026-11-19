"""One-time backfill: run fetch -> clean for every day in a date range.

Meant to run in GitHub Actions (.github/workflows/backfill.yml), but works locally too:
    .\\.venv\\Scripts\\python.exe src\\backfill.py --start 2026-11-15 --end 2026-11-17

- Days already in daily_metrics.csv are skipped, so re-running just fills the gaps
  (use --redo to process them again).
- A day that fails is logged and the run carries on; the summary at the end lists the
  failed days and the exit code is 1, so the GitHub job shows a red cross.
- The registration list is downloaded once per run (today's list is used for every day,
  so units that have since left the list show up as 'active unit not in list' warnings).
"""

import argparse
import logging
import shutil
import time as clock
from datetime import date, timedelta

import clean
import fetch
import storage

FIRST_DAY_WITH_ALL_SOURCES = date(2025, 10, 30)   # rooftop PV archive starts 30 Oct 2025 (checked 2026-11-19)

# Days AEMO never fully published. They fail validation every time, so they're skipped
# (with a log line) instead of turning every re-run red. Use --redo to try them again.
KNOWN_AEMO_GAPS = {
    date(2026, 3, 10): "rooftop PV missing 16:30-19:30 in both MEASUREMENT and SATELLITE (checked 2026-11-20)",
}

log = logging.getLogger("backfill")


def days_between(start, end):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def done_days():
    if not storage.exists(clean.METRICS_NAME):
        return set()
    return set(storage.load_csv(clean.METRICS_NAME)["date"])


def remove_interim(day):
    """The per-day interim CSVs are scratch work; delete them so a long run doesn't fill the disk."""
    for name in (f"qld_region_5min_{day}.csv", f"qld_units_5min_{day}.csv", f"qld_rooftop_pv_30min_{day}.csv"):
        (fetch.OUT_DIR / name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Backfill a range of days (fetch + clean).")
    parser.add_argument("--start", type=date.fromisoformat, default=FIRST_DAY_WITH_ALL_SOURCES)
    parser.add_argument("--end", type=date.fromisoformat, default=fetch.yesterday_brisbane())
    parser.add_argument("--redo", action="store_true", help="also re-process days that are already done")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    days = list(days_between(args.start, args.end))
    skip = set() if args.redo else done_days()
    gaps = [] if args.redo else [d for d in days if d in KNOWN_AEMO_GAPS]
    for day in gaps:
        log.info("Skipping %s: known AEMO data gap (%s)", day, KNOWN_AEMO_GAPS[day])
    todo = [d for d in days if d.isoformat() not in skip and d not in gaps]
    log.info("Backfill %s .. %s: %d days, %d already done, %d known gaps, %d to process; saving to %s",
             args.start, args.end, len(days), len(days) - len(todo) - len(gaps), len(gaps), len(todo),
             storage.describe())
    if not todo:
        log.info("Nothing to do.")
        return

    registration = fetch.get_registration_list()
    fetch.archive_registration(registration)
    unit_lookup = fetch.load_unit_lookup(registration)

    failed, started = {}, clock.time()
    for i, day in enumerate(todo, start=1):
        log.info("===== Day %d/%d: %s =====", i, len(todo), day)
        try:
            fetch.fetch_day(day, registration, archive=True, archive_registration_snapshot=False,
                            unit_lookup=unit_lookup)
            clean.clean_day(day)
        except Exception as error:      # one bad day must not stop the other 380
            log.error("Day %s FAILED: %s: %s", day, type(error).__name__, error)
            failed[day] = f"{type(error).__name__}: {error}"
        finally:
            remove_interim(day)

    minutes = (clock.time() - started) / 60
    free_gb = shutil.disk_usage(fetch.RAW_DIR.parent).free / 1e9 if fetch.RAW_DIR.exists() else float("nan")
    log.info("Backfill finished in %.1f min: %d ok, %d failed (%.1f GB disk free)",
             minutes, len(todo) - len(failed), len(failed), free_gb)
    for day, reason in failed.items():
        log.error("  failed %s -> %s", day, reason)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
