"""Watch the day page: an animated replay of the chosen day (built in Task 3)."""

import streamlit as st

from common import MISSING_DAY_TEXT

day = st.session_state["day"]
metrics = st.session_state["metrics"]

if day not in set(metrics["date"]):              # e.g. 2026-03-10, the known AEMO gap
    st.info(MISSING_DAY_TEXT)
    st.stop()

st.subheader("Watch the day unfold", anchor=False)
st.write(f"Coming soon: an animated replay of {day}.")
