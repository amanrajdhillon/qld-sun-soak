"""Turn one day's metrics into plain-English facts and a short headline.

Two steps, kept separate on purpose:
    daily_facts(metrics, day)  -> a small dict of numbers and comparisons (JSON-ready)
    template_headline(facts)   -> a bold hook plus three bullets (Markdown) built from those facts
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
HOME_KWH_PER_DAY = 15.0    # a median household uses about 15 kWh per day according to the Queensland household grid use in 2025, Energy Consumers Australia (24 Jun 2026), from smart meter data for about 1.1 million homes.
BRIEF_INTERVALS = 12       # under 1 hour (12 x 5 min) at or below $0 = brief dips, not worth an hours figure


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
        "n_intervals_price_lt_0": int(row["n_intervals_price_lt_0"]),
        "n_intervals_price_le_0": int(row["n_intervals_price_le_0"]),
        "n_intervals": int(row["n_intervals"]),
        "solar_share_pct": metric("solar_share_pct", lowest=False),
        "battery_charge_mwh": metric("battery_charge_mwh", lowest=False),
        "battery_discharge_mwh": round(float(row["battery_discharge_mwh"]), 1),
        "homes_powered": int(round(float(row["battery_discharge_mwh"]) * 1000 / HOME_KWH_PER_DAY)),
        "home_kwh_per_day": HOME_KWH_PER_DAY,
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

def duration(n):
    """Turn a count of 5-minute intervals into words, e.g. 48 -> '4 hours'."""
    minutes = n * 5
    if minutes < 60:
        return f"{minutes} minutes"
    half_hours = int(minutes / 30 + 0.5)
    hours = half_hours / 2
    if hours == 1:
        return "1 hour"
    return f"{hours:g} hours"


def compare(m):
    """'4% lower than last week's average', 'about the same as last week', or '' with no baseline."""
    base = m["baseline_7day_avg"]
    if not base:
        return ""
    change = 100 * (m["value"] - base) / base
    if abs(change) < CLOSE_PCT:
        return "about the same as last week"
    return f"{abs(change):.0f}% {'lower' if change < 0 else 'higher'} than last week's average"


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


def headline_parts(facts):
    """The headline as plain sentences: (hook, [demand, price, battery]), no Markdown.

    template_headline() joins them for the terminal; the dashboard adds its own icons.
    """
    # Hook: the day's solar share
    s = facts["solar_share_pct"]
    hook = (f"Solar supplied {s['value']:.0f}% of Queensland's electricity on "
            f"{_long_date(facts['date'])}{_notable(s, facts, 'highest share')}.")

    # Bullet 1: the demand low and how it compares with last week
    d = facts["min_demand_mw"]
    vs = compare(d)
    demand = (f"Grid demand hit its daily low of {d['value']:,.0f} MW at "
              f"{clock(facts['min_demand_time'])}{', ' + vs if vs else ''}"
              f"{_notable(d, facts, 'lowest')}.")

    # Bullet 2: zero or negative prices (four cases; under BRIEF_INTERVALS counts as brief dips)
    n_le = facts["n_intervals_price_le_0"]   # at or below $0
    n_lt = facts["n_intervals_price_lt_0"]   # strictly below $0
    if n_le == 0:
        price = "Power had a price all day because there wasn't enough spare solar to make it free."
    elif n_le < BRIEF_INTERVALS:
        price = "Power had a price almost all day, dipping to $0 or below only briefly."
    elif n_lt >= BRIEF_INTERVALS:
        price = (f"For {duration(n_le)} of the day there was so much spare solar that power was free, "
                 f"and for {duration(n_lt)} of that generators even paid to keep running.")
    else:
        price = f"For {duration(n_le)} of the day there was so much spare solar that power was free."

    # Bullet 3: batteries, with the homes figure rounded to the nearest 10,000.
    # "Released", not "sent back later": some discharge is energy stored the day before
    # (discharge can exceed charge) and some happens overnight, before the day's charging.
    b = facts["battery_charge_mwh"]
    homes = round(facts["homes_powered"], -4)
    battery = (f"Big batteries soaked up {b['value']:,.0f} MWh{_notable(b, facts, 'most stored')} "
               f"and released {facts['battery_discharge_mwh']:,.0f} MWh, "
               f"enough to run about {homes:,} Queensland homes for a day.")

    return hook, [demand, price, battery]


def template_headline(facts):
    """A bold one-line hook plus three bullets (Markdown), built only from the facts dict."""
    hook, bullets = headline_parts(facts)
    return f"**☀️ {hook}**\n\n" + "\n".join("- " + b for b in bullets)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")   # Windows terminals default to cp1252, which has no emoji
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
    import storage

    metrics = storage.load_csv("daily_metrics.csv")
    days = sys.argv[1:] or [metrics["date"].max()]
    for day in days:
        print(f"--- {day}\n{template_headline(daily_facts(metrics, day))}\n")
