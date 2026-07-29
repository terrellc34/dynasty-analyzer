# 🏈 Dynasty Longevity & Trade Analyzer

A dark-themed, phone-friendly web app that reads your **Sleeper** dynasty league and tells you:

- **Where every team sits** — Rebuild / Win Soon / Win Now, from roster value + youth + future draft capital.
- **Your positional strengths & weaknesses** — graded vs the league, weighted by real playing time.
- **Smart, value-fair trade ideas** — capped at 5 pieces per side, filtered so a trade has to actually
  *improve your starting lineup* (it won't suggest gutting your QB spot for depth).
- **Realistic player value** — dynasty value is discounted by expected production: a per-game blend of this
  season's projection + the last two years of actual output, adjusted by depth-chart role (a backup behind a
  superstar barely plays) and a **3-year outlook** through position aging curves.

> A passion project for my league — *not* fantasy advice. 😄

## Use it on your phone
Open the link, type your **Sleeper username** (or a league_id), hit **Load**. On iOS/Android use your
browser's **"Add to Home Screen"** to get a full-screen app icon. Leave **📱 Compact view** on for phones;
turn it off on a desktop to see every column.

## Data sources
- **Sleeper API** (public, no auth) — leagues, rosters, players, depth charts, projections & prior-year stats.
- **FantasyCalc** — dynasty & redraft trade values.

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
```
Then open http://localhost:8501.

## Deploy (free) on Streamlit Community Cloud
1. Push this repo to GitHub (public or private).
2. Go to https://share.streamlit.io → **New app** → pick this repo, branch `main`, main file `app.py`.
3. Deploy. You get a shareable `https://<name>.streamlit.app` URL — send it to your leaguemates.

No secrets or environment variables are required.
