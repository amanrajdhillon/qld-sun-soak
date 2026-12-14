# Design: "Watch the day" page and calendar date picker

Date: 2026-12-14 · Project: QLD Sun Soak · Status: draft for Aman's approval

## 1. Intent and why

QLD Sun Soak is for people who know little or nothing about the energy market. The daily
briefing (headline, four cards, charts with plain captions) already tells them *what*
happened. It doesn't let them *watch* it happen. This feature adds a second page where a
visitor presses one play button and watches the chosen day unfold from midnight to midnight:
the sun rises, solar floods the grid, the wholesale price drops to $0 or below, big batteries
store energy, and in the evening they release it. The goal is a "wow, I didn't know that
was happening" moment that teaches through motion, and that works just as well on a phone.

It also adds a calendar date picker, because finding a specific day in a 400-item dropdown is
slow.

This is piece 1 of 4 agreed on 2026-12-14. Later pieces, each with its own design: a Seasons
page, then a Foundry LLM daily summary.

## 2. Goals

- A new page, **"Watch the day"**, reached from top navigation: **Daily briefing · Watch the day**
  (Seasons is added later as a third item).
- One play/pause button and one timeline drive **two linked views** of the same moment:
  1. **Grid diagram** (top): a dark "night sky" scene that matches the site banner. A sun moves
     along the banner's arc, the sky lightens by day, and stars and the moon fade. Nodes:
     **Solar** (rooftop + solar farms), **Wind and hydro**, **Coal and gas** (including
     `other_mw`), **The grid** (hub), **Homes**, **Big batteries**. Dots flow along the links,
     with count and speed scaled to MW. The battery link reverses direction when the batteries
     release energy. A ring around the battery node fills as it stores and drains as it releases.
     A red "Power is free" pill shows while price ≤ $0.
  2. **Day chart** (below): grid demand (slate line), rooftop solar (yellow area), battery
     storing (light purple, below zero) and releasing (dark purple, above zero). It draws
     itself up to the current time, with a cursor and a dot on the demand line.
- **Readout chips**: Time, Solar MW, Batteries (Storing X MW / Releasing X MW / Resting),
  Wholesale price (red when ≤ $0).
- **Story sentence** above the scene that changes (with a fade) according to what is happening
  at that moment.
- **Smooth motion**: time is continuous and values are interpolated between the 5-minute
  intervals, so there are no frame-by-frame jumps. A full day plays in about 16 seconds.
- **Phone-first interaction**: dragging sideways on the scene or the chart scrubs through
  time, vertical page scrolling still works, and the play button (48 px) and timeline are
  thumb-sized. Layout as in the approved mockup.
- **Calendar date picker** (`st.date_input`) replaces the `st.selectbox` on both pages.
- The chosen date **carries over** between the two pages.
- On the briefing page, one line under the cards, **"▶ Watch this day unfold"**, links to the
  new page with the same date.

## 3. Non-goals

- No change to the briefing page's cards, headline, charts or tabs (apart from the date picker
  and the link).
- No Seasons page and no LLM summary (separate pieces).
- No new data, no change to `fetch.py` / `clean.py` / Blob layout.
- No scroll-driven CSS effects in this piece (the "few scroll touches" can come later if wanted).
- No live or intra-day data. It replays a finished day.

## 4. Anti-goals (failure even if it works)

- **Saying something untrue for some days.** Every sentence must be true for any day it can
  appear on (rule from 30 Nov). No clock-based sentences ("midday: ..."). Wording must also follow
  the 30 Nov rules: batteries **store** and **release** energy (never "stored solar", since charging
  energy can't be traced to solar), no colons or semicolons in sentences, plain words.
- **Jerky or frame-by-frame motion**, or a page that is fiddly on a phone.
- **Misleading flows.** The diagram is illustrative. Dot sizes show MW, but it must not suggest
  exact energy balance (NSW imports and pumped hydro are left out, the same as the supply
  definition). A footnote says so.
- **Using F1 CPU for animation.** All motion runs in the visitor's browser. The server sends one
  day's data once.
- **Code Aman can't explain.** The JavaScript is written by Claude, then studied and explained
  back by Aman before commit, so it must be plain, commented, dependency-free JS.

## 5. Constraints

- Streamlit **1.67.0** (pinned). Checked locally: `st.components.v2.component(name, *, html, css,
  js, isolate_styles=True)` exists. It mounts inline (shadow DOM, no iframe), so height follows
  the content and there is no fixed-height problem on phones. `st.components.v1.html` is
  deprecated (docs say since 1.56), so don't use it.
- Data comes from the existing per-day parquet via `load_day(day)` (columns: `interval_end`
  [Brisbane, interval **end**], `demand_mw`, `price_aud_mwh`, `rooftop_pv_mw`,
  `solar_utility_mw`, `wind_mw`, `hydro_mw`, `coal_mw`, `gas_mw`, `other_mw`,
  `battery_charge_mw`, `battery_discharge_mw`, `scheduled_load_mw`). 288 rows/day.
- Colours: one colour per meaning, as defined at the top of `dashboard.py` (solar yellow, battery
  purples, slate neutral, red only for ≤ $0, hydro blue). Banner sky `#16243a`. Fonts Inter /
  Space Grotesk (from `.streamlit/config.toml`). The scene is dark in both light and dark mode
  (like the banner). The chart and chips follow the Streamlit theme.
- No new Python dependencies for the app (`requirements.txt`). **`pytest` is added to
  `requirements-dev.txt`** (laptop only, pinned with `==`; approved by Aman 2026-12-14).
  No JS libraries (no CDN): plain SVG + `requestAnimationFrame`.
- Respect `prefers-reduced-motion`: no moving dots, while scrubbing and the play button still
  update the scene. (Nobody gets autoplay, see section 7.)
- Known AEMO gap: **2026-03-10** has no processed file.
- `deploy.yml` path filters must include any new folders/files (e.g. `app/pages/**` or
  `app/components/**`), or a change there won't redeploy.

## 6. Approaches considered

| Approach | Trade-offs | Decision |
|---|---|---|
| A. Plotly built-in animation (frames + play button) | Pure Python, but steps frame by frame, plain controls, and can't drive a second (diagram) view | Rejected: Aman wants smooth motion and one button for both views |
| B. Custom HTML/SVG/JS diagram only | Most "wow" | Rejected alone: Aman wants both views linked |
| **C. One custom component (diagram + chart + controls) via `st.components.v2.component`, data passed from Python** | Smooth, one button, phone-friendly, inline (no iframe height issue), no CPU cost. Costs ~250-300 lines of JS that Aman must learn to explain | **Chosen** (2026-12-14) |
| D. Streamlit slider that redraws on the server | Jumpy, uses F1 CPU minutes | Rejected |

Page structure: **separate page via `st.navigation(position="top")`** (Aman's idea, refined).
An `st.tabs` tab was rejected because hidden tab content has zero width, which breaks the
animation's sizing and pointer maths.

## 7. Decided details (how)

- **Files** (Claude's call, Aman may rename):
  - `app/dashboard.py` becomes the entry point that only sets up `st.set_page_config`, the banner,
    the date picker and `st.navigation`.
  - `app/briefing.py`: the current page content (moved, otherwise unchanged).
  - `app/watch_day.py`: the new page (Python: loads data, builds the payload, mounts the component).
  - `app/components/day_player/` with `day_player.html`, `day_player.css`, `day_player.js`, read
    as strings and passed to `st.components.v2.component`.
  - Shared helpers (colours, `load_metrics`, `load_day`) move to a small `app/common.py` so both
    pages import them once.
  Startup command stays `... streamlit run app/dashboard.py ...`.
- **Date picker:** `st.date_input`, `min_value`/`max_value` = first/last date in
  `daily_metrics.csv`, default = latest day, format shown like "Sun 13 Dec 2026" where Streamlit
  allows (otherwise its default format). If the picked date has no data (e.g. 2026-03-10), show
  `st.info("AEMO data is missing for this day, so it can't be shown.")` and stop that page.
  The date lives in `st.session_state` so it survives page switches, and is mirrored to the URL
  query parameter `?date=YYYY-MM-DD` so the "Watch this day unfold" link and shared links open
  the same day.
- **Payload to JS** (one dict, JSON-serialisable): the date label, and per interval: minutes since
  midnight of the interval **end** (5..1440), `demand`, `price`, `rooftop`, `solar` (rooftop +
  farms), `wind_hydro`, `coal_gas` (coal + gas + other), `charge`, `discharge`. Values rounded
  to 1 MW / $1. Also the lowest-demand time (opening position).
- **Time mapping:** the chart's x-axis runs 00:00 to 24:00. A point is plotted at its interval end,
  and values between points are linear interpolations. Before the first point (00:00 to 00:05) it
  holds the first value.
- **Layout** (top to bottom, one column at every width, as in the approved mockup):
  1. Title "Watch the day unfold" (Space Grotesk) and the story sentence (2 lines reserved, so the
     page doesn't jump).
  2. Scene, full width, aspect 400 × 250 (SVG `viewBox="0 0 400 250"`), 14 px rounded corners.
     The sun's arc runs across the top (`M20 82 Q200 -30 380 82`). Node circles (r 22, hub r 24):
     Solar (70, 120) and Wind and hydro (70, 172) and Coal and gas (70, 224) on the left; the grid hub
     (200, 172) in the middle; Big batteries (330, 135) and Homes (330, 212) on the right. Straight
     links from each node edge to the hub. Icons and labels are HTML overlaid at percentage positions
     (so they stay legible at 12 px on a 375 px phone), with labels and MW values next to the nodes.
     "Power is free" pill just above the hub.
  3. Readout chips: a CSS grid `repeat(auto-fit, minmax(130px, 1fr))`, so 4 across on desktop and
     2 × 2 on a phone.
  4. Day chart, full width, `viewBox="0 0 400 180"`. y-axis −1,500 to 9,500 MW (or scaled to the
     day), x labels 12am / 6am / noon / 6pm / 12am. Legend below it.
  5. Controls: a round 48 px purple (`#6a3fb5`) play/pause button on the left, with a range timeline
     (0–1440 min, step 5, `accent-color` purple) filling the rest of the row.
  6. Footnote.
  On desktop the whole component is capped at about 720 px wide (the Streamlit centred column).
  *(Claude's call, from the mockup; the mockup had 2 source nodes, now 3, as agreed.)*
- **Opening state:** **no autoplay for anyone.** The page opens paused at the time of the day's
  lowest demand, and the same happens when the date changes. ▶ plays from that point; ▶ at the
  end of the day restarts at 00:00. Speed is 1.5 h of day per second (about 16 s per day).
- **Dots while paused:** they keep flowing at the paused moment's MW (the scene stays alive
  while someone reads it). With `prefers-reduced-motion` the dots are static (drawn evenly
  spaced, not moving). *(Claude's call.)*
- **Story sentence rules** (evaluated at the current moment, first match wins; thresholds in
  one constant block; wording is Aman's to tweak):
  1. price ≤ 0 and batteries storing → "Power is so plentiful it's free or cheaper. Big batteries are storing the spare."
  2. price ≤ 0 → "There's more power than Queensland needs right now, so the wholesale price is $0 or below."
  3. batteries storing → "Big batteries are storing energy to use later."
  4. batteries releasing → "Big batteries are releasing the energy they stored."
  5. solar ≥ 30 % of (solar + wind_hydro + coal_gas) → "Solar is doing a big share of the work right now."
  6. solar > 0 → "The sun is up and solar is adding power."
  7. otherwise → "No sun right now, so coal, gas, wind and hydro keep the lights on."
  "Storing/releasing" means more than 50 MW (filters out idle noise).
- **Battery ring level:** a running sum of (charge − discharge) × 5/60 MWh from 00:00, floored at
  0 and scaled to the day's maximum. It's labelled as illustrative, because the true state of
  charge isn't in the data.
- **Dot flow:** number of dots = min(14, ceil(MW / 450)), speed proportional to MW, and none
  under 40 MW. Rooftop solar is drawn flowing into the grid for simplicity. The footnote says
  rooftop power is mostly used in the home that makes it.
- **Footnote** under the component: illustrative flows, imports and pumped hydro not shown,
  interval-end times, data source (same attribution as the briefing).
- **Briefing link:** `st.page_link` to the Watch page (keeps `?date`), labelled
  "▶ Watch this day unfold".

## 8. Left to the builder

- Exact SVG coordinates, sky colours between night and day, and dot styling, matching the approved
  mockup (`sun_soak_linked_day_unfold_v2`, shown in chat on 2026-12-14).
- How Python passes the payload to the v2 component (`data=`). Confirm in a first spike that a
  dict of lists round-trips. If not, pass a JSON string and parse it in JS.
- Whether `isolate_styles=True` blocks the Google fonts. If so, the fonts inherit from the page or
  are imported inside the component CSS.
- Interpolation and drawing details, keeping the JS small and commented for Aman's review.
- Testing details: unit-test the Python payload builder and the story-rule thresholds
  (in Python, mirroring the JS constants or by moving rule selection to Python and passing a
  per-interval story index; builder's choice, prefer the one that keeps the rules in one place).
  Verify the UI on desktop and in mobile emulation, then on Aman's real phone (lesson from the
  30 Nov popover bug).

## 8a. Testing (decided)

- **pytest**, tests in a top-level `tests/` folder (`tests/test_watch_day.py` etc.), run with
  `python -m pytest` from the project folder. Aman learns to run them as part of the plan.
- **`deploy.yml` runs pytest before deploying** (the job installs `requirements.txt` plus the
  same pinned pytest version, not matplotlib; nothing extra ships to Azure), so a failing test stops a broken deploy. The daily data workflow is unchanged.
  *(Claude's call.)*

## 9. Working agreement

- JavaScript/HTML/CSS: Claude writes. Aman studies and explains each part back before commit.
- Python (pages, payload, date picker, navigation): coach mode. Aman writes, Claude guides and
  reviews.
- Aman writes all commit messages. Work on a feature branch, merge to `main` when green.
- Log decisions in CLAUDE.md §9 as they're made.
