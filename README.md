# NFL Play Scorer — Phase 1

Scores every 2026 NFL scrimmage play from 0 to 100 using the **Result** component of the formula
(EPA + WPA). Process and Execution come in Phases 2 and 3.

## Setup (Linux)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Use

```bash
python run.py                    # download latest data, top 10 of the latest week
python run.py --week 9 --top 20  # a specific week
python run.py --season-top 25    # best plays of the season so far
python run.py --refresh          # force a new download (cached for 12 hours otherwise)
```

Data comes from the nflverse play-by-play release (updated during the season) and is cached in
`data/`. Scored plays are written to `data/plays.db` (SQLite, table `plays`), which later phases and
the app will read.

## How the score works

- **Plays kept:** runs, passes, sacks and scrambles. Dropped: kneels, spikes, special teams,
  two-point tries, aborted snaps, no-play penalties, and plays where an accepted defensive penalty
  was enforced on the play (its yards would otherwise inflate EPA/WPA).
- **Result_raw** = pct(EPA) + 1.0 × pct(WPA). Each is converted to its percentile rank within the
  season so points and win probability can be added on equal terms (z-scores let WPA's extreme
  late-game outliers dominate).
- **Leverage** is already inside WPA: the same gain moves win probability far more late in a close
  game, so there's no separate multiplier.
- **play_score** = percentile of Result_raw among all scored plays this season (0–100). Scores shift
  slightly each week as plays are added.
- **Perspective:** offense. A pick-six scores near 0 for the offense; defensive scoring comes later.

## Layout

```
playscore/data.py   download + cache, column list
playscore/clean.py  filter to real scrimmage plays
playscore/score.py  Result score (weights live here)
playscore/db.py     SQLite storage + top-plays queries
run.py              command-line entry point
```
