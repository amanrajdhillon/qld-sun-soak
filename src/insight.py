"""Monthly summary of the daily metrics: the numbers behind the README's key insight.

Reads daily_metrics.csv through storage.py (local or Blob, per STORAGE_BACKEND) and prints
one row per month, so the README figures are reproducible rather than copied by hand.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe src\\insight.py           # print the table
    .\\.venv\\Scripts\\python.exe src\\insight.py --chart   # also save docs/insight_monthly.png
The chart needs matplotlib (requirements-dev.txt, laptop only; not installed on Azure).
"""

import argparse
from pathlib import Path

import pandas as pd

import storage

CHART_PATH = Path(__file__).resolve().parent.parent / "docs" / "insight_monthly.png"
FULL_MONTH_MIN_DAYS = 28        # fewer days than this = partial month (hatched in the chart)


def monthly_summary(daily):
    daily = daily.copy()
    daily["month"] = pd.to_datetime(daily["date"]).dt.to_period("M")
    g = daily.groupby("month")
    out = pd.DataFrame({
        "days": g.size(),
        # Share of ALL intervals in the month (not an average of daily %), so each interval counts once.
        "pct_price_le_0": 100 * g["n_intervals_price_le_0"].sum() / g["n_intervals"].sum(),
        "pct_price_lt_0": 100 * g["n_intervals_price_lt_0"].sum() / g["n_intervals"].sum(),
        "min_trough_mw": g["min_demand_mw"].min(),
        "avg_trough_mw": g["min_demand_mw"].mean(),
        # Energy-weighted solar share: solar MWh / supply MWh over the whole month.
        "solar_share_pct": (g.apply(lambda d: (d["solar_share_pct"] * d["supply_mwh"]).sum())
                            / g["supply_mwh"].sum()),
        "batt_charge_mwh_per_day": g["battery_charge_mwh"].mean(),
        "batt_discharge_mwh_per_day": g["battery_discharge_mwh"].mean(),
    })
    return out.round(1)


def matched_dates(daily):
    """Same dates, one year apart: day 1 .. latest day of the latest month, this year vs last year.

    Removes the season effect AND the partial-month effect (e.g. 1-23 Nov 2025 vs 1-23 Nov 2026).
    """
    dates = pd.to_datetime(daily["date"])
    last = dates.max()
    rows = {}
    for year in (last.year - 1, last.year):
        start, end = pd.Timestamp(year, last.month, 1), pd.Timestamp(year, last.month, last.day)
        d = daily[(dates >= start) & (dates <= end)]
        rows[year] = {
            "days": len(d),
            "pct_price_le_0": 100 * d["n_intervals_price_le_0"].sum() / d["n_intervals"].sum(),
            "batt_charge_mwh_per_day": d["battery_charge_mwh"].mean(),
            "avg_trough_mw": d["min_demand_mw"].mean(),
        }
    label = f"1-{last.day} {last.strftime('%b')}"
    return label, pd.DataFrame(rows).T.round(1)


def save_chart(monthly, matched, path=CHART_PATH):
    """Two panels on one month axis (never a dual y-axis): % of intervals <= $0, and battery charging.

    The two Novembers being compared are strong blue, other months pale; partial months hatched.
    """
    import matplotlib
    matplotlib.use("Agg")                     # draw to a file, no window
    import matplotlib.pyplot as plt

    BLUE, PALE, INK, MUTED, SURFACE = "#2a78d6", "#b9d3f2", "#0b0b0b", "#52514e", "#fcfcfb"
    labels = [m.strftime("%b\n%Y") if m.month in (1, 11) or i == 0 else m.strftime("%b")
              for i, m in enumerate(monthly.index)]
    highlight = [m.month == 11 for m in monthly.index]
    partial = [d < FULL_MONTH_MIN_DAYS for d in monthly["days"]]
    x = range(len(monthly))

    fig, axes = plt.subplots(2, 1, figsize=(9, 6.2), sharex=True, facecolor=SURFACE)
    panels = [
        ("pct_price_le_0", "Share of 5-min intervals at or below $0/MWh (%)", "{:.0f}%"),
        ("batt_charge_mwh_per_day", "Battery charging (MWh per day, monthly average)", "{:,.0f}"),
    ]
    for ax, (col, title, fmt) in zip(axes, panels):
        values = monthly[col]
        bars = ax.bar(x, values, width=0.72, edgecolor=SURFACE, linewidth=2,
                      color=[BLUE if h else PALE for h in highlight])
        for bar, is_partial in zip(bars, partial):
            if is_partial:
                bar.set_hatch("///")
                bar.set_edgecolor(MUTED)
                bar.set_linewidth(0.6)
        for i, (v, h) in enumerate(zip(values, highlight)):   # direct labels on the compared bars only
            if h:
                ax.annotate(fmt.format(v), (i, v), xytext=(0, 3), textcoords="offset points",
                            ha="center", va="bottom", fontsize=10, fontweight="bold", color=INK)
        ax.set_title(title, loc="left", fontsize=11, color=INK, pad=8)
        ax.set_facecolor(SURFACE)
        ax.grid(axis="y", color="#e4e3df", linewidth=0.8)
        ax.set_axisbelow(True)
        ax.set_ylim(0, values.max() * 1.18)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color("#c9c8c3")
        ax.tick_params(colors=MUTED, length=0, labelsize=9)

    axes[1].set_xticks(list(x), labels)
    first, last = monthly.index[0], monthly.index[-1]
    label, m = matched
    old, new = m.iloc[0], m.iloc[1]
    fig.suptitle("Queensland (QLD1): more battery charging, fewer zero/negative-price intervals",
                 x=0.012, ha="left", fontsize=13, fontweight="bold", color=INK)
    fig.text(0.012, 0.012,
             f"Blue = {last.strftime('%B')} {last.year - 1} vs {last.year}. Hatched = partial month "
             f"({first.strftime('%b %Y')}: {monthly['days'].iloc[0]} days, "
             f"{last.strftime('%b %Y')}: {monthly['days'].iloc[-1]} days).\n"
             f"Same dates ({label}) in both years: intervals at or below $0 {old['pct_price_le_0']:.0f}% -> "
             f"{new['pct_price_le_0']:.0f}%, battery charging {old['batt_charge_mwh_per_day']:,.0f} -> "
             f"{new['batt_charge_mwh_per_day']:,.0f} MWh/day.\n"
             "Source: AEMO NEMWEB (Daily Reports, Rooftop PV Actual), processed by QLD Grid Pulse.",
             fontsize=8.5, color=MUTED, va="bottom")
    fig.tight_layout(rect=(0, 0.085, 1, 0.97))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(fig)
    print(f"\nChart saved: {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--chart", action="store_true", help="also save docs/insight_monthly.png")
    args = parser.parse_args()

    daily = storage.load_csv("daily_metrics.csv")
    print(f"Source: {storage.describe()} | {len(daily)} days, {daily['date'].min()} to {daily['date'].max()}\n")
    monthly = monthly_summary(daily)
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(monthly)
    matched = matched_dates(daily)
    print(f"\nSame dates, one year apart ({matched[0]}):")
    print(matched[1])
    if args.chart:
        save_chart(monthly, matched)
