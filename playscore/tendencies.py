"""How each team usually plays, using only games before the one being scored.

Two kinds of features, both keyed by team:

* To-date (``def_*`` / ``off_*``): this season's games before this week, blended
  with a prior from last season so Week 1 isn't empty. Always from earlier games,
  so the model never sees the future.
* Last season (``*_prev``): coverage mix (man rate, Cover 0/1/2/3/4/6 shares) and
  pressure rate. Coverage data for a season is only published after it ends, so the
  model always uses last season's values, in training and when scoring 2026 alike.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import data

# Relocated franchises, so last season's numbers follow the team.
TEAM_ALIASES = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
COVERAGES = ["COVER_0", "COVER_1", "COVER_2", "COVER_3", "COVER_4", "COVER_6"]

# Prior weight, in plays, for each to-date rate: how many plays of this season it
# takes before the team's own numbers count as much as last season's.
SHRINK = {
    "def_pass_epa": 200, "def_run_epa": 150, "def_box": 100, "def_blitz": 100,
    "off_pass_epa": 200, "off_run_epa": 150, "off_neutral_pass": 100,
}


def attach_charting(plays: pd.DataFrame) -> pd.DataFrame:
    """Add per-play charting columns from participation (through last season) and
    FTN (2022 on, including the current season)."""
    df = plays.copy()
    seasons = sorted(df["season"].unique())
    part = [p for s in seasons if (p := data.load_participation(int(s))) is not None]
    ftn = [f for s in seasons if (f := data.load_ftn(int(s))) is not None]
    if part:
        df = df.merge(pd.concat(part).drop_duplicates(["game_id", "play_id"]),
                      on=["game_id", "play_id"], how="left")
    else:
        df[["defenders_in_box", "was_pressure", "defense_man_zone_type",
            "defense_coverage_type"]] = np.nan
    if ftn:
        df = df.merge(pd.concat(ftn).drop_duplicates(["game_id", "play_id"]),
                      on=["game_id", "play_id"], how="left")
    else:
        df[["n_defense_box", "n_blitzers", "n_pass_rushers", "is_play_action",
            "is_motion", "is_screen_pass", "is_rpo"]] = np.nan

    df["box"] = df["n_defense_box"].fillna(df["defenders_in_box"])
    df["blitz"] = np.where(df["n_blitzers"].notna(), (df["n_blitzers"] > 0).astype(float), np.nan)
    mz = df["defense_man_zone_type"].replace("", np.nan)
    df["man"] = np.where(mz.notna(), (mz == "MAN_COVERAGE").astype(float), np.nan)
    cov = df["defense_coverage_type"].replace("", np.nan)
    for c in COVERAGES:
        df[c.lower()] = np.where(cov.notna(), (cov == c).astype(float), np.nan)
    df["pressure"] = df["was_pressure"].astype(float)
    return df


def _sum_n(df, key, value, mask=None):
    sub = df if mask is None else df[mask]
    sub = sub[sub[value].notna()]
    g = sub.groupby(key)[value]
    return g.sum().rename(f"{value}_sum"), g.count().rename(f"{value}_n")


def team_week_totals(plays: pd.DataFrame) -> pd.DataFrame:
    """Sums and counts per (season, week, team) for every to-date rate."""
    p = plays.assign(
        is_dropback=(plays["qb_dropback"] == 1),
        neutral=plays["down"].isin([1, 2]) & plays["wp"].between(0.2, 0.8),
    )
    p["pass_epa"] = p["epa"].where(p["is_dropback"])
    p["run_epa"] = p["epa"].where(~p["is_dropback"])
    p["neutral_pass"] = p["is_dropback"].astype(float).where(p["neutral"])
    p["blitz_db"] = p["blitz"].where(p["is_dropback"])

    parts = []
    for side, team_col, cols in [
        ("def", "defteam", {"pass_epa": "pass_epa", "run_epa": "run_epa", "box": "box",
                            "blitz": "blitz_db"}),
        ("off", "posteam", {"pass_epa": "pass_epa", "run_epa": "run_epa",
                            "neutral_pass": "neutral_pass"}),
    ]:
        key = ["season", "week", team_col]
        for name, col in cols.items():
            s, n = _sum_n(p, key, col)
            parts.append(pd.concat([s, n], axis=1).rename(
                columns={s.name: f"{side}_{name}_sum", n.name: f"{side}_{name}_n"},
                index=None).rename_axis(["season", "week", "team"]))
    out = pd.concat(parts, axis=1).fillna(0).reset_index()
    return out


def _prev_season_key(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["team"] = df["team"].replace(TEAM_ALIASES)
    df["season"] = df["season"] + 1  # last season's row lines up with this season
    return df


def to_date_features(plays: pd.DataFrame) -> pd.DataFrame:
    """Per (season, week, team): this season's rates from earlier weeks, shrunk
    toward a prior of half last season's team rate and half last season's league
    rate (league rate of the same season for the first season in the data)."""
    tot = team_week_totals(plays).sort_values(["season", "team", "week"])
    names = list(SHRINK)
    # Full-season totals for priors.
    season_tot = tot.groupby(["season", "team"])[
        [f"{n}_sum" for n in names] + [f"{n}_n" for n in names]].sum().reset_index()
    league = season_tot.groupby("season").sum(numeric_only=True)
    first = int(tot["season"].min())

    prev_team = _prev_season_key(season_tot).groupby(["season", "team"]).sum().reset_index()
    out = tot[["season", "week", "team"]].copy()
    out = out.merge(prev_team, on=["season", "team"], how="left", suffixes=("", "_prev"))
    for n in names:
        # Earlier weeks of this season only.
        cum_s = tot.groupby(["season", "team"])[f"{n}_sum"].cumsum() - tot[f"{n}_sum"]
        cum_n = tot.groupby(["season", "team"])[f"{n}_n"].cumsum() - tot[f"{n}_n"]
        lg_season = out["season"].where(out["season"] == first, out["season"] - 1)
        lg_rate = league[f"{n}_sum"] / league[f"{n}_n"].replace(0, np.nan)
        lg = lg_rate.reindex(lg_season).to_numpy()
        # No data last season (e.g. FTN blitz counts before 2022): this season's league rate.
        lg = np.where(np.isnan(lg), lg_rate.reindex(out["season"]).to_numpy(), lg)
        team_prev = (out[f"{n}_sum"] / out[f"{n}_n"].replace(0, np.nan)).to_numpy()
        prior = np.where(np.isnan(team_prev), lg, 0.5 * team_prev + 0.5 * lg)
        k = SHRINK[n]
        out[n] = (cum_s.to_numpy() + k * prior) / (cum_n.to_numpy() + k)
    return out[["season", "week", "team"] + names]


def prev_season_features(plays: pd.DataFrame) -> pd.DataFrame:
    """Per (season, team): last season's coverage mix and pressure rate on defense."""
    db = plays[plays["qb_dropback"] == 1]
    cols = ["man", "pressure"] + [c.lower() for c in COVERAGES]
    g = db.groupby(["season", "defteam"])[cols].mean().reset_index()
    g = g.rename(columns={"defteam": "team", **{c: f"def_{c}_prev" for c in cols}})
    return _prev_season_key(g)


def attach_tendencies(plays: pd.DataFrame) -> pd.DataFrame:
    """Add def_* (opponent defense) and off_* (own offense) features to each play."""
    td = to_date_features(plays)
    prev = prev_season_features(plays)
    def_cols = [c for c in td.columns if c.startswith("def_")]
    off_cols = [c for c in td.columns if c.startswith("off_")]
    df = plays.merge(td[["season", "week", "team"] + def_cols].rename(columns={"team": "defteam"}),
                     on=["season", "week", "defteam"], how="left")
    df = df.merge(td[["season", "week", "team"] + off_cols].rename(columns={"team": "posteam"}),
                  on=["season", "week", "posteam"], how="left")
    df = df.merge(prev.rename(columns={"team": "defteam"}), on=["season", "defteam"], how="left")
    return df
