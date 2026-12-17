"""Watch the day page: an animated replay of the chosen day.

The browser does the animation (app/components/day_player/). Python only sends
one day's data, built by src/player.py.
"""

from pathlib import Path

import streamlit as st

from common import MISSING_DAY_TEXT, load_day
import player  # noqa: E402  (found because common.py put src/ on the path)

# Where the component's HTML, CSS and JavaScript files live.
COMPONENT_DIR = Path(__file__).parent / "components" / "day_player"


def read(name):
    """One of the component's files, as text."""
    return (COMPONENT_DIR / name).read_text(encoding="utf-8")


# Register the component once, when this page loads. DAY_PLAYER is now a function
# that draws the component wherever it's called.
DAY_PLAYER = st.components.v2.component(
    "day_player",
    html=read("day_player.html"),
    css=read("day_player.css"),
    js=read("day_player.js"),
)

day = st.session_state["day"]
metrics = st.session_state["metrics"]

if day not in set(metrics["date"]):              # e.g. 2026-03-10, the known AEMO gap
    st.info(MISSING_DAY_TEXT)
    st.stop()

# Python's whole job on this page: turn the day's 288 rows into a small dict and
# hand it to the browser. data= accepts anything JSON-ready.
payload = player.build_payload(load_day(day), day)
DAY_PLAYER(data=payload, key="day_player")