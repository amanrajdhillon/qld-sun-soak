"""QLD Grid Pulse dashboard (Milestone 3, local).

Reads clean.py's output from data/processed/ and shows the four daily views.

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe -m streamlit run app\\dashboard.py
"""

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
METRICS_FILE = PROCESSED_DIR / "daily_metrics.csv"

# Stacking order (bottom to top) and colours for the supply-mix chart.
SUPPLY_SERIES = [
    ("coal_mw", "Coal", "#8c7b6b"),
    ("gas_mw", "Gas", "#e8862a"),
    ("hydro_mw", "Hydro", "#3a7dc9"),
    ("wind_mw", "Wind", "#2fa39a"),
    ("other_mw", "Other", "#a6a6a6"),
    ("solar_utility_mw", "Utility solar", "#e3b21b"),
    ("rooftop_pv_mw", "Rooftop PV", "#f6dd6b"),
]
CHART_LAYOUT = dict(height=400, margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified",
                    legend=dict(orientation="h", yanchor="top", y=-0.22, x=0))   # legend under the chart


# ---------------------------------------------------------------------------
# Data loading: the only place that knows where the data lives.
# (Milestone 4 swaps these to read from Azure Blob Storage.)
# ---------------------------------------------------------------------------
@st.cache_data
def load_metrics():
    if not METRICS_FILE.exists():
        return None
    return pd.read_csv(METRICS_FILE)


@st.cache_data
def load_day(day):
    return pd.read_parquet(PROCESSED_DIR / f"qld_5min_{day}.parquet")


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
def demand_chart(df):
    trough = df.loc[df["demand_mw"].idxmin()]
    fig = go.Figure()
    fig.add_scatter(x=df["interval_end"], y=df["demand_mw"], name="Dispatch demand",
                    line=dict(color="#3a7dc9", width=2.5))
    fig.add_scatter(x=df["interval_end"], y=df["rooftop_pv_mw"], name="Rooftop PV",
                    line=dict(color="#e3b21b", width=2, dash="dot"))
    fig.add_scatter(x=[trough["interval_end"]], y=[trough["demand_mw"]], name="Trough",
                    mode="markers+text", marker=dict(size=11, color="#c0392b"),
                    text=[f"{trough['demand_mw']:,.0f} MW"], textposition="bottom center")
    fig.update_layout(title="Demand and rooftop PV (MW)", **CHART_LAYOUT)
    return fig


def price_chart(df):
    low = df[df["price_aud_mwh"] <= 0]
    fig = go.Figure()
    fig.add_scatter(x=df["interval_end"], y=df["price_aud_mwh"], name="Price",
                    line=dict(color="#6c3483", width=2))
    if len(low):
        fig.add_scatter(x=low["interval_end"], y=low["price_aud_mwh"], name="At or below $0",
                        mode="markers", marker=dict(size=7, color="#c0392b"))
    fig.add_hline(y=0, line=dict(color="#c0392b", dash="dash", width=1))
    fig.update_layout(title="Spot price ($/MWh)", **CHART_LAYOUT)
    return fig


def supply_chart(df):
    fig = go.Figure()
    for column, label, colour in SUPPLY_SERIES:
        fig.add_scatter(x=df["interval_end"], y=df[column], name=label, stackgroup="supply",
                        mode="lines", line=dict(width=0.5, color=colour), fillcolor=colour)
    fig.update_layout(title="Supply mix (MW, excludes batteries and imports)", **CHART_LAYOUT)
    return fig


def battery_chart(df):
    fig = go.Figure()
    fig.add_bar(x=df["interval_end"], y=df["battery_discharge_mw"], name="Discharging",
                marker_color="#27ae60")
    fig.add_bar(x=df["interval_end"], y=-df["battery_charge_mw"], name="Charging",
                marker_color="#2e86c1")
    fig.add_scatter(x=df["interval_end"], y=-df["scheduled_load_mw"], name="Pumped hydro pumping",
                    line=dict(color="#7f8c8d", dash="dot", width=2))
    fig.update_layout(title="Batteries: discharge (+) and charge (−), MW", barmode="relative",
                      bargap=0, **CHART_LAYOUT)
    return fig


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.set_page_config(page_title="QLD Grid Pulse", page_icon="⚡", layout="wide")
st.title("⚡ QLD Grid Pulse")
st.caption("Queensland (NEM region QLD1): how solar and batteries are reshaping the daytime grid.")

metrics = load_metrics()
if metrics is None or metrics.empty:
    st.error("No processed data found. Run `src/fetch.py` and then `src/clean.py` for a date first.")
    st.stop()

days = sorted(metrics["date"], reverse=True)
day = st.sidebar.selectbox("Day (Brisbane time)", days)
m = metrics.set_index("date").loc[day]
df = load_day(day)

trough_time = pd.Timestamp(m["min_demand_time"]).strftime("%H:%M")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Demand trough (MW)", f"{m['min_demand_mw']:,.0f}",
          help="Lowest 5-minute dispatch demand of the day (interval end time)")
c1.caption(f"at {trough_time}")
c2.metric("Prices ≤ $0/MWh", f"{m['pct_intervals_price_le_0']:.1f}%")
c2.caption(f"{m['n_intervals_price_le_0']:.0f} of {m['n_intervals']:.0f} intervals · "
           f"{m['n_intervals_price_lt_0']:.0f} strictly negative")
c3.metric("Solar share", f"{m['solar_share_pct']:.1f}%", help="Share of the day's supply energy (MWh)")
c3.caption(f"rooftop {m['rooftop_pv_share_pct']:.1f}% · utility {m['utility_solar_share_pct']:.1f}%")
c4.metric("Battery charged (MWh)", f"{m['battery_charge_mwh']:,.0f}")
c4.caption(f"discharged {m['battery_discharge_mwh']:,.0f} MWh · net {m['battery_net_mwh']:,.0f} MWh")

left, right = st.columns(2)
left.plotly_chart(demand_chart(df), width="stretch")
right.plotly_chart(price_chart(df), width="stretch")
left, right = st.columns(2)
left.plotly_chart(supply_chart(df), width="stretch")
right.plotly_chart(battery_chart(df), width="stretch")

st.divider()
st.caption(
    "**Source:** Australian Energy Market Operator (AEMO), NEMWEB: Daily Reports (PUBLIC_DAILY), "
    "Rooftop PV Actual, and the NEM Registration and Exemption List. © AEMO, used under AEMO's "
    "copyright permissions.  \n"
    "**Definitions:** demand is dispatch demand (AEMO `TOTALDEMAND`), not official operational demand. "
    "Times are interval **end**, Brisbane time (AEST, no daylight saving). Prices at exactly $0 count "
    "as 'at or below $0'. Supply = generating units + rooftop PV; battery discharge and imports are excluded.  \n"
    "**Limitations:** about 25 small QLD units (~620 MW) aren't in AEMO's 5-minute dispatch data. "
    "Rooftop PV is AEMO's 30-minute estimate, repeated across each half-hour."
)
