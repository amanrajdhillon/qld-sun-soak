"""QLD Sun Soak: entry point.

Runs first on every page: page settings, the banner, the shared date picker and the
top menu. Then st.navigation runs the chosen page (briefing.py or watch_day.py).

Run (from the project folder):
    .\\.venv\\Scripts\\python.exe -m streamlit run app\\dashboard.py
"""

from datetime import date

import streamlit as st

from common import BANNER, load_metrics, parse_date_param, storage

st.set_page_config(page_title="QLD Sun Soak", page_icon="☀️", layout="wide")   # one emoji, or no tab icon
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

days = sorted(metrics["date"])
first, latest = days[0], days[-1]

# Shared date picker. Its value lives in st.session_state["day_picker"], which survives
# page switches. On a visitor's first run it starts from ?date= in the web address.
if "day_picker" not in st.session_state:
    st.session_state["day_picker"] = date.fromisoformat(
        parse_date_param(st.query_params.get("date"), days, latest))
st.date_input("Day (Brisbane time)", key="day_picker", min_value=date.fromisoformat(first),
              max_value=date.fromisoformat(latest), format="DD/MM/YYYY", width=220)
day = st.session_state["day_picker"].isoformat()
st.query_params["date"] = day                    # keep the address in step, so links can be shared

# Hand the shared values to whichever page runs next.
st.session_state["day"] = day
st.session_state["metrics"] = metrics
st.session_state["source"] = source

page = st.navigation(
    [st.Page("briefing.py", title="Daily briefing", icon=":material/wb_sunny:", default=True),
     st.Page("watch_day.py", title="Watch the day", icon=":material/play_circle:")],
    position="top",
)
page.run()
