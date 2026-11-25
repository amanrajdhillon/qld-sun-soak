"""Turn one day's metrics into plain-English facts and a short headline.

Two steps, kept separate on purpose:
    daily_facts(metrics, day)  -> a small dict of numbers and comparisons (JSON-ready)
    template_headline(facts)   -> 2-3 sentences built from those facts
The planned LLM upgrade (option B) will take the SAME facts dict as input, and
template_headline stays as the fallback if the LLM's numbers don't check out.

Try it (prints headlines for the given days, or the latest day):
    .\\.venv\\Scripts\\python.exe src\\summary.py 2026-11-23 2026-09-27
"""

import sys

import pandas as pd

BASELINE_DAYS = 7          # compare with the average of the previous 7 days in the data
MIN_BASELINE_DAYS = 3      # fewer earlier days than this -> no comparison (start of the history)
NOTABLE_GAP_DAYS = 14      # only say "lowest since <date>" if that date is at least this long ago
MIN_RECORD_HISTORY = 30    # no "lowest since…" claims until there are this many earlier days
CLOSE_PCT = 3.0            # within +/-3% of the baseline counts as "about the same"


# ---------------------------------------------------------------------------
# Facts: numbers only, no wording
# ---------------------------------------------------------------------------
def _baseline(history, column):
    """Average of the previous BASELINE_DAYS days (or None if there's too little history)."""
    recent = history.tail(BASELINE_DAYS)
    if len(recent) < MIN_BASELINE_DAYS:
        return None
    return round(float(recent[column].mean()), 1)


def _record_since(history, column, value, lowest):
    """Most recent earlier date that was at least as extreme as today, or 'first' if none ever was."""
    earlier = history[history[column] <= value] if lowest else history[history[column] >= value]
    if earlier.empty:
        return "first"
    return earlier["date"].iloc[-1].date().isoformat()


def daily_facts(metrics, day):
    """Facts for one day. `metrics` is daily_metrics.csv as a DataFrame; `day` is 'YYYY-MM-DD'."""
    metrics = metrics.copy()
    metrics["date"] = pd.to_datetime(metrics["date"])
    metrics = metrics.sort_values("date")
    day = pd.Timestamp(day)
    row = metrics.loc[metrics["date"] == day].iloc[0]
    history = metrics[metrics["date"] < day]

    def metric(column, lowest):
        value = round(float(row[column]), 1)
        return {
            "value": value,
            "baseline_7day_avg": _baseline(history, column),
            "record_since": (_record_since(history, column, value, lowest)
                             if len(history) >= MIN_RECORD_HISTORY else None),
        }

    return {
        "date": day.date().isoformat(),
        "history_start": metrics["date"].iloc[0].date().isoformat(),
        "min_demand_mw": metric("min_demand_mw", lowest=True),
        "min_demand_time": pd.Timestamp(row["min_demand_time"]).strftime("%H:%M"),
        "pct_intervals_price_le_0": metric("pct_intervals_price_le_0", lowest=False),
        "n_intervals_price_le_0": int(row["n_intervals_price_le_0"]),
        "n_intervals": int(row["n_intervals"]),
        "solar_share_pct": metric("solar_share_pct", lowest=False),
        "battery_charge_mwh": metric("battery_charge_mwh", lowest=False),
        "battery_discharge_mwh": round(float(row["battery_discharge_mwh"]), 1),
    }


# ---------------------------------------------------------------------------
# Words: the template headline
# ---------------------------------------------------------------------------
def _long_date(iso):
    d = pd.Timestamp(iso)
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}"


def _short_date(iso):
    d = pd.Timestamp(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


def clock(hhmm):
    t = pd.Timestamp(f"2000-01-01 {hhmm}")
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def compare(m, unit=""):
    """'4% below the previous week's average', 'about the same as …', or '' with no baseline."""
    base = m["baseline_7day_avg"]
    if not base:
        return ""
    change = 100 * (m["value"] - base) / base
    if abs(change) < CLOSE_PCT:
        return "about the same as the previous week's average"
    return f"{abs(change):.0f}% {'below' if change < 0 else 'above'} the previous week's average"


def _notable(m, facts, word):
    """', the lowest since 3 Oct 2026' when it's worth saying; '' otherwise."""
    since = m["record_since"]
    if since is None:
        return ""
    if since == "first":
        return f", the {word} since our records began on {_short_date(facts['history_start'])}"
    if (pd.Timestamp(facts["date"]) - pd.Timestamp(since)).days >= NOTABLE_GAP_DAYS:
        return f", the {word} since {_short_date(since)}"
    return ""


def template_headline(facts):
    d = facts["min_demand_mw"]
    vs = compare(d)
    s1 = (f"On {_long_date(facts['date'])}, Queensland's demand bottomed out at "
          f"{d['value']:,.0f} MW at {clock(facts['min_demand_time'])}"
          f"{' (' + vs + ')' if vs else ''}{_notable(d, facts, 'lowest')}.")

    n = facts["n_intervals_price_le_0"]
    if n == 0:
        price = "the price never fell to $0 or below"
    else:
        price = (f"the price was at or below $0 for {n} of the day's {facts['n_intervals']} five-minute "
                 f"periods ({facts['pct_intervals_price_le_0']['value']:.0f}%)")
    s = facts["solar_share_pct"]
    s2 = (f"Solar supplied {s['value']:.0f}% of the day's electricity"
          f"{_notable(s, facts, 'highest share')}, and {price}.")

    b = facts["battery_charge_mwh"]
    s3 = (f"Batteries stored {b['value']:,.0f} MWh and gave back "
          f"{facts['battery_discharge_mwh']:,.0f} MWh{_notable(b, facts, 'most stored')}.")
    return " ".join([s1, s2, s3])


if __name__ == "__main__":
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
    import storage

    metrics = storage.load_csv("daily_metrics.csv")
    days = sys.argv[1:] or [metrics["date"].max()]
    for day in days:
        print(f"--- {day}\n{template_headline(daily_facts(metrics, day))}\n")
