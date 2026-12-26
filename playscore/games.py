"""Everything the website's Scores tab shows.

  results/web/schedule/<season>.json             every game: teams, kickoff and, once it's over, the score
  results/web/<output>/<season>_games.json       each team's average scores in every scored game
  results/web/<output>/games/<game_id>.json      every scored play of one game, in order

A game's plays appear as soon as they're in the play-by-play; unlike the weekly
lists, they don't wait for the rest of the week.

  python -m playscore.games [site-data folder]   # only the schedule file: no models or play-by-play needed

Given the folder of published files, it keeps any final score the schedule doesn't have yet.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pandas as pd

from playscore import data, export

WEB_DIR = Path(__file__).resolve().parent.parent / "results" / "web"
PARTS = ["play_score", "process_score", "result_score", "execution_score"]
FULL_SLATE = 10  # this many games all at one time means the league hasn't set the times


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":")) + "\n")


def kickoffs(schedule: pd.DataFrame) -> pd.Series:
    """Kickoff with time zone; missing where the time isn't set. The schedule's times are
    Eastern. Week 18 is listed with every game at the same time until the real times are out."""
    local = pd.to_datetime(schedule["gameday"] + " " + schedule["gametime"], errors="coerce")
    by_week = local.groupby(schedule["week"])
    placeholder = (by_week.transform("nunique") == 1) & (by_week.transform("size") >= FULL_SLATE)
    return local.mask(placeholder).dt.tz_localize("America/New_York")


def write_schedule(schedule: pd.DataFrame, out_dir: Path = WEB_DIR,
                   finals: dict[str, dict] | None = None) -> Path:
    """One season's games, by kickoff. Holds nothing that changes between runs unless
    the games did, so an unchanged file means there's nothing to publish. `finals` are
    scores by game (away_score, home_score, overtime) for games the schedule has none for."""
    df = schedule.assign(kickoff=kickoffs(schedule))
    df = df.sort_values(["week", "gameday", "kickoff", "game_id"])
    games = []
    for g in df.itertuples():
        final = pd.notna(g.away_score) and pd.notna(g.home_score)
        timed = pd.notna(g.kickoff)
        score = {"away_score": int(g.away_score) if final else None,
                 "home_score": int(g.home_score) if final else None,
                 "overtime": bool(final and g.overtime == 1)}
        if not final and finals and g.game_id in finals:
            score = finals[g.game_id]
        games.append({
            "game_id": g.game_id,
            "week": int(g.week),
            "date": g.gameday if isinstance(g.gameday, str) else None,
            "time": g.kickoff.strftime("%I:%M %p").lstrip("0") if timed else None,  # Eastern
            "kickoff": g.kickoff.tz_convert("UTC").isoformat() if timed else None,
            "away": g.away_team,
            "home": g.home_team,
            **score,
            "neutral": g.location == "Neutral",
            "stadium": g.stadium if isinstance(g.stadium, str) else None,
        })
    path = out_dir / "schedule" / f"{int(df['season'].iloc[0])}.json"
    _write(path, games)
    return path


def published_finals(site_data: Path, season: int) -> dict[str, dict]:
    path = site_data / "schedule" / f"{season}.json"
    saved = json.loads(path.read_text()) if path.exists() else []
    return {g["game_id"]: {k: g[k] for k in ("away_score", "home_score", "overtime")}
            for g in saved if g["away_score"] is not None}


def write_games(season: int, db_path: Path, out_dir: Path) -> int:
    """The averages file and one file per game. Returns the number of games."""
    with sqlite3.connect(db_path) as con:
        plays = pd.read_sql("SELECT * FROM plays WHERE season = ? AND play_score IS NOT NULL",
                            con, params=[season])
    for old in (out_dir / "games").glob(f"{season}_*.json"):
        old.unlink()
    averages = {}
    for game_id, game in plays.groupby("game_id"):
        teams = game.groupby("posteam")
        means = teams[PARTS].mean().round(1)
        averages[game_id] = {team: {"plays": int(n)} | means.loc[team].to_dict()
                             for team, n in teams.size().items()}
        game = game.assign(rank=game["play_score"].rank(ascending=False, method="first").astype(int))
        game = game.sort_values(["qtr", "quarter_seconds_remaining", "play_id"],
                                ascending=[True, False, True])
        _write(out_dir / "games" / f"{game_id}.json",
               [export.light(r.rank, r) for r in game.itertuples()])
    _write(out_dir / f"{season}_games.json", averages)
    return len(averages)


if __name__ == "__main__":
    known = published_finals(Path(sys.argv[1]), data.CURRENT_SEASON) if len(sys.argv) > 1 else None
    print(write_schedule(data.load_schedule(data.CURRENT_SEASON), finals=known))
