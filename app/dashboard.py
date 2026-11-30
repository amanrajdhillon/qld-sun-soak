"""QLD Sun Soak dashboard (Milestone 3, local).

Reads clean.py's output through src/storage.py (local folder or Azure Blob, set by
STORAGE_BACKEND) and shows the four daily views.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe -m streamlit run app\\dashboard.py
"""

import base64
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))   # so we can import src/storage.py and src/summary.py
import storage  # noqa: E402
import summary  # noqa: E402

METRICS_NAME = "daily_metrics.csv"
CACHE_SECONDS = 3600   # re-read storage at most once an hour, so new days appear without a restart
TREND_DAYS = 14        # days shown in each card's small trend line

# One colour per meaning, used the same way in every chart:
#   solar = yellow, batteries = purple, demand and price = neutral slate,
#   red = ONLY "at or below $0", hydro (incl. pumped hydro) = blue.
SOLAR_FARM, ROOFTOP = "#e3b21b", "#f6dd6b"
ROOFTOP_FILL = "rgba(246, 221, 107, 0.35)"
NEUTRAL = "#6b7c92"                                  # readable on light and dark backgrounds
BATTERY_DISCHARGE, BATTERY_CHARGE = "#6a3fb5", "#b39ddb"
HYDRO = "#3a7dc9"
BELOW_ZERO = "#c0392b"

# Stacking order (bottom to top) and colours for the supply-mix chart.
SUPPLY_SERIES = [
    ("coal_mw", "Coal", "#8c7b6b"),
    ("gas_mw", "Gas", "#e8862a"),
    ("hydro_mw", "Hydro", HYDRO),
    ("wind_mw", "Wind", "#2fa39a"),
    ("other_mw", "Other", "#a6a6a6"),
    ("solar_utility_mw", "Solar farms", SOLAR_FARM),
    ("rooftop_pv_mw", "Rooftop solar", ROOFTOP),
]
CHART_CONFIG = {"displayModeBar": False}   # hide the zoom/pan toolbar: it overlaps titles on phones
GRID = "rgba(128, 128, 128, 0.18)"         # faint gridlines that work on light and dark backgrounds
CHART_LAYOUT = dict(height=400, margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified",
                    legend=dict(orientation="h", yanchor="top", y=-0.22, x=0),   # legend under the chart
                    font=dict(family="Inter, sans-serif"),
                    title_font=dict(family="Space Grotesk, sans-serif", size=17),
                    xaxis=dict(gridcolor=GRID), yaxis=dict(gridcolor=GRID, zerolinecolor=GRID))

# Header banner. A fixed dark "night sky" in both light and dark mode, with a sun arc
# that hints at the daily solar curve. st.html strips inline <svg> tags (and never runs
# scripts), so the two drawings go in as <img> tags holding the SVG as a data URL.
SUN_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
           '<circle cx="12" cy="12" r="4.5" fill="#f0c23a"/>'
           '<path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8'
           'M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8" stroke="#f0c23a" stroke-width="1.8" stroke-linecap="round"/></svg>')
ARC_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 60" preserveAspectRatio="none">'
           '<defs><linearGradient id="g" x1="0" x2="1">'
           '<stop offset="0" stop-color="#6a3fb5" stop-opacity="0"/>'
           '<stop offset="0.5" stop-color="#f0c23a" stop-opacity="0.55"/>'
           '<stop offset="1" stop-color="#6a3fb5" stop-opacity="0"/></linearGradient></defs>'
           '<path d="M0 60 C150 60 200 6 300 6 C400 6 450 60 600 60 Z" fill="url(#g)"/>'
           '<path d="M0 60 C150 60 200 6 300 6 C400 6 450 60 600 60" fill="none" stroke="#f0c23a" '
           'stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>')


def svg_url(svg):
    """An SVG drawing as a data URL, usable in <img src=...>."""
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


BANNER = f"""
<div style="background:#16243a;color:#eef2f7;border-radius:12px;padding:20px 22px 0;overflow:hidden">
  <div style="display:flex;align-items:center;gap:10px">
    <img src="{svg_url(SUN_SVG)}" width="32" height="32" alt="">
    <h1 style="margin:0;padding:0;font-family:'Space Grotesk',sans-serif;font-size:2rem;font-weight:700;color:#eef2f7">QLD Sun Soak</h1>
  </div>
  <p style="margin:8px 0 0;color:#c3cdd9;font-size:1rem;line-height:1.5">
    A daily recap of Queensland's power grid, showing how much electricity came from solar and how much energy grid-scale batteries stored to use later.</p>
  <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:12px;font-size:0.8rem">
    <span style="border:1px solid #3a4d68;border-radius:999px;padding:3px 10px">
      <span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:#5cc08c;margin-right:6px"></span>Updated daily from AEMO data</span>
    <span style="border:1px solid #3a4d68;border-radius:999px;padding:3px 10px">Queensland (NEM region QLD1)</span>
  </div>
  <img src="{svg_url(ARC_SVG)}" alt="" style="display:block;width:100%;height:56px;margin-top:10px">
</div>
"""

# ---------------------------------------------------------------------------
# Data loading: everything goes through storage.py (local folder or Azure Blob).
# ---------------------------------------------------------------------------
@st.cache_data(ttl=CACHE_SECONDS)
def load_metrics():
    if not storage.exists(METRICS_NAME):
        return None
    return storage.load_csv(METRICS_NAME)


@st.cache_data(ttl=CACHE_SECONDS)
def load_day(day):
    return storage.load_parquet(f"qld_5min_{day}.parquet")


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
def demand_chart(df):
    trough = df.loc[df["demand_mw"].idxmin()]
    fig = go.Figure()
    fig.add_scatter(x=df["interval_end"], y=df["rooftop_pv_mw"], name="Rooftop solar",
                    line=dict(color=SOLAR_FARM, width=1.5), fill="tozeroy", fillcolor=ROOFTOP_FILL)
    fig.add_scatter(x=df["interval_end"], y=df["demand_mw"], name="Grid demand",
                    line=dict(color=NEUTRAL, width=2.5))
    fig.add_scatter(x=[trough["interval_end"]], y=[trough["demand_mw"]], name="Lowest point", mode="markers",
                    marker=dict(size=12, color=NEUTRAL, line=dict(color="white", width=2)), showlegend=False)
    fig.add_annotation(x=trough["interval_end"], y=trough["demand_mw"], ax=0, ay=45, showarrow=True, arrowhead=0,
                       text=f"<b>Lowest: {trough['demand_mw']:,.0f} MW at "
                            f"{summary.clock(trough['interval_end'].strftime('%H:%M'))}</b>")
    fig.update_layout(title="Grid demand vs rooftop solar (MW)", **CHART_LAYOUT)
    return fig


def price_chart(df):
    low = df[df["price_aud_mwh"] <= 0]
    fig = go.Figure()
    fig.add_scatter(x=df["interval_end"], y=df["price_aud_mwh"], name="Price",
                    line=dict(color=NEUTRAL, width=2))
    if len(low):
        fig.add_scatter(x=low["interval_end"], y=low["price_aud_mwh"], name="At or below $0",
                        mode="markers", marker=dict(size=7, color=BELOW_ZERO))
    fig.add_hline(y=0, line=dict(color=BELOW_ZERO, dash="dash", width=1))
    fig.update_layout(title="Spot price ($/MWh)", **CHART_LAYOUT)
    return fig


def supply_chart(df):
    fig = go.Figure()
    for column, label, colour in SUPPLY_SERIES:
        fig.add_scatter(x=df["interval_end"], y=df[column], name=label, stackgroup="supply",
                        mode="lines", line=dict(width=0.5, color=colour), fillcolor=colour)
    fig.update_layout(title="Where the power came from (MW)", **CHART_LAYOUT)
    return fig


def battery_chart(df):
    fig = go.Figure()
    fig.add_bar(x=df["interval_end"], y=df["battery_discharge_mw"], name="Discharging",
                marker_color=BATTERY_DISCHARGE)
    fig.add_bar(x=df["interval_end"], y=-df["battery_charge_mw"], name="Charging",
                marker_color=BATTERY_CHARGE)
    fig.add_scatter(x=df["interval_end"], y=-df["scheduled_load_mw"], name="Pumped hydro pumping",
                    line=dict(color=HYDRO, dash="dot", width=2))
    fig.update_layout(title="Batteries: charging (−) and discharging (+), MW", barmode="relative",
                      bargap=0, **CHART_LAYOUT)
    return fig


# ---------------------------------------------------------------------------
# Card wording: each comparison is (delta, arrow, description), e.g.
# ("3% higher", "up", "than last week"). "Last week" = the average of the previous 7 days
# (summary.daily_facts). Each card keeps its meaning colour whatever the direction:
# higher demand isn't good or bad. (None, "off", None) when there's too little history.
LAST_WEEK_NOTE = "*Last week* means the average of the previous 7 days."
# ---------------------------------------------------------------------------
NO_CHANGE = (None, "off", None)


def pct_change(fact):
    """Percent change vs the previous 7-day average, in words."""
    base = fact["baseline_7day_avg"]
    if not base:
        return NO_CHANGE
    change = 100 * (fact["value"] - base) / base
    if abs(change) < summary.CLOSE_PCT:
        return "About the same", "off", "as last week"
    return (f"{abs(change):.0f}% {'higher' if change > 0 else 'lower'}", "up" if change > 0 else "down",
            "than last week")


def share_change(fact):
    """For a share that's already a %: show last week's value ('Down from 32%'), not '-6 pts'."""
    base = fact["baseline_7day_avg"]
    if base is None:
        return NO_CHANGE
    diff = round(fact["value"]) - round(base)
    if diff == 0:
        return "About the same", "off", f"as last week ({base:.0f}%)"
    return f"{'Up' if diff > 0 else 'Down'} from {base:.0f}%", "up" if diff > 0 else "down", "last week"


def hours_change(fact, n_today, n_intervals):
    """Time at or below $0 vs last week's daily average, in hours or minutes."""
    base = fact["baseline_7day_avg"]
    if base is None:
        return NO_CHANGE
    diff = n_today - round(base / 100 * n_intervals)     # in 5-minute intervals
    if diff == 0:
        return "About the same", "off", "as last week"
    return (f"{summary.duration(abs(diff))} {'more' if diff > 0 else 'less'}", "up" if diff > 0 else "down",
            "than last week")


def price_caption(n_le, n_lt):
    """Same four cases as the headline's price bullet (summary.headline_parts)."""
    if n_le == 0:
        return "Power had a price all day"
    if n_le < summary.BRIEF_INTERVALS:
        return "Only brief dips to $0 or below"
    if n_lt >= summary.BRIEF_INTERVALS:
        return f"For {summary.duration(n_lt)} of that, generators paid to keep running"
    return "Mostly at exactly $0, hardly any time below it"


def trend(column):
    """The last TREND_DAYS daily values up to the selected day, for a card's trend line."""
    upto = metrics[metrics["date"] <= day].sort_values("date")
    return upto[column].tail(TREND_DAYS).tolist()


def card(col, label, value, icon, colour, change, trend_column, caption, explanation):
    """One metric card: number, comparison, 14-day trend line, caption and a tap-to-open explanation.

    The explanation is a popover (opens on tap or click), not help= (a hover tooltip,
    which phones only show while a finger is held on it).
    """
    delta, arrow, description = change
    with col.container(border=True, height="stretch"):
        st.metric(label, value, delta=delta, delta_color=colour, delta_arrow=arrow,
                  delta_description=description, icon=icon,
                  chart_data=trend(trend_column), chart_type="area")
        st.caption(caption)
        with st.popover("How is this measured?", icon=":material/info:", type="tertiary"):
            st.markdown(explanation + "\n\n" + LAST_WEEK_NOTE)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.set_page_config(page_title="QLD Sun Soak", page_icon="☀️🔋", layout="wide")
st.html(BANNER)

try:
    metrics = load_metrics()
    source = storage.describe()
except storage.StorageConfigError as error:      # protection relay: say exactly what's wrong
    st.error(f"Storage settings problem: {error}")
    st.stop()
if metrics is None or metrics.empty:
    st.error(f"No processed data found in {source}. Run `src/fetch.py` and then `src/clean.py` for a date first.")
    st.stop()

days = sorted(metrics["date"], reverse=True)
day = st.selectbox("Day (Brisbane time)", days, format_func=lambda d: pd.Timestamp(d).strftime("%a %d %b %Y"),
                   width=220)
m = metrics.set_index("date").loc[day]
df = load_day(day)
facts = summary.daily_facts(metrics, day)

# Daily briefing: the headline's sentences (src/summary.py), each with the icon of its card.
hook, (demand_text, price_text, battery_text) = summary.headline_parts(facts)
with st.container(border=True):
    st.caption("DAILY BRIEFING")
    st.subheader(f":orange[:material/wb_sunny:] {hook}", anchor=False)
    st.markdown(f":gray[:material/electric_bolt:] {demand_text}\n\n"
                f":gray[:material/payments:] {price_text}\n\n"
                f":violet[:material/battery_charging_full:] {battery_text}")

# Four cards. Solar farms = total - rooftop, so the two rounded parts always add up to the total.
n_le, n_lt, n_all = facts["n_intervals_price_le_0"], facts["n_intervals_price_lt_0"], facts["n_intervals"]
solar_total = int(round(m["solar_share_pct"]))
rooftop = int(round(m["rooftop_pv_share_pct"]))
homes = round(facts["homes_powered"], -4)

c1, c2, c3, c4 = st.columns(4)
card(c1, "Lowest grid demand", f"{m['min_demand_mw']:,.0f} MW", ":material/electric_bolt:", "gray",
     pct_change(facts["min_demand_mw"]), "min_demand_mw",
     f"The day's low point, reached at {summary.clock(facts['min_demand_time'])}",
     "The lowest 5-minute grid demand of the day, in **megawatts (MW)**: the rate power is being drawn "
     "from the grid at that moment. Rooftop solar lowers it, because homes use their own panels first.\n\n"
     "Measured as AEMO dispatch demand (`TOTALDEMAND`), timed at the end of the 5-minute interval, "
     f"Brisbane time. The trend line shows the last {TREND_DAYS} days.")
card(c2, "Free power (wholesale)", "0 hours" if n_le == 0 else summary.duration(n_le), ":material/payments:", "gray",
     hours_change(facts["pct_intervals_price_le_0"], n_le, n_all), "pct_intervals_price_le_0",
     price_caption(n_le, n_lt),
     "Time when Queensland's wholesale spot price was **at or below $0/MWh**. That's the price "
     "generators are paid in the market, not what households pay on their bill. Below $0, generators "
     "pay to keep running.\n\n"
     f"Counted in 5-minute dispatch intervals: {n_le} of {n_all} today, {n_lt} of them strictly below $0.")
card(c3, "Powered by solar", f"{solar_total}%", ":material/wb_sunny:", "yellow",
     share_change(facts["solar_share_pct"]), "solar_share_pct",
     f"{rooftop}% from home rooftops + {solar_total - rooftop}% from solar farms",
     "Energy from rooftop panels and solar farms as a share of **all energy generated in Queensland** "
     "that day. Battery output and power imported from New South Wales aren't counted, so nothing is "
     "counted twice.\n\n"
     f"Exact split: rooftops {m['rooftop_pv_share_pct']:.1f}%, solar farms {m['utility_solar_share_pct']:.1f}%. "
     "Rooftop solar is AEMO's 30-minute estimate.")
card(c4, "Stored in batteries", f"{m['battery_charge_mwh']:,.0f} MWh", ":material/battery_charging_full:", "violet",
     pct_change(facts["battery_charge_mwh"]), "battery_charge_mwh",
     f"Released {m['battery_discharge_mwh']:,.0f} MWh, enough to power about {homes:,} homes for a day",
     "Energy that grid-scale batteries charged during the day, in **megawatt-hours (MWh)**: an amount "
     f"of energy. A typical Queensland home uses about {summary.HOME_KWH_PER_DAY:.0f} kWh a day "
     f"(median, Energy Consumers Australia), so 1 MWh runs about {1000 / summary.HOME_KWH_PER_DAY:.0f} "
     "homes for a day.\n\n"
     "Released can be more than stored when batteries carry energy over from the day before.")

# Main chart: the core story, full width.
st.plotly_chart(demand_chart(df), width="stretch", config=CHART_CONFIG)
st.caption("The midday dip is rooftop solar at work: homes and businesses run on their own panels, so less "
           "power is needed from the grid. The dot marks the day's lowest point.")

# The other three charts, one tab each, so phones don't need a long scroll.
st.subheader("More detail", anchor=False)
prices_tab, mix_tab, batteries_tab = st.tabs(["Prices", "Power mix", "Batteries"])
with prices_tab:
    st.plotly_chart(price_chart(df), width="stretch", config=CHART_CONFIG)
    st.caption("The wholesale spot price, set every 5 minutes. It drops when cheap solar and wind are "
               "plentiful. Red dots mark periods at or below $0, when some generators pay to keep producing.")
with mix_tab:
    st.plotly_chart(supply_chart(df), width="stretch", config=CHART_CONFIG)
    st.caption("Where the electricity came from. Solar fills the middle of the day while coal and gas "
               "turn down. Battery output and imports from New South Wales aren't included.")
with batteries_tab:
    st.plotly_chart(battery_chart(df), width="stretch", config=CHART_CONFIG)
    st.caption("Batteries charge (below the line) when solar is plentiful and prices are low, then discharge "
               "(above the line) into the evening peak. Released energy is usually a bit less than stored "
               "because some is lost as heat, but it can be more when batteries carry energy over from the "
               "day before. The dotted blue line is Wivenhoe pumped hydro pumping water uphill, a giant "
               "'water battery'.")

st.divider()
st.caption(
    "**Source:** Australian Energy Market Operator (AEMO), NEMWEB: Daily Reports (PUBLIC_DAILY), "
    "Rooftop PV Actual, and the NEM Registration and Exemption List. © AEMO, used under AEMO's "
    "copyright permissions.  \n"
    "**Definitions:** demand is dispatch demand (AEMO `TOTALDEMAND`), not official operational demand. "
    "Times are interval **end**, Brisbane time (AEST, no daylight saving). Prices at exactly $0 count "
    "as 'at or below $0'. Supply = generating units + rooftop PV; battery discharge and imports are excluded.  \n"
    "**Limitations:** about 25 small QLD units (~620 MW) aren't in AEMO's 5-minute dispatch data. "
    "Rooftop PV is AEMO's 30-minute estimate, repeated across each half-hour.  \n"
    f"**Data:** {source}"
)
