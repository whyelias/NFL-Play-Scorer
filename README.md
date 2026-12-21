# NFL Play Scorer — Phases 1 and 2

Scores every 2026 NFL scrimmage play from 0 to 100 from two of the formula's three parts:
**Process** (was it the right call against this defense, with these players?) and **Result**
(EPA + WPA). Execution comes in Phase 3.

## Setup (Linux)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Use

```bash
python run.py --train            # once (~1.5 min after downloads): train both Phase 2 models on 2016-2025
python run.py                    # download latest data, top 10 of the latest week
python run.py --week 9 --top 20  # a specific week
python run.py --season-top 25    # best plays of the season so far
python run.py --calls --week 14  # best and worst calls of a week (Process score)
python run.py --variant noftn    # only one of the two outputs (ftn or noftn)
python run.py --result-only      # Phase 1 scoring only, no model needed
python run.py --refresh          # force a new download (cached for 12 hours otherwise)
python -m pytest tests           # checks that no feature sees the game it scores, or later ones
```

Every run produces **two separate outputs**, each with its own database and report file:

| Output | Database | Report | Covers |
|---|---|---|---|
| With FTN | `data/plays_ftn.db` | `results/<view>_with_ftn.txt` | Weeks FTN has fully charted. Uses the per-play box count and the defense's blitz rate. |
| Without FTN | `data/plays_noftn.db` | `results/<view>_no_ftn.txt` | Every week in the play-by-play. Leaves those features out. |

FTN charting usually lags the play-by-play by a few days, so the FTN output stops at the last week
where every game is charted. Percentiles are computed within each output, so the same play can
score slightly differently in the two.

Data comes from nflverse releases and is cached in `data/`: play-by-play (2016 on), participation
(coverage, box, pressure; published after each season, so 2025 is the latest) and FTN charting
(box, blitzers; 2022 on, updated during the season). Scored plays are written to `data/plays.db` (SQLite, table `plays`), which later phases and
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
- **Process** (`playscore/process.py`, `playscore/tendencies.py`):
  - *The call* is run or pass (any dropback, so sacks and scrambles count against passing).
    Formation and box count are part of the pre-snap picture, not the call: under-center passes are
    mostly play-action, which only works because teams also run from there.
  - *xEPA model*: LightGBM trained on 2016–2025. Inputs: down, distance, field position, clock, score,
    win probability, timeouts, shotgun, no-huddle, box count, the call, and team tendencies from
    **earlier games only**: the defense's EPA allowed vs run and pass, average box and blitz rate this
    season (blended with last season early on), last season's man rate, Cover 0/1/2/3/4/6 mix and
    pressure rate, and the offense's own run/pass EPA and neutral-situation pass rate.
  - *Call advantage (matchup)*: how much more this opponent favoured the call made than a
    league-average opponent would in the same situation. Plain "xEPA of the call vs the other call"
    is kept as `call_adv_abs`, but it rates almost every run as wrong because passing has the higher
    EPA nearly everywhere, so it isn't the default (`process.MODE`). The edge fades to zero when there
    is no real choice (nflverse `xpass` under 15% or over 85%) or the game is decided (win probability
    under 5% or over 95%).
  - *Player fit*: the key player's EPA over expected in this role so far (targeted receiver, ball
    carrier, or the QB on sacks, scrambles and throwaways), shrunk toward zero until there's a sample.
  - **process_raw** = 0.7 × pct(call advantage) + 0.3 × pct(player fit, within role).
  - Defensive-penalty plays are kept for *training* (drawing pass interference is a real payoff of
    some calls) but still left out of scoring.
- **play_score** = percentile of (0.45 × pct(Process) + 0.35 × pct(Result)) / 0.80, the spec's
  weights rescaled until Execution (0.20) arrives. Scores shift slightly each week as plays are added.
- **Perspective:** offense. A pick-six scores near 0 for the offense; defensive scoring comes later.

## Layout

```
playscore/data.py        download + cache (play-by-play, participation, FTN), column list
playscore/clean.py       filter to real scrimmage plays
playscore/tendencies.py  per-team tendencies from earlier games only
playscore/process.py     xEPA model, call advantage, player fit (Process weights live here)
playscore/score.py       Result score and the combined play score (weights live here)
playscore/db.py          SQLite storage + top-plays queries
run.py                   command-line entry point
tests/                   leakage checks
```

## Phase 2 checks (2026 data through Week 15)

- The xEPA model is well calibrated out of sample: predicted vs actual EPA by decile on 2016–2025
  (season-grouped folds) runs from −0.20/−0.18 to +0.24/+0.19. Per-play R² is low (~0.01), as it is
  for any EPA model: single plays are mostly noise.
- The opponent adjustments hold up on 2026, which the model never saw: plays where it expected the
  opponent to help by +0.12 EPA averaged +0.10 over the league-average expectation, and the slope is
  0.79.
- Process and Result are nearly independent (correlation 0.04), so Process adds new information.
  Runs and passes get similar average Process scores (52 vs 49).

Known limits: teams don't pick calls at random, so the model can't fully separate a good call from
the situations it gets called in. Coverage tendencies are always last season's. Tendencies are
team-level, so every play of a game shares the same opponent profile; only the situation and box
count vary within a game.
