# NFL Play Scorer — Phases 1 to 3

Scores every 2026 NFL scrimmage play from 0 to 100 from three parts: **Process** (was it the
right call against this defense, with these players?), **Result** (EPA + WPA) and **Execution**
(did the players get more or less than that throw or run usually gets?). The weights start at
0.45 / 0.35 / 0.20 and are tuned to your own hand scores.

## Setup (Linux)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Use

```bash
python run.py --train            # once (~2 min after downloads): train the Process and Execution models on 2016-2025
python run.py                    # download latest data, top 10 of the latest week
python run.py --week 9 --top 20  # a specific week
python run.py --season-top 25    # best plays of the season so far
python run.py --calls --week 14  # best and worst calls of a week (Process score)
python run.py --variant noftn    # only one of the two outputs (ftn or noftn)
python run.py --top100           # also a lighter top 100 (text + JSON); top 10 stays the default
python run.py --web              # the website's files: top 10, worst 10 and top 100 of every finished week
python run.py --review           # write this week's ~20 plays to hand-score (labels/)
python run.py --tune             # fit the weights to your hand scores, save to weights.json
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
(box, blitzers; 2022 on, updated during the season). Scored plays are written to `data/plays_ftn.db` and `data/plays_noftn.db` (SQLite, table `plays`), which later phases and
the app will read.

Every run also writes JSON to `results/web/<with_ftn|no_ftn>/`: a detailed top 10
(`<season>_week<NN>_top10.json`, with the situation, the three component scores and what drove
each) and, with `--top100`, a lighter top 100 (`..._top100.json`, one table row per play). `--web` also
writes a detailed worst 10 (`..._worst10.json`).

## Website

The site has a detailed top 10 and worst 10 and a lighter top 100 for every finished week, with a
switch between the two outputs, which are never mixed. How it fits together:

- **GitHub Actions** (`.github/workflows/score.yml`) scores the season Tuesday to Thursday at 14:17 UTC,
  whenever the scoring code or `weights.json` changes on master, and when you press *Run workflow*. It
  publishes the results to the `site-data` branch. The first run trains the models; later runs reuse them.
- **The server** checks GitHub every two minutes (`deploy/update.sh`) and takes new scores from
  `site-data` and new code and write-ups from `master`. GitHub never logs in to the server, so there
  are no keys to store. If new code doesn't start, it goes back to the previous version.
- **The site** (`web/`) is a small Flask app behind Caddy, which handles HTTPS. Scoring never runs on
  the server.

**Write-ups:** open `writeups/<season>_week<NN>.md` on GitHub, press the pencil, write under a play's
heading and commit to master. It's on the site within about two minutes. Each scoring run adds headings
for new top-10 and worst-10 plays from either output and never changes what you wrote.

**Preview on your own computer:**

```bash
pip install -r web/requirements.txt
python run.py --web
flask --app web.app run --debug   # http://localhost:5000
```

**Set up the server** (Ubuntu 24.04, ports 22, 80 and 443 open, a DNS name pointing at it):

```bash
curl -fsSL https://raw.githubusercontent.com/whyelias/nfl-play-scorer/master/deploy/setup.sh | sudo bash -s -- <address>
```

Run it again to change the address, or after changing the `.service`, `.timer` or `Caddyfile` files in
`deploy/`. To see what's going on: `sudo journalctl -u playscore -u playscore-update -n 50`.

GitHub pauses scheduled workflows in public repositories after 60 days without activity, so in the
offseason you may need to turn "Score plays" back on in the Actions tab.

## Hand scoring and tuning the weights

1. `python run.py --review` writes `labels/<season>_week<NN>.csv` with about 20 plays from the
   week and the program's scores already filled in:
   - its top 10,
   - 3 from the middle and 3 near the bottom (so tuning learns what makes a play mediocre or bad,
     not only what makes it great),
   - 2 where Process and Result disagree most and 2 where Execution and Result disagree most.
     These are the plays that tell the weights apart; when all three scores agree, any weighting
     gives the same answer.
2. Open it in Excel or Google Sheets. Change `my_score` (0-100, same scale as `program_score`) on
   any play you'd score differently; to move a play up or down the list, give it a higher or lower
   score. Leave the rest as they are: an untouched score counts as "I agree". `notes` is free text.
   The `picked_because` column says why each play is there.
3. Save it as CSV and commit it (labels are tracked in git; the file is never overwritten unless
   you pass `--force-review`).
4. `python run.py --tune` fits the weights. For each weighting on a 0.05 grid it rescores the
   season and compares with your scores, then blends the best fit with the starting weights in
   proportion to how many plays you've scored (20 labels move it a sixth of the way, 200 two-thirds),
   because a few dozen plays can't pin three weights down alone. It prints the error against your
   scores before and after and, once you've done two or more weeks, the error on a week left out
   of the fit, which is the honest test. The weights go to `weights.json` and every later run uses
   them; delete the file to go back to 0.45 / 0.35 / 0.20.

Your labels are about the play, not the output, so there's one batch per week (drawn from the
without-FTN output, which covers every week) and both outputs are tuned on it, each to its own
weights.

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
- **Execution** (`playscore/execution.py`) = EPA − xEPA_exec, where xEPA_exec is what the play was
  expected to produce once its shape is known but before the outcome:
  - *Throws*: the situation plus air yards, pass location, nflverse's completion probability and
    expected yards after catch. A catch on a hard throw, extra YAC or avoiding a pick beats it; a
    drop, a bad ball or an interception falls short.
  - *Designed runs*: the situation plus run location and gap (rushing yards over expected, in
    points, fumbles included).
  - *Sacks, scrambles, throwaways*: the Phase 2 xEPA of the pass call. A sack is a failure to
    execute the call, so it's compared with what the dropback should have produced.
  - Two LightGBM models per output, trained on 2016–2025 (the with-FTN one also sees the box count).
- **play_score** = percentile of the weighted average of pct(Process), pct(Result) and
  pct(Execution), with weights from `weights.json` or 0.45 / 0.35 / 0.20. Scores shift slightly
  each week as plays are added.
- **Perspective:** offense. A pick-six scores near 0 for the offense; defensive scoring comes later.

## Layout

```
playscore/data.py        download + cache (play-by-play, participation, FTN), column list
playscore/clean.py       filter to real scrimmage plays
playscore/tendencies.py  per-team tendencies from earlier games only
playscore/process.py     xEPA model, call advantage, player fit (Process weights live here)
playscore/execution.py   Execution models and score
playscore/score.py       Result score and the combined play score (default weights live here)
playscore/review.py      weekly hand-scoring batch, reading your labels
playscore/tune.py        fit the weights to your labels
playscore/export.py      JSON for the website (detailed top 10 and worst 10, light top 100)
playscore/website.py     which weeks the site shows, write-up headings
playscore/db.py          SQLite storage + top-plays queries
labels/                  your hand scores, one CSV per week
weights.json             tuned weights per output (absent until you run --tune)
writeups/                your write-ups, one file per week
web/                     the website (Flask); field.py draws the plays, static/style.css is the look
deploy/                  server setup and updates
.github/workflows/       scheduled scoring, tests
run.py                   command-line entry point
tests/                   leakage checks, batch and tuning checks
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

## Phase 3 checks (2026 data through Week 15)

- Execution averages about 0 on throws and runs (its models are calibrated to each kind) and
  well below 0 on sacks, scrambles and throwaways (average Execution score 30), as it should.
- Execution and Process are unrelated (rank correlation 0.05).
- **Execution overlaps heavily with Result** (rank correlation 0.94): both contain the play's
  outcome, and single plays are mostly outcome. What Execution adds is difficulty (a 30-yard
  catch at 33% completion probability beats one at 85%) and no late-game leverage (WPA is only in
  Result). Whether that deserves its own 20% is exactly what the hand scores should decide; the
  "Execution vs Result disagree" plays in each batch are there to settle it.

Known limits: teams don't pick calls at random, so the model can't fully separate a good call from
the situations it gets called in. Coverage tendencies are always last season's. Tendencies are
team-level, so every play of a game shares the same opponent profile; only the situation and box
count vary within a game.
