"""QLD Sun Soak dashboard (Milestone 3, local).

Reads clean.py's output through src/storage.py (local folder or Azure Blob, set by
STORAGE_BACKEND) and shows the four daily views.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe -m streamlit run app\\dashboard.py
"""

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
CHART_LAYOUT = dict(height=400, margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified",
                    legend=dict(orientation="h", yanchor="top", y=-0.22, x=0))   # legend under the chart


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
    fig.add_scatter(x=[trough["interval_end"]], y=[trough["demand_mw"]], name="Lowest point",
                    mode="markers+text", marker=dict(size=12, color=NEUTRAL, line=dict(color="white", width=2)),
                    text=[f"{trough['demand_mw']:,.0f} MW"], textposition="bottom center")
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
# Page
# ---------------------------------------------------------------------------
st.set_page_config(page_title="QLD Sun Soak", page_icon="☀️🔋", layout="wide")
st.title("QLD Sun Soak ☀️🔋")
st.caption("Queensland (NEM region QLD1): A daily briefing on how Queensland's batteries soak up midday solar.")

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

# Headline: 2-3 plain-English sentences built from the day's facts (src/summary.py).
with st.container(border=True):
    st.markdown(summary.template_headline(facts))


def vs_week(fact, points=False):
    """Change vs the previous 7-day average, shown with a grey arrow (higher/lower isn't good or bad).

    points=True for metrics that are already percentages: show the difference in percentage points
    (5% -> 0% is '-5 pts'), because a % change of a % ('-100%') is misleading.
    """
    base = fact["baseline_7day_avg"]
    if base is None:
        return None
    if points:
        return f"{fact['value'] - base:+.0f} pts vs 7-day avg"
    if not base:
        return None
    return f"{100 * (fact['value'] - base) / base:+.0f}% vs 7-day avg"


c1, c2, c3, c4 = st.columns(4)
c1.metric("Lowest demand", f"{m['min_demand_mw']:,.0f} MW", delta=vs_week(facts["min_demand_mw"]),
          delta_color="off",
          help="Lowest 5-minute dispatch demand of the day (AEMO TOTALDEMAND), at the interval end time. "
               "Compared with the average of the previous 7 days.")
c1.caption(f"at {summary.clock(facts['min_demand_time'])}")
c2.metric("Zero or negative price", f"{m['pct_intervals_price_le_0']:.0f}%",
          delta=vs_week(facts["pct_intervals_price_le_0"], points=True), delta_color="off",
          help="Share of the day's 5-minute dispatch intervals where the spot price was at or below $0/MWh. "
               "'pts' = percentage points.")
c2.caption(f"of the day: {m['n_intervals_price_le_0']:.0f} of {m['n_intervals']:.0f} five-minute periods "
           f"({m['n_intervals_price_lt_0']:.0f} below $0)")
c3.metric("Powered by solar", f"{m['solar_share_pct']:.0f}%", delta=vs_week(facts["solar_share_pct"], points=True),
          delta_color="off",
          help="Rooftop + utility solar as a share of the day's supply energy (MWh). "
               "Supply = generating units + rooftop PV; batteries and imports excluded.")
c3.caption(f"rooftop {m['rooftop_pv_share_pct']:.0f}% · solar farms {m['utility_solar_share_pct']:.0f}%")
c4.metric("Stored in batteries", f"{m['battery_charge_mwh']:,.0f} MWh", delta=vs_week(facts["battery_charge_mwh"]),
          delta_color="off",
          help="Energy grid-scale batteries charged during the day (MWh).")
c4.caption(f"gave back {m['battery_discharge_mwh']:,.0f} MWh")

# Main chart: the core story, full width.
st.plotly_chart(demand_chart(df), width="stretch", config=CHART_CONFIG)
st.caption("The midday dip is rooftop solar at work: homes and businesses run on their own panels, so less "
           "power is needed from the grid. The dot marks the day's lowest point.")

# Everything else is one click away, so the page stays simple by default.
with st.expander("More detail: prices, where the power came from, and batteries"):
    st.plotly_chart(price_chart(df), width="stretch", config=CHART_CONFIG)
    st.caption("The wholesale spot price, set every 5 minutes. It drops when cheap solar and wind are "
               "plentiful. Red dots mark periods at or below $0, when some generators pay to keep producing.")
    st.plotly_chart(supply_chart(df), width="stretch", config=CHART_CONFIG)
    st.caption("Where the electricity came from. Solar fills the middle of the day while coal and gas "
               "turn down. Battery output and imports from New South Wales aren't included.")
    st.plotly_chart(battery_chart(df), width="stretch", config=CHART_CONFIG)
    st.caption("Batteries charge (below the line) when solar is plentiful and prices are low, then discharge "
               "(above the line) into the evening peak. They give back less than they store: some energy is "
               "lost charging and discharging (typically 10-20%), and some is still stored at midnight. "
               "The dotted blue line is Wivenhoe pumped hydro pumping water uphill: a giant 'water battery'.")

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
