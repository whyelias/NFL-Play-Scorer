"""Phase 3: the Execution score. Given the play that was called and the throw or
run that came out of it, did the players get more or less than that play usually
gets?

execution_raw = EPA - xEPA_exec, where xEPA_exec is what the play was expected to
produce once its shape is known, but before the outcome:

* Throws: the pre-snap situation plus the throw itself, from nflverse's own
  during-play models and charting: air yards, pass location, completion
  probability (cp) and expected yards after catch (xyac_mean_yardage). A catch on a
  low-probability throw, extra yards after the catch and avoiding a pick all beat
  the expectation; a drop, a bad ball or an interception fall short of it. A
  checkdown that gains its usual 4 yards scores about 0.
* Designed runs: the situation plus where the run went (run location and gap).
  This is rushing yards over expected, in points, with fumbles counted.
* Dropbacks without a throw (sacks, scrambles, throwaways): the Phase 2 xEPA of
  the pass call at the snap. A sack is a failure to execute the call, so it is
  compared with what the dropback should have produced, not with other sacks.

How this differs from Result: Result ranks the raw outcome (EPA, WPA), so every
long gain is near the top. Execution asks how hard that outcome was to get. A
wide-open 30-yard catch that nflverse gave an 85% chance of completion earns less
Execution than a contested 30-yard catch at 35%, though both have the same Result.
The two are still correlated (the outcome is in both), which is why the weights
are tuned against hand-scored plays (tune.py) rather than fixed.

Both models are LightGBM, trained on 2016 through last season, one per variant
(the "ftn" one also sees the box count, like Phase 2).
"""
from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import process

PASS_LOCATION = {"left": 0, "middle": 1, "right": 2}
RUN_LOCATION = {"left": 0, "middle": 1, "right": 2}
RUN_GAP = {"guard": 0, "tackle": 1, "end": 2}

PASS_SHAPE = ["air_yards", "pass_loc", "cp", "xyac_mean_yardage"]
RUN_SHAPE = ["run_loc", "run_gap_n"]
KINDS = ("throw", "run")

PARAMS = dict(process.PARAMS, min_data_in_leaf=300)
NUM_ROUNDS = 500


def features(variant: str, kind: str) -> list[str]:
    situation = [c for c in process.SITUATION
                 if variant == "ftn" or c not in process.FTN_FEATURES]
    return situation + (PASS_SHAPE if kind == "throw" else RUN_SHAPE)


def model_path(variant: str, kind: str):
    return process.MODEL_DIR / f"exec_{kind}_{variant}.txt"


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Add play-shape columns and the kind of play ('throw', 'run' or 'dropback'
    for sacks, scrambles and throwaways)."""
    df = df.copy()
    df["pass_loc"] = df["pass_location"].map(PASS_LOCATION)
    df["run_loc"] = df["run_location"].map(RUN_LOCATION)
    df["run_gap_n"] = df["run_gap"].map(RUN_GAP)
    dropback = df["qb_dropback"] == 1
    threw = (dropback & (df["sack"] != 1) & (df["qb_scramble"] != 1)
             & df["air_yards"].notna() & df["receiver_player_id"].notna())
    df["exec_kind"] = np.select([threw, dropback], ["throw", "dropback"], "run")
    return df


def train_and_save(hist: pd.DataFrame, variants=process.VARIANTS) -> None:
    hist = prepare(hist)
    process.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for variant in variants:
        for kind in KINDS:
            sub = hist[hist["exec_kind"] == kind]
            cols = features(variant, kind)
            print(f"Training Execution model '{kind}/{variant}' on {len(sub):,} plays")
            m = lgb.train(PARAMS, lgb.Dataset(sub[cols].astype(float), sub["epa"]), NUM_ROUNDS)
            m.save_model(str(model_path(variant, kind)))


def load_models(variant: str) -> dict:
    out = {}
    for kind in KINDS:
        path = model_path(variant, kind)
        if not path.exists():
            raise SystemExit(f"No Execution model for '{variant}' yet. Run: python run.py --train")
        out[kind] = lgb.Booster(model_file=str(path))
    return out


def score(df: pd.DataFrame, variant: str) -> pd.DataFrame:
    """xepa_exec and execution_raw for every play. `df` is process.score_season's
    output (it carries the situation features and the Phase 2 xepa)."""
    df = prepare(df)
    models = load_models(variant)
    x = pd.Series(np.nan, index=df.index)
    for kind, m in models.items():
        mask = df["exec_kind"] == kind
        if mask.any():
            x[mask] = m.predict(df.loc[mask, m.feature_name()].astype(float))
    drop = df["exec_kind"] == "dropback"
    x[drop] = df.loc[drop, "xepa_pass"]
    df["xepa_exec"] = x
    df["execution_raw"] = df["epa"] - df["xepa_exec"]
    return df


OUTPUT_COLUMNS = ["exec_kind", "xepa_exec", "execution_raw"]
