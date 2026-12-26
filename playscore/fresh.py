"""Games that ended since nflverse's nightly play-by-play file was made.

nflverse posts each game's raw file shortly after it ends. fresh.R turns those into the same
play-by-play as the nightly file, and data.load() adds them to the season until the nightly
file has them.

  python -m playscore.fresh check <site-data folder>  # prints finished games the site hasn't rated
  python -m playscore.fresh download                  # raw files for fresh.R, into data/raw/
"""
from __future__ import annotations

import json
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

from playscore import data, games

RAW_URL = "https://github.com/nflverse/nflverse-pbp/releases/download/raw_pbp_{season}/{game_id}.rds"
RAW_DIR = data.DATA_DIR / "raw"
SHORTEST_GAME = pd.Timedelta(hours=2)
CHECK_FOR = pd.Timedelta(hours=8)     # after kickoff; later than that, the morning run does it
NIGHTLY_LATE = pd.Timedelta(days=7)   # how long a game may be missing from the nightly file
TRIED = "tried.json"                  # so one bad raw file doesn't start a scoring run every time


def recent(schedule: pd.DataFrame, within: pd.Timedelta, now: pd.Timestamp | None = None) -> list[str]:
    """Games that kicked off long enough ago to be over, but no longer ago than `within`."""
    since = (now or pd.Timestamp.now("UTC")) - games.kickoffs(schedule)
    return schedule.loc[since.between(SHORTEST_GAME, within), "game_id"].tolist()


def _posted(url: str) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def unrated(schedule: pd.DataFrame, site_data: Path, now: pd.Timestamp | None = None) -> list[str]:
    """Finished games whose raw file is out but that the site neither shows nor has tried."""
    season = int(schedule["season"].iloc[0])
    done = set()
    for path in (site_data / "no_ftn" / f"{season}_games.json", site_data / TRIED):
        if path.exists():
            done |= set(json.loads(path.read_text()))
    return [g for g in recent(schedule, CHECK_FOR, now)
            if g not in done and _posted(RAW_URL.format(season=season, game_id=g))]


def download(season: int, out_dir: Path = games.WEB_DIR) -> list[str]:
    """Raw files of the games missing from the nightly file. Clears the previous run's."""
    shutil.rmtree(RAW_DIR, ignore_errors=True)
    data.FRESH_PATH.unlink(missing_ok=True)
    nightly = set(pd.read_parquet(data.download(season), columns=["game_id"])["game_id"])
    got = []
    for game_id in recent(data.load_schedule(season), NIGHTLY_LATE):
        if game_id in nightly:
            continue
        path = RAW_DIR / str(season) / f"{game_id}.rds"
        path.parent.mkdir(parents=True, exist_ok=True)
        if data._fetch(RAW_URL.format(season=season, game_id=game_id), path, 0, True):
            got.append(game_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / TRIED).write_text(json.dumps(got) + "\n")
    return got


def finals() -> dict[str, dict]:
    """Final scores of the fresh games: the schedule can get them later than the plays."""
    if not data.FRESH_PATH.exists():
        return {}
    df = pd.read_parquet(data.FRESH_PATH, columns=["game_id", "away_score", "home_score", "qtr"])
    return {game_id: {"away_score": int(g["away_score"].iloc[0]), "home_score": int(g["home_score"].iloc[0]),
                      "overtime": bool(g["qtr"].max() > 4)}
            for game_id, g in df.groupby("game_id")}


if __name__ == "__main__":
    if sys.argv[1:2] == ["check"] and len(sys.argv) == 3:
        print(*unrated(data.load_schedule(data.CURRENT_SEASON), Path(sys.argv[2])))
    elif sys.argv[1:] == ["download"]:
        print("Not in the nightly file yet:", *(download(data.CURRENT_SEASON) or ["none"]))
    else:
        sys.exit(__doc__)
