# QLD Sun Soak ☀️🔋

A daily recap of Queensland's power grid, showing how much electricity came from solar and how much energy grid-scale batteries stored to use later. Built from AEMO's public market data and refreshed automatically every morning.

**[Live demo](https://qld-grid-aman-brdzcnfeh9b5def0.australiaeast-01.azurewebsites.net/)**
*(free hosting tier: the first load after a quiet spell can take up to a minute)*

![QLD Sun Soak dashboard: a daily briefing in plain English, four summary cards with 14-day trend lines, and a chart of grid demand against rooftop solar](docs/dashboard.png)

## The problem

**In short:** rooftop solar is pushing Queensland's midday grid demand to record lows (an all-time minimum of 2,741 MW on 20 September 2026), and wholesale prices often fall to $0/MWh or below. That happened in 25.9% of 5-minute intervals in Q3 2025 and 13.8% in Q3 2026, as battery charging soaked up more of the surplus *([AEMO Quarterly Energy Dynamics](https://www.aemo.com.au/-/media/files/major-publications/qed/2026/qed-q3-2026.pdf))*.

**In plain English:**

- **Homes run on their own solar at midday.** On a sunny day, Queensland's rooftop panels cover so much of what homes and businesses use that they need far less power from the grid. In September 2026 the grid's midday demand hit its lowest level ever.
- **That leaves too much electricity at midday.** Large power stations can't simply switch off for a few hours, so supply can be bigger than demand. When that happens, the wholesale price drops to zero or even below zero: some generators pay to keep running.
- **Batteries are soaking up the extra.** In mid-2025, about **1 in every 4** five-minute periods had a price of zero or less. A year later it was about **1 in 7**. Big batteries now charge on the cheap midday solar and release it in the evening, when people need it. AEMO also points to slightly higher midday demand.
- **Why this project exists:** AEMO publishes these figures only **every three months**, in reports of about 90 pages. QLD Sun Soak shows the same picture **every day, in two or three sentences**.

## What it shows

Each morning the dashboard adds the previous day (00:00–24:00 Brisbane time) for Queensland (NEM region `QLD1`), and a date picker lets you look back at any earlier day. Four cards show:

1. **Lowest grid demand:** how deep the day's demand trough was, and when.
2. **Free power (wholesale):** how long the spot price was at or below $0/MWh, in hours.
3. **Powered by solar:** the share of the day's supply from rooftop and utility solar.
4. **Stored in batteries:** how much energy grid-scale batteries charged, how much they released, and how many homes that released energy could run for a day.

Each card compares the day with the previous 7 days in words ("3% higher than last week"), shows a 14-day trend line, and has a tap-to-open "How is this measured?" note that also works on phones. A short headline puts the day into words, for example:

> **☀️ Solar supplied 34% of Queensland's electricity on Tuesday 24 November 2026.**
>
> - Grid demand hit its daily low of 4,604 MW at 10:20 am, 6% lower than last week's average.
> - Power had a price all day because there wasn't enough spare solar to make it free.
> - Big batteries soaked up 6,091 MWh and released 5,127 MWh, enough to run about 340,000 Queensland homes for a day.

The homes figure assumes a typical Queensland home uses 15 kWh a day from the grid, which is the median for 2025 from smart meter data for over 1.1 million homes (Energy Consumers Australia, *There is no typical household*, 24 June 2026).

One main chart shows grid demand against rooftop solar. Prices, the generation mix and battery charging each have their own tab underneath.

## Key insight

**Same dates, one year apart (1–24 November, 2025 vs 2026):**

| | 2025 | 2026 |
|---|---|---|
| 5-minute intervals at or below $0/MWh | **32%** | **13%** |
| Battery charging (MWh per day) | **2,209** | **6,001** (about 2.7×) |
| Average daily lowest demand (MW) | 4,626 | 4,720 |

Batteries absorbed far more midday solar, and zero or negative prices became much rarer, even though the midday trough stayed about as deep. This matches AEMO's own explanation (more battery charging, along with higher midday demand). The data shows the two moved together; it doesn't prove batteries were the only cause.

![Monthly share of intervals at or below $0 and battery charging in Queensland, October 2025 to November 2026](docs/insight_monthly.png)

The lowest dispatch demand in the data so far was **2,677 MW at 10:50 am on 27 September 2026**.

*Figures as of 24 November 2026. Reproduce them with `python src/insight.py --chart`.*

## Validation against AEMO

For Q3 2026 (92 days), this pipeline measures **13.7%** of Queensland intervals at or below $0/MWh. AEMO's Quarterly Energy Dynamics reports **13.8%** for the same quarter. Independent data handling, the same answer to within 0.1 percentage points.

## How it works

```mermaid
flowchart LR
    A["AEMO NEMWEB<br/>public market files"] -->|"fetch.py<br/>download + retry"| B["clean.py<br/>tidy, validate,<br/>daily metrics"]
    B -->|storage.py| C[("Azure Blob Storage<br/>raw + processed")]
    C --> D["Streamlit dashboard<br/>Azure App Service"]
    D --> E(("Visitor"))
    F["GitHub Actions<br/>daily at 06:00 Brisbane"] -.->|runs| A
    G["GitHub Actions<br/>deploy on push + health check"] -.->|deploys| D
```

An electrical engineer's way to read it: the pipeline is a **radial feeder**.

| Pipeline part | Feeder equivalent |
|---|---|
| AEMO NEMWEB | Generator (the source) |
| `clean.py` | Transformer: steps messy raw data down to something usable |
| Azure Blob Storage | Busbar: everything connects here |
| Dashboard | Load |
| Daily GitHub Actions job | Time-switch relay that closes the circuit every morning |
| Validation and health checks | Protection relays: a fault upstream trips clearly instead of passing bad data downstream |

**Protection relays in practice:** a day is refused (nothing saved) if any 5-minute interval is missing, duplicated or blank. For example, 10 March 2026 is left out because AEMO's own rooftop PV data has a gap that evening. Each deploy ends with a health check, so a broken app fails the run.

## Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.13 |
| Data | pandas, pyarrow (Parquet), requests |
| Storage | Azure Blob Storage |
| Dashboard | Streamlit, Plotly |
| Automation and CI/CD | GitHub Actions (daily fetch, one-off backfill, deploy on push) |
| Hosting | Azure App Service (F1 free tier, Linux) |
| Config and secrets | `.env` locally; GitHub Secrets and App Service settings in the cloud |

History runs from **30 October 2025** (when AEMO's rooftop PV archive starts) and grows by one day each morning.

## Data and method

- **Demand** is AEMO's 5-minute dispatch demand (`TOTALDEMAND`), not the official 30-minute operational demand. That's why my lowest value (2,681 MW on 20 Sep 2026) differs from AEMO's record (2,741 MW) on the same day.
- **Times** mark the **end** of each interval, in Brisbane time (AEST, no daylight saving, the same as NEM market time).
- **At or below $0** includes prices of exactly $0/MWh, matching AEMO's "negative or zero" framing.
- **Supply** = generating units + rooftop PV. Battery discharge is not counted as supply (it's stored energy, so it would double count), and interconnector imports are excluded.
- **Solar share** is energy-weighted: solar MWh ÷ supply MWh over the day.
- **Fuel types** come from AEMO's NEM Registration and Exemption List, downloaded fresh on every run.

## Limitations

- About 25 small Queensland units (~620 MW registered) aren't in AEMO's 5-minute dispatch data, so they're missing from the generation mix.
- Rooftop PV is AEMO's 30-minute estimate, repeated across each half-hour.
- One day is missing from the history (10 March 2026, an AEMO data gap).
- The daily job is scheduled for 06:00 Brisbane time, but GitHub can delay scheduled jobs by a few hours, so new data appears "during the morning".
- The free hosting tier has no always-on option, so the first visit after a quiet spell is slow.

## What I'd do next

- **An AI-written daily summary:** generate the headline with a small language model in Microsoft Foundry, check every number in its output against the computed facts, and fall back to the current template if anything doesn't match.
- **Keyless access:** connect to Blob Storage with a managed identity, and deploy with OIDC instead of a publish profile.
- **Compare regions:** add New South Wales, Victoria and South Australia.
- **A deploy version check:** show the commit ID on the page so the health check can confirm the *new* version is live, not just *a* version.

## Run it locally

```bash
git clone https://github.com/amanrajdhillon/qld-sun-soak.git
cd qld-sun-soak
python -m venv .venv
.venv\Scripts\activate                   # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                   # macOS/Linux: cp .env.example .env
```

`.env` defaults to `STORAGE_BACKEND=local`, so everything is saved under `data/` and no Azure account is needed.

```bash
python src/fetch.py --date 2026-11-24    # download that day's AEMO files (no key needed)
python src/clean.py --date 2026-11-24    # tidy, validate, compute the daily metrics
streamlit run app/dashboard.py           # open the dashboard at http://localhost:8501
```

For the README chart, install the extra dev package (`pip install -r requirements-dev.txt`) and run `python src/insight.py --chart`. It summarises every day you've processed; the year-on-year comparison needs at least a year of history (the full history lives in Azure Blob).

## Data attribution

Source: Australian Energy Market Operator (AEMO), NEMWEB: Daily Reports (PUBLIC_DAILY), Rooftop PV Actual, and the NEM Registration and Exemption List. © AEMO, used under [AEMO's copyright permissions](https://www.aemo.com.au/privacy-and-legal-notices/copyright-permissions). Market statistics in "The problem" are from AEMO's Quarterly Energy Dynamics reports (Q3 2025 and Q3 2026).

This is a personal portfolio project and is not affiliated with or endorsed by AEMO.
