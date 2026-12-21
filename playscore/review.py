"""Weekly hand-scoring batch.

Each week the program picks about 20 plays and writes them to
labels/week<N>.csv with its own scores filled in. You change `my_score` on any
play you'd score differently (0-100, same scale as play_score) and leave the rest
alone; a score left as it is counts as "I agree". tune.py then fits the Process /
Result / Execution weights to your scores.

Why not just the top 10: if every play you score is already near the top, the
tuning can't learn what makes a play mediocre or bad. So the batch mixes:

* its top 10 of the week (the plays that matter most to get right),
* a few from the middle and a few near the bottom,
* the plays where Process and Result disagree most (a great call that failed, a
  bad call that worked), and where Execution and Result disagree most. These are
  the plays that tell the weights apart: on a play where all three scores agree,
  any weighting gives the same answer.

The batch is drawn with a fixed seed per week, so re-running gives the same plays.
Your labels are the same whichever output (with or without FTN) a play is in, so
there is one batch per week, drawn from the without-FTN output (it covers every
week), and tuning uses it for both.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

LABELS_DIR = Path(__file__).resolve().parent.parent / "labels"

TOP, MIDDLE, BOTTOM, PROCESS_VS_RESULT, EXECUTION_VS_RESULT = 10, 3, 3, 2, 2

COLUMNS = [
    "play_key", "week", "team", "opponent", "situation", "description",
    "program_score", "process", "result", "execution", "picked_because",
    "my_score", "notes",
]


def path_for(week: int, season: int) -> Path:
    return LABELS_DIR / f"{season}_week{week:02d}.csv"


def pick(week_plays: pd.DataFrame, seed: int) -> pd.DataFrame:
    """About 20 plays from one week's scored plays, with why each was picked."""
    rng = np.random.default_rng(seed)
    # play_raw is play_score before rounding, so ties don't decide the top 10.
    df = week_plays.sort_values("play_raw", ascending=False).reset_index(drop=True)
    chosen: dict[int, str] = {}

    def take(idx, why, n):
        idx = [i for i in idx if i not in chosen]
        if len(idx) > n:
            idx = list(rng.choice(idx, size=n, replace=False))
        for i in idx[:n]:
            chosen[int(i)] = why

    take(list(df.index[:TOP]), "top 10", TOP)
    s = df["play_score"]
    take(list(df.index[s.between(35, 65)]), "middle", MIDDLE)
    take(list(df.index[s <= 15]), "near bottom", BOTTOM)
    for (a, b), n, why in [
        (("process_score", "result_score"), PROCESS_VS_RESULT, "process vs result disagree"),
        (("execution_score", "result_score"), EXECUTION_VS_RESULT, "execution vs result disagree"),
    ]:
        gap = (df[a] - df[b]).abs().sort_values(ascending=False)
        take([i for i in gap.index if i not in chosen][:n], why, n)

    out = df.loc[sorted(chosen)].copy()
    out["picked_because"] = [chosen[i] for i in out.index]
    return out


def to_sheet(batch: pd.DataFrame, situation) -> pd.DataFrame:
    return pd.DataFrame({
        "play_key": batch["play_key"],
        "week": batch["week"].astype(int),
        "team": batch["posteam"],
        "opponent": batch["defteam"],
        "situation": [situation(r) for r in batch.itertuples()],
        "description": batch["desc"],
        "program_score": batch["play_score"],
        "process": batch["process_score"],
        "result": batch["result_score"],
        "execution": batch["execution_score"],
        "picked_because": batch["picked_because"],
        "my_score": batch["play_score"],
        "notes": "",
    })[COLUMNS]


def write_batch(scored: pd.DataFrame, season: int, week: int, situation,
                force: bool = False) -> tuple[Path, bool]:
    """Write the week's batch unless one exists (it may hold your edits).
    Returns (path, written)."""
    path = path_for(week, season)
    if path.exists() and not force:
        return path, False
    week_plays = scored[scored["week"] == week]
    batch = pick(week_plays, seed=season * 100 + week)
    LABELS_DIR.mkdir(exist_ok=True)
    to_sheet(batch, situation).to_csv(path, index=False)
    return path, True


def load_labels() -> pd.DataFrame:
    """Every hand score so far: play_key, my_score, program_score, week."""
    files = sorted(LABELS_DIR.glob("*_week*.csv"))
    if not files:
        return pd.DataFrame(columns=["play_key", "my_score", "program_score", "week"])
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df["my_score"] = pd.to_numeric(df["my_score"], errors="coerce")
    df = df.dropna(subset=["my_score"])
    df["my_score"] = df["my_score"].clip(0, 100)
    # If a play was scored twice, the later file wins.
    return df.drop_duplicates("play_key", keep="last")[
        ["play_key", "my_score", "program_score", "week"]].reset_index(drop=True)
