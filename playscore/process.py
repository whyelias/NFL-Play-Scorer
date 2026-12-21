"""Phase 2: the Process score. Was this the right call against this defense, with
these players?

1. The call: run or pass. (Pass means any dropback, so sacks and scrambles count
   against passing.) Formation (shotgun or under center) and the box count are
   treated as part of the pre-snap picture, not as the call: under-center passes
   are mostly play-action, which only works because teams also run from there.
2. xEPA model: LightGBM, trained on 2016 through last season, predicts EPA from
   the pre-snap situation, the call, the opponent defense's tendencies and the
   offense's own tendencies (see tendencies.py). Nothing after the snap.
3. Two ways to judge the call:
   * call_adv_abs = xEPA(call made) - xEPA(other call). Plain EPA logic. Passing
     beats running on average in almost every situation, so this rates most runs
     as wrong calls.
   * call_adv_matchup (used by default) = how much more this particular matchup
     favoured the call made than it would against a league-average defense and
     offense in the same situation. It credits reading the opponent: running into
     a defense that is soft against the run, passing on a weak secondary.
4. Player fit = the key player's season-to-date EPA over expected in this role
   (the targeted receiver on a throw, the ball carrier on a run, the QB on a sack,
   scramble or throwaway), shrunk toward zero until he has a real sample.
5. process_raw = CALL_WEIGHT x pct(call advantage) + FIT_WEIGHT x pct(player fit),
   with player fit ranked within its role. Percentile ranks for the same reason
   Phase 1 uses them: the raw spreads differ (a receiver's fit swings far more
   than a call's matchup edge), so adding raw numbers would let one swamp the other.
"""
from __future__ import annotations

import json

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import clean, data, tendencies

MODEL_DIR = data.DATA_DIR / "models"

MODE = "matchup"  # or "abs"; see the module docstring

CALLS = {"run": 0, "pass": 1}  # name: is_pass

SITUATION = [
    "down", "ydstogo", "yardline_100", "half_seconds_remaining", "game_seconds_remaining",
    "score_differential", "wp", "posteam_timeouts_remaining", "defteam_timeouts_remaining",
    "no_huddle", "shotgun", "box",
]
CALL_FEATURES = ["is_pass"]
TENDENCY = list(tendencies.SHRINK) + [
    "def_man_prev", "def_pressure_prev",
] + [f"def_{c.lower()}_prev" for c in tendencies.COVERAGES]
FEATURES = SITUATION + CALL_FEATURES + TENDENCY

# Two model variants. The 2026 box count and blitz rate come only from FTN
# charting, which lags the play-by-play by a few days. "ftn" uses them and can
# only score weeks FTN has charted; "noftn" leaves them out and scores every week.
FTN_FEATURES = ["box", "def_box", "def_blitz"]
VARIANTS = ("ftn", "noftn")


def features(variant: str) -> list[str]:
    if variant not in VARIANTS:
        raise ValueError(variant)
    return FEATURES if variant == "ftn" else [f for f in FEATURES if f not in FTN_FEATURES]


def paths(variant: str) -> dict:
    return {
        "model": MODEL_DIR / f"xepa_{variant}.txt",
        "oof": MODEL_DIR / f"oof_last_season_{variant}.parquet",
        "neutral": MODEL_DIR / f"neutral_{variant}.json",
    }

PARAMS = dict(
    objective="regression", learning_rate=0.03, num_leaves=31, min_data_in_leaf=400,
    feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0,
    verbose=-1, num_threads=0, seed=7,
)
NUM_ROUNDS = 600
CALL_WEIGHT, FIT_WEIGHT = 0.7, 0.3  # starting guesses; tune with hand-labelled plays
OBVIOUS_CALL = 0.15      # xpass distance from 0/1 below which the matchup edge fades
DECIDED_GAME = 0.05      # win probability distance from 0/1 below which it fades
FIT_SHRINK = 60          # plays before a player's own residual counts as much as zero
FIT_PREV_WEIGHT = 0.5    # last season's plays count half


def build(seasons) -> pd.DataFrame:
    """Scrimmage plays (defensive-penalty plays kept, flagged) with call, charting
    and tendency features."""
    plays = clean.scrimmage_plays(data.load_many(seasons), keep_def_penalties=True)
    plays["is_pass"] = (plays["qb_dropback"] == 1).astype(int)
    plays["shotgun"] = plays["shotgun"].fillna(0).astype(int)
    plays["call"] = np.where(plays["is_pass"] == 1, "pass", "run")
    plays = tendencies.attach_charting(plays)
    plays = tendencies.attach_tendencies(plays)
    return plays


def _dataset(df, cols):
    return df[cols].astype(float)


def train(hist: pd.DataFrame, variant: str = "ftn", folds: int = 5):
    """Fit on all history; also return out-of-fold predictions (by season) so
    player-fit residuals on history aren't in-sample."""
    cols = features(variant)
    seasons = sorted(hist["season"].unique())
    groups = np.array_split(seasons, folds)
    oof = pd.Series(np.nan, index=hist.index)
    for i, g in enumerate(groups):
        test = hist["season"].isin(g)
        m = lgb.train(PARAMS, lgb.Dataset(_dataset(hist[~test], cols), hist.loc[~test, "epa"]),
                      NUM_ROUNDS)
        oof[test] = m.predict(_dataset(hist[test], cols))
        print(f"  fold {i + 1}/{folds} (seasons {g[0]}-{g[-1]}) done")
    model = lgb.train(PARAMS, lgb.Dataset(_dataset(hist, cols), hist["epa"]), NUM_ROUNDS)
    return model, oof


def evaluate(hist: pd.DataFrame, oof: pd.Series) -> dict:
    """How much better than a situation-only baseline (nflverse's own EP model,
    which predicts mean EPA ~ 0) the out-of-fold predictions are."""
    y = hist["epa"]
    mse = float(((y - oof) ** 2).mean())
    base = float(((y - y.mean()) ** 2).mean())
    return {"r2_oof": 1 - mse / base, "plays": int(len(y))}


def neutral_values(hist: pd.DataFrame) -> dict:
    """League-average tendency values (a typical defense and offense) and the
    typical box count by down and formation."""
    box = hist.groupby(["down", "shotgun"])["box"].mean()
    return {
        "tendency": {c: float(hist[c].mean()) for c in TENDENCY},
        "box": {f"{int(d)}_{int(g)}": float(v) for (d, g), v in box.items()},
    }


def save(model, hist, oof, variant: str):
    p = paths(variant)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model.save_model(str(p["model"]))
    p["neutral"].write_text(json.dumps(neutral_values(hist), indent=1))
    last = hist["season"] == hist["season"].max()
    pd.DataFrame({"play_key": hist.loc[last, "play_key"], "xepa_oof": oof[last]}).to_parquet(
        p["oof"], index=False)


def load_model(variant: str):
    path = paths(variant)["model"]
    if not path.exists():
        raise SystemExit(f"No Phase 2 model for '{variant}' yet. Run: python run.py --train")
    return lgb.Booster(model_file=str(path))


def _neutralize(X: pd.DataFrame, neutral: dict) -> pd.DataFrame:
    """Same situation, but a league-average opponent and offense, and the box a
    defense typically shows for this down and formation."""
    X = X.copy()
    for c, v in neutral["tendency"].items():
        if c in X:
            X[c] = v
    if "box" in X:
        keys = X["down"].astype(int).astype(str) + "_" + X["shotgun"].astype(int).astype(str)
        X["box"] = keys.map(neutral["box"]).astype(float)
    return X


def counterfactuals(model, df: pd.DataFrame, neutral: dict) -> pd.DataFrame:
    """xEPA of each call for every play, against this opponent (xepa_run,
    xepa_pass) and against a league-average one (nxepa_run, nxepa_pass)."""
    out = pd.DataFrame(index=df.index)
    X = _dataset(df, model.feature_name())
    Xn = _neutralize(X, neutral)
    for name, is_pass in CALLS.items():
        out[f"xepa_{name}"] = model.predict(X.assign(is_pass=is_pass))
        out[f"nxepa_{name}"] = model.predict(Xn.assign(is_pass=is_pass))
    return out


def call_advantage(df: pd.DataFrame) -> pd.DataFrame:
    cols = [f"xepa_{c}" for c in CALLS]
    x = df[cols].to_numpy()
    made = np.array([list(CALLS).index(c) for c in df["call"]])
    actual = x[np.arange(len(x)), made]
    others = x.copy()
    others[np.arange(len(x)), made] = -np.inf
    df = df.copy()
    df["xepa"] = actual
    df["best_call"] = np.array(list(CALLS))[x.argmax(axis=1)]
    df["best_alt_call"] = np.array(list(CALLS))[others.argmax(axis=1)]
    df["call_adv_abs"] = actual - others.max(axis=1)
    # Matchup: the pass-minus-run gap against this opponent, minus the same gap
    # against an average one, signed toward the call that was made.
    gap = df["xepa_pass"] - df["xepa_run"]
    neutral_gap = df["nxepa_pass"] - df["nxepa_run"]
    sign = np.where(df["call"] == "pass", 1.0, -1.0)
    df["matchup_favours"] = np.where(gap > neutral_gap, "pass", "run")
    # When one call is rarely made in this spot (nflverse's xpass under 15%
    # or over 85%: a last-second heave, a 4th-and-inches sneak), there is little real
    # choice and no data on the alternative, so fade the matchup edge toward 0.
    choice = np.clip(np.minimum(df["xpass"], 1 - df["xpass"]) / OBVIOUS_CALL, 0, 1)
    # Same when the game is already decided (win probability under 5% or over 95%):
    # garbage-time calls say little about reading the opponent.
    live = np.clip(np.minimum(df["wp"], 1 - df["wp"]) / DECIDED_GAME, 0, 1)
    fade = (choice.fillna(1) * live.fillna(1)).to_numpy()
    df["call_adv_matchup"] = sign * (gap - neutral_gap) * fade
    df["call_adv"] = df[f"call_adv_{MODE}"]
    return df


def key_player(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    targeted = (df["is_pass"] == 1) & df["receiver_player_id"].notna()
    df["fit_role"] = np.select(
        [targeted, df["is_pass"] == 1], ["receiver", "qb_no_target"], "rusher")
    df["fit_player"] = np.select(
        [targeted, df["is_pass"] == 1],
        [df["receiver_player_id"], df["passer_player_id"]], df["rusher_player_id"])
    return df


def player_fit(df: pd.DataFrame, resid_col: str = "resid") -> pd.Series:
    """Season-to-date residual (EPA - xEPA) of the play's key player in this role,
    from earlier weeks only, plus half-weighted last season, shrunk toward 0."""
    d = df[["season", "week", "fit_player", "fit_role", resid_col]].dropna(
        subset=["fit_player", resid_col])
    wk = d.groupby(["fit_player", "fit_role", "season", "week"])[resid_col].agg(["sum", "count"])
    wk = wk.reset_index().sort_values(["fit_player", "fit_role", "season", "week"])
    g = wk.groupby(["fit_player", "fit_role", "season"])
    wk["cum_sum"] = g["sum"].cumsum() - wk["sum"]
    wk["cum_n"] = g["count"].cumsum() - wk["count"]
    season_tot = wk.groupby(["fit_player", "fit_role", "season"])[["sum", "count"]].sum()
    season_tot = season_tot.reset_index().assign(season=lambda s: s["season"] + 1)
    season_tot = season_tot.rename(columns={"sum": "prev_sum", "count": "prev_n"})
    wk = wk.merge(season_tot, on=["fit_player", "fit_role", "season"], how="left").fillna(
        {"prev_sum": 0, "prev_n": 0})
    wk["fit"] = (wk["cum_sum"] + FIT_PREV_WEIGHT * wk["prev_sum"]) / (
        wk["cum_n"] + FIT_PREV_WEIGHT * wk["prev_n"] + FIT_SHRINK)
    m = df[["fit_player", "fit_role", "season", "week"]].merge(
        wk[["fit_player", "fit_role", "season", "week", "fit"]],
        on=["fit_player", "fit_role", "season", "week"], how="left")
    return pd.Series(m["fit"].fillna(0).to_numpy(), index=df.index)


def score_season(season: int, variant: str = "ftn", built: pd.DataFrame | None = None):
    """Process columns for every scrimmage play of `season` (defensive-penalty
    plays included and flagged; the caller drops them like Phase 1 does).
    `built` is build([season - 1, season]), to share it between variants."""
    p = paths(variant)
    model = load_model(variant)
    neutral = json.loads(p["neutral"].read_text())
    df = build([season - 1, season]) if built is None else built.copy()
    df = df.join(counterfactuals(model, df, neutral))
    df = call_advantage(df)
    df = key_player(df)
    # Residuals: last season from out-of-fold predictions, this season from the model.
    resid = df["epa"] - df["xepa"]
    if p["oof"].exists():
        oof = pd.read_parquet(p["oof"]).set_index("play_key")["xepa_oof"]
        prev = df["season"] == season - 1
        prev_x = df.loc[prev, "play_key"].map(oof)
        resid[prev] = df.loc[prev, "epa"] - prev_x
    df["resid"] = resid
    df["player_fit"] = player_fit(df)
    return df[df["season"] == season].reset_index(drop=True)


def add_process(plays: pd.DataFrame) -> pd.DataFrame:
    """Rank call advantage and player fit within the plays being scored and
    combine them into process_raw and process_score (0-100)."""
    df = plays.copy()
    df["pct_call"] = df["call_adv"].rank(pct=True)
    df["pct_fit"] = df.groupby("fit_role")["player_fit"].rank(pct=True)
    df["process_raw"] = CALL_WEIGHT * df["pct_call"] + FIT_WEIGHT * df["pct_fit"]
    df["process_score"] = (df["process_raw"].rank(pct=True) * 100).round(1)
    return df


# Columns Phase 2 adds to the plays table.
OUTPUT_COLUMNS = [
    "call", "xepa", "xepa_run", "xepa_pass", "nxepa_run", "nxepa_pass", "best_call",
    "matchup_favours", "call_adv_abs", "call_adv_matchup", "call_adv",
    "fit_role", "fit_player", "player_fit", "box",
    "def_pass_epa", "def_run_epa", "def_blitz", "def_man_prev",
]


def train_and_save(last_season: int | None = None, variants=VARIANTS):
    last = last_season or data.CURRENT_SEASON - 1
    seasons = list(range(data.FIRST_SEASON, last + 1))
    print(f"Building training data for {seasons[0]}-{seasons[-1]}...")
    hist = build(seasons)
    for variant in variants:
        print(f"Training xEPA model '{variant}' on {len(hist):,} plays")
        model, oof = train(hist, variant)
        save(model, hist, oof, variant)
        stats = evaluate(hist, oof)
        print(f"Out-of-fold R^2 on EPA: {stats['r2_oof']:.4f} ({stats['plays']:,} plays)")
        imp = pd.Series(model.feature_importance("gain"), index=model.feature_name())
        imp = imp.sort_values(ascending=False)
        print("Top features by gain:\n" + (imp / imp.sum()).head(8).round(3).to_string())
    return hist


def last_charted_week(season: int, pbp_plays: pd.DataFrame) -> int:
    """Last week in which FTN has charted every game that the play-by-play has.
    The FTN variant scores up to here; 0 if FTN has nothing yet."""
    ftn = data.load_ftn(season)
    if ftn is None or ftn.empty:
        return 0
    pbp_games = pbp_plays.groupby("week")["game_id"].nunique()
    ftn_games = ftn.assign(week=ftn["game_id"].str.split("_").str[1].astype(int)).groupby(
        "week")["game_id"].nunique()
    full = (ftn_games.reindex(pbp_games.index).fillna(0) >= pbp_games)
    week = 0
    for wk, ok in full.sort_index().items():
        if not ok:
            break
        week = int(wk)
    return week
