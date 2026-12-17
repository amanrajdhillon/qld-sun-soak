"""Daily briefing page: headline, four cards, main chart, detail tabs, footer.

Run through app/dashboard.py, which sets the shared day, metrics and source.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from common import (BATTERY_CHARGE, BATTERY_DISCHARGE, BELOW_ZERO, CHART_CONFIG, CHART_LAYOUT, HYDRO,
                    MISSING_DAY_TEXT, NEUTRAL, ROOFTOP_FILL, SOLAR_FARM, SUPPLY_SERIES, load_day)
import summary  # noqa: E402  (found because common.py put src/ on the path)

TREND_DAYS = 14        # days shown in each card's small trend line

day = st.session_state["day"]
metrics = st.session_state["metrics"]
source = st.session_state["source"]

if day not in set(metrics["date"]):              # e.g. 2026-03-10, the known AEMO gap
    st.info(MISSING_DAY_TEXT)
    st.stop()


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

st.page_link("watch_day.py", label="Watch this day unfold", icon=":material/play_arrow:")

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