"""Shared code for the dashboard's pages (dashboard.py, briefing.py, watch_day.py)."""

import base64
import sys
from datetime import date
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))   # so pages can import src/storage.py, src/summary.py, src/player.py
import storage  # noqa: E402

METRICS_NAME = "daily_metrics.csv"
CACHE_SECONDS = 3600   # re-read storage at most once an hour, so new days appear without a restart

MISSING_DAY_TEXT = "AEMO data is missing for this day, so it can't be shown."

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

@st.cache_data(ttl=CACHE_SECONDS)
def load_metrics():
    if not storage.exists(METRICS_NAME):
        return None
    return storage.load_csv(METRICS_NAME)


@st.cache_data(ttl=CACHE_SECONDS)
def load_day(day):
    return storage.load_parquet(f"qld_5min_{day}.parquet")


def parse_date_param(value, available, latest):
    """The day to show, from the ?date= part of the web address.

    value:     the text after ?date= (None if there wasn't one)
    available: sorted list of days that have data, as "YYYY-MM-DD"
    latest:    the day to fall back to

    A real date inside the data's range is returned as-is, even if that day has no
    data (e.g. 2026-03-10), so the page can explain the gap. Anything else
    (missing, junk, impossible or out of range) falls back to the latest day.
    """
    if not value:
        return latest
    try:
        day = date.fromisoformat(value).isoformat()
    except ValueError:
        return latest
    if available[0] <= day <= latest:
        return day
    return latest
