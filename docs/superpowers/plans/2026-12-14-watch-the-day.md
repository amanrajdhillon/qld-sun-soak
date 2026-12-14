# "Watch the day" page and calendar date picker: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a second page, "Watch the day", where one play button and a timeline animate the chosen day as a grid diagram and a self-drawing chart, plus a calendar date picker shared by both pages.

**Architecture:** `app/dashboard.py` becomes a small entry point (banner, date picker, top navigation). The current briefing moves to `app/briefing.py`, and the new page is `app/watch_day.py`. Python turns one day's 288 rows into a small JSON-ready payload (`src/player.py`, unit-tested with pytest), including the story sentence and battery-ring level for each interval. The browser does all the animation in one `st.components.v2.component` (plain HTML/CSS/JS in `app/components/day_player/`).

**Tech Stack:** Python 3.13, Streamlit 1.67.0 (`st.navigation`, `st.date_input`, `st.components.v2.component`), pandas, pytest (dev only), plain JavaScript + SVG + `requestAnimationFrame`.

**Spec:** `docs/superpowers/specs/2026-12-14-watch-the-day-design.md`

## Global Constraints

- Who writes what: **Python, YAML and docs are written by Aman** (Claude explains and gives hints, then reviews). **HTML/CSS/JS is written by Claude**, and Aman explains each part back before it's committed. Aman writes every commit message, and the messages below are suggestions only.
- Work on branch `watch-the-day`. Merge to `main` (fast-forward) only when every task is green.
- No new packages in `requirements.txt`. `pytest` is pinned with `==` in `requirements-dev.txt` only.
- No JS libraries or CDNs. Plain SVG and `requestAnimationFrame`.
- Colours as in `app/dashboard.py`: solar `#e3b21b` / rooftop `#f6dd6b`, battery release `#6a3fb5` / store `#b39ddb`, neutral `#6b7c92`, ≤ $0 red `#c0392b` (red **only** for ≤ $0), hydro `#3a7dc9`, coal `#8c7b6b`, wind `#2fa39a`. Scene sky `#16243a` at night. Fonts Inter and Space Grotesk.
- Copy rules (CLAUDE.md, 30 Nov): batteries **store** and **release** energy (never "stored solar"); no colons or semicolons in sentences; every sentence must be true for any day it appears on.
- Times: `interval_end`, Brisbane, interval **end**. A day runs 00:05 … 24:00 (the 288th interval ends at 00:00 next day = minute 1440).
- "At or below $0" means `price <= 0`, so exactly $0 counts.
- Known gap: **2026-03-10** has no processed file.
- No autoplay for anyone. Opens paused at the day's lowest-demand time. A full day plays in about 16 s (1.5 h per second).
- Respect `prefers-reduced-motion`: dots don't move, while scrubbing and play still update everything else.

## Review Focus

1. **A day with no ≤ $0 intervals and no battery activity** (cloudy winter day): no "free power" pill, and stories only from rules 5–7. Pinned by `test_quiet_day_uses_only_sun_and_night_stories` (Task 1).
2. **A net-release day** (batteries release more than they store, e.g. carried over from the day before): the ring must stay between 0 and 1 and never divide by zero. Pinned by `test_battery_level_floors_at_zero_and_handles_no_charging` (Task 1).
3. **A bad or missing date** (`?date=abc`, `?date=2026-03-10`, a date outside the data): fall back to the latest day, or show "AEMO data is missing for this day" for 2026-03-10. Pinned by `test_parse_date_param_*` (Task 2).
4. **Price exactly $0**: counts as ≤ $0 for the story and the pill. Pinned by `test_zero_price_counts_as_free` (Task 1).
5. **A phone with vertical scrolling and touch**: dragging sideways scrubs, scrolling up and down still scrolls the page, and nothing overflows at 375 px. Pinned by the manual phone check in Task 4, Step 6, and the real-phone check in Task 5.

---

### Task 1: Payload builder and pytest (Python, Aman writes)

**Files:**
- Modify: `requirements-dev.txt` (add `pytest==<latest>`; check the version with `pip index versions pytest`)
- Create: `src/player.py`
- Create: `tests/conftest.py` (puts `src/` and `app/` on `sys.path`)
- Create: `tests/test_player.py`

**Interfaces:**
- Produces, in `src/player.py`:
  - `ACTIVE_MW = 50` (more than this counts as storing or releasing)
  - `SOLAR_STORY_PCT = 30`
  - `STORIES: list[str]`, the 7 sentences in this exact order:
    1. "Power is so plentiful it's free or cheaper. Big batteries are storing the spare."
    2. "There's more power than Queensland needs right now, so the wholesale price is $0 or below."
    3. "Big batteries are storing energy to use later."
    4. "Big batteries are releasing the energy they stored."
    5. "Solar is doing a big share of the work right now."
    6. "The sun is up and solar is adding power."
    7. "No sun right now, so coal, gas, wind and hydro keep the lights on."
  - `story_index(price: float, solar: float, wind_hydro: float, coal_gas: float, charge: float, discharge: float) -> int`: 0-based index into `STORIES`, first matching rule wins (spec section 7).
  - `battery_level(charge: pd.Series, discharge: pd.Series) -> list[float]`: running sum of `(charge − discharge) × 5/60` MWh, floored at 0 **at every step** (`acc = max(0, acc + step)`), divided by the day's maximum and rounded to 3 decimals. All zeros if the maximum is 0.
  - `build_payload(df: pd.DataFrame, day: str) -> dict` with the keys `date_label` (like "Sun 13 Dec 2026"), `start_minute` (int, interval-end minute of the lowest `demand_mw`), `stories` (= `STORIES`), and equal-length lists: `minute` (5…1440), `demand`, `price`, `rooftop`, `solar` (rooftop + `solar_utility_mw`), `wind_hydro`, `coal_gas` (coal + gas + other), `charge`, `discharge` (all rounded to int), `story` (int), `battery` (float 0–1). Only built-in Python types, so it's JSON-ready.

- [ ] **Step 1: Branch, install pytest, commit the spec**

Run: `git switch -c watch-the-day`, add pytest to `requirements-dev.txt`, then `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`.
Expected: `python -m pytest --version` prints the pinned version.
Commit the spec, the plan and `requirements-dev.txt` (suggested message: "Add Watch the day design, plan and pytest").

- [ ] **Step 2: Write the failing tests** in `tests/test_player.py`. Build a tiny DataFrame helper `make_day(rows)` that fills every column `clean.py` produces with 0 and sets `interval_end` to `2026-12-13 00:05 … 24:00` Brisbane.

```python
def test_zero_price_counts_as_free():
    assert story_index(price=0, solar=0, wind_hydro=0, coal_gas=5000, charge=0, discharge=0) == 1
    assert story_index(price=-20, solar=4000, wind_hydro=0, coal_gas=3000, charge=600, discharge=0) == 0

def test_story_rules_in_order():
    assert story_index(80, 0, 500, 6000, 200, 0) == 2      # storing beats sun rules
    assert story_index(250, 0, 500, 6000, 0, 300) == 3
    assert story_index(60, 3000, 500, 4000, 0, 0) == 4     # 3000/7500 = 40% >= 30%
    assert story_index(60, 500, 500, 6000, 0, 0) == 5
    assert story_index(60, 0, 500, 6000, 0, 0) == 6

def test_activity_threshold_is_strictly_above_50_mw():
    assert story_index(80, 0, 500, 6000, 50, 0) == 6
    assert story_index(80, 0, 500, 6000, 51, 0) == 2

def test_quiet_day_uses_only_sun_and_night_stories():
    df = make_day(price=80, rooftop=curve(peak=1500), coal=6000)   # no <= 0, no batteries
    p = build_payload(df, "2026-12-13")
    assert set(p["story"]) <= {4, 5, 6}

def test_battery_level_floors_at_zero_and_handles_no_charging():
    assert battery_level(pd.Series([0, 0, 600, 600]), pd.Series([300, 0, 0, 0])) == [0.0, 0.0, 0.5, 1.0]
    assert battery_level(pd.Series([0, 0]), pd.Series([0, 100])) == [0.0, 0.0]

def test_payload_shape_and_minutes():
    p = build_payload(make_day(price=50, coal=6000), "2026-12-13")
    assert p["minute"][0] == 5 and p["minute"][-1] == 1440 and len(p["minute"]) == 288
    assert all(len(p[k]) == 288 for k in ["demand", "price", "solar", "story", "battery"])
    assert p["date_label"] == "Sun 13 Dec 2026"
    json.dumps(p)                                  # JSON-ready

def test_start_minute_is_lowest_demand():
    df = make_day(price=50, coal=6000, demand=6000)
    df.loc[143, "demand_mw"] = 4000                # interval ending 12:00
    assert build_payload(df, "2026-12-13")["start_minute"] == 720
```

(`curve(peak)` is a small helper in the test file: a sine bump from 06:00 to 18:30.)

- [ ] **Step 3: Run the tests to check they fail**

Run: `.\.venv\Scripts\python.exe -m pytest tests -v`
Expected: errors that `player` (or its functions) don't exist.

- [ ] **Step 4: Implement `src/player.py`** to the signatures above. Use `story_index` row by row (`df.apply` or a list comprehension over `zip`). Minutes: `(interval_end − day 00:00) / 1 minute`.

- [ ] **Step 5: Run the tests to check they pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests -v`
Expected: 7 passed. Also run `build_payload` on a real day (`storage.load_parquet("qld_5min_2026-12-13.parquet")`) and check that `start_minute` matches the briefing's "Lowest grid demand" time.

- [ ] **Step 6: Commit** (suggested: "Add day player payload builder with tests")

---

### Task 2: Two pages, top navigation, shared calendar date picker (Python, Aman writes)

**Files:**
- Create: `app/common.py`: colours, `CHART_LAYOUT`, `CHART_CONFIG`, `BANNER`, `svg_url`, `load_metrics()`, `load_day(day)`, `parse_date_param` (moved out of `dashboard.py`, unchanged)
- Create: `app/briefing.py`: everything from today's `dashboard.py` from the headline down (cards, main chart, tabs, footer), reading `day` and `metrics` from `st.session_state`
- Create: `app/watch_day.py`: placeholder for now (`st.subheader("Watch the day unfold")`)
- Modify: `app/dashboard.py`: becomes the entry point only
- Test: `tests/test_dates.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces:
  - `common.parse_date_param(value: str | None, available: list[str], latest: str) -> str`: returns `value` if it's a valid `YYYY-MM-DD` within `available[0]..latest`, else `latest`. A valid date inside the range but missing from the data (2026-03-10) **is returned as-is**, so the page can explain the gap.
  - `common.MISSING_DAY_TEXT = "AEMO data is missing for this day, so it can't be shown."`
  - Entry point sets `st.session_state["day"]` (str `YYYY-MM-DD`) and `st.session_state["metrics"]` before `pg.run()`.
  - The page objects `BRIEFING` and `WATCH` (from `st.Page`) live in `dashboard.py` and are passed to `st.page_link`.

- [ ] **Step 1: Write the failing tests** in `tests/test_dates.py`

```python
AVAIL = ["2025-10-30", "2026-03-09", "2026-03-11", "2026-12-13"]

def test_parse_date_param_valid():
    assert parse_date_param("2026-03-09", AVAIL, "2026-12-13") == "2026-03-09"

def test_parse_date_param_bad_or_missing_falls_back_to_latest():
    for v in [None, "", "abc", "2026-13-40", "2024-01-01", "2027-01-01"]:
        assert parse_date_param(v, AVAIL, "2026-12-13") == "2026-12-13"

def test_parse_date_param_keeps_gap_day_so_page_can_explain():
    assert parse_date_param("2026-03-10", AVAIL, "2026-12-13") == "2026-03-10"
```

- [ ] **Step 2: Run them to check they fail.** Run `.\.venv\Scripts\python.exe -m pytest tests/test_dates.py -v`. Expected: import error.

- [ ] **Step 3: Move the shared code into `app/common.py` and implement `parse_date_param`.** Run the tests again. Expected: 3 passed.

- [ ] **Step 4: Rewrite `app/dashboard.py` as the entry point**, in this order:
  1. `st.set_page_config(page_title="QLD Sun Soak", page_icon="☀️", layout="wide")`. One emoji fixes the open tab-icon issue from 25 Nov.
  2. `st.html(BANNER)`, then load metrics (keep the existing `StorageConfigError` relay and the "no processed data" error).
  3. The date picker: `st.date_input("Day (Brisbane time)", value=<parsed date>, min_value=first, max_value=latest, format="DD/MM/YYYY", width=220)`. The starting value comes from `parse_date_param(st.query_params.get("date"), …)` on the first run, then from `st.session_state`. After each run, write `st.query_params["date"] = day`.
  4. `pg = st.navigation([BRIEFING, WATCH], position="top")`, where `BRIEFING = st.Page("briefing.py", title="Daily briefing", icon=":material/wb_sunny:", default=True)` and `WATCH = st.Page("watch_day.py", title="Watch the day", icon=":material/play_circle:")`, then `pg.run()`.
- [ ] **Step 5: Handle the gap day and add the link in `briefing.py`.** If `day` isn't in `metrics["date"]`, show `st.info(MISSING_DAY_TEXT)` and `st.stop()`. Do the same in `watch_day.py`. Under the four cards: `st.page_link(WATCH, label="Watch this day unfold", icon=":material/play_arrow:")`.

- [ ] **Step 6: Verify in the browser** (`streamlit run app/dashboard.py`; Claude checks with the preview):
  - the briefing looks exactly as before;
  - the top menu shows "Daily briefing · Watch the day";
  - picking 13 Dec, switching pages and coming back keeps 13 Dec;
  - opening `/?date=2026-06-01` opens 1 Jun;
  - `/?date=abc` opens the latest day;
  - picking 10 Mar 2026 shows the "missing" message;
  - the tab shows the ☀️ icon;
  - there are no errors in the terminal.

  If `st.navigation` drops `?date` when switching pages, the session state still carries the date, so this is acceptable. Note it in CLAUDE.md.

- [ ] **Step 7: Run all tests and commit.** `python -m pytest tests -v` → 10 passed. Suggested message: "Split dashboard into briefing and Watch the day pages with a calendar picker".

---

### Task 3: Day player component, static scene (Claude writes JS; Aman writes the Python mount)

**Files:**
- Create: `app/components/day_player/day_player.html`, `day_player.css`, `day_player.js`
- Modify: `app/watch_day.py`

**Interfaces:**
- Consumes: `player.build_payload(df, day) -> dict` (Task 1); `common.load_day`, `st.session_state["day"]` (Task 2).
- Produces: `DAY_PLAYER = st.components.v2.component("day_player", html=…, css=…, js=…)`, built once at module level from the three files read with `Path.read_text(encoding="utf-8")`. Mounted with `DAY_PLAYER(data=payload, key="day_player")`. The JS entry point reads `data` (or `JSON.parse` if it arrives as a string; Step 1 settles which).

- [ ] **Step 1: Spike the data round trip.** Mount a 5-line JS that writes `Object.keys(data)` and `data.minute.length` into the component. Expected on screen: the payload keys and `288`. If `data` refuses a dict, pass `json.dumps(payload)` and parse it in JS. Record the result in the plan and in CLAUDE.md.
- [ ] **Step 2: Check fonts under `isolate_styles=True`.** If Inter and Space Grotesk don't apply inside the shadow DOM, add `@import` of the same Google Fonts URLs from `.streamlit/config.toml` to `day_player.css`.
- [ ] **Step 3: Claude writes the static layout** following spec section 7, "Layout": the title and story line, the scene SVG (`viewBox 0 0 400 250`, nodes at the spec's coordinates, links, sun arc, stars and moon, battery ring), HTML overlays for icons and labels (Tabler icons aren't available, so use simple inline SVG icons or the Material Symbols font that Streamlit already loads), 4 chips, the chart SVG (`viewBox 0 0 400 180`, full-day paths drawn from the payload), the legend, the 48 px play button with the timeline, and the footnote. The JS renders the scene at `start_minute`, with no animation yet.
- [ ] **Step 4: Verify.** At `start_minute`, the chips show that time's real values (cross-check against the parquet row), the chart shows the whole day, the cursor sits at the low point, the layout holds at 1280 px and at 375 px (`resize_window` mobile preset), and light and dark mode both stay readable.
- [ ] **Step 5: Aman explains the HTML/CSS/JS back** (structure, `viewBox` scaling, how payload values become SVG coordinates). Fix anything unclear, then commit (suggested: "Add static day player scene and chart").

---

### Task 4: Animation and interaction (Claude writes JS)

**Files:**
- Modify: `app/components/day_player/day_player.js` (and `.css` if needed)

**Interfaces:**
- Consumes: the payload keys from Task 1, the DOM ids from Task 3.
- Produces: a JS function `valuesAt(minute) -> {demand, price, solar, …, story, battery}` (linear interpolation between interval ends, holding the first value before minute 5; `story` steps rather than interpolates). Everything else is internal.

- [ ] **Step 1: Time and interpolation.** A single `t` in minutes (0–1440). `valuesAt` as above. Rendering takes `t` (sky colour, sun position on the arc between about 05:45 and 18:45, scaled by solar MW, stars and moon fading, chips, chart clip and cursor, battery ring from `battery`, red pill when `price <= 0`, and the story line with a 200 ms fade when the index changes).
- [ ] **Step 2: Playback loop.** `requestAnimationFrame`. While playing, `t += dt × 90` (1.5 h per second). It stops at 1440, and ▶ at 1440 restarts from 0. The button switches between play and pause icons and its `aria-label`.
- [ ] **Step 3: Scrubbing.** Use `pointerdown`/`pointermove`/`pointerup` with `setPointerCapture` on the scene and the chart, and `touch-action: pan-y` so vertical page scrolling still works. Any scrub or timeline input pauses playback. Map the chart x to minutes through its plot area (x 34–394 of 400).
- [ ] **Step 4: Dots.** For each link, `min(14, ceil(MW/450))` dots, none under 40 MW, speed `0.12 + MW/9000` path-lengths per second, faded in and out along the path. The battery link reverses while releasing. Dots keep flowing while paused. Under `prefers-reduced-motion: reduce`, dots are drawn evenly spaced and still.
- [ ] **Step 5: Date change.** When the payload changes (a new date), stop playback and jump to the new `start_minute`. Check that Streamlit re-mounting doesn't stack two animation loops (cancel the old `requestAnimationFrame` when the component unmounts or re-renders).
- [ ] **Step 6: Verify** in the preview:
  - Play runs smoothly for about 16 s and stops at midnight.
  - Pause and resume work.
  - Dragging scrubs on both views.
  - On a ≤ $0 day the pill and red price appear exactly in the ≤ $0 intervals (spot-check 3 times against the parquet).
  - The battery arrow reverses in the evening.
  - A quiet day (pick one with 0 h at ≤ $0 from the briefing) shows no pill.
  - With reduced motion emulated, the dots don't move.
  - Changing the date mid-play resets cleanly.
  - At 375 px, a vertical swipe on the scene scrolls the page.
  - The console shows no errors.
- [ ] **Step 7: Aman explains the animation loop, interpolation and pointer code back.** Then commit (suggested: "Animate the day player with play, scrub and flowing dots").

---

### Task 5: Deploy with tests, real-phone check, docs, merge

**Files:**
- Modify: `.github/workflows/deploy.yml`
- Modify: `CLAUDE.md` (§9 decisions; plus a new milestone or stretch tick for "Watch the day")
- Modify: `README.md` (one line and a screenshot or GIF of the new page; the architecture diagram is unchanged)

- [ ] **Step 1: Add a test step to `deploy.yml`, before "Zip the committed files":** `actions/setup-python@v7` with `python-version: "3.13"`, `pip install -r requirements.txt pytest==<same pin>`, then `python -m pytest tests -v`. Add `"tests/**"` to the `paths` filter. The app's new folders are already covered by `app/**`.
- [ ] **Step 2: Real-phone check before merging.** Run `streamlit run app/dashboard.py --server.address 0.0.0.0` and open the Network URL on Aman's phone on the same Wi-Fi. Expected:
  - the top menu is usable;
  - the date picker calendar opens;
  - play is smooth;
  - a thumb drag scrubs, and a vertical swipe scrolls the page;
  - the chips wrap 2 × 2;
  - nothing is cut off.
- [ ] **Step 3: Log decisions in CLAUDE.md §9:**
  - the page split, with `st.navigation` and `st.components.v2`;
  - the `data=` dict-or-string result from Task 3, Step 1;
  - the font handling;
  - pytest and the deploy gate;
  - the tab icon fixed;
  - the story rules living in Python.

  Commit (Aman's message).
- [ ] **Step 4: Merge and deploy.** `git switch main`, `git merge --ff-only watch-the-day`, `git push`. Expected: the Deploy run is green, with tests passing before the zip step. Then check the live site's new page on desktop and on the phone. Remember the 25 Nov lesson: wait about a minute and check the new version is actually live, not just that the health check passed.
