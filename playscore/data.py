"""Download nflverse play-by-play data and cache it locally."""
from __future__ import annotations

import time
import urllib.request
from pathlib import Path

import pandas as pd

PBP_URL = "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{season}.parquet"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Only the columns Phase 1 needs (the full file has ~370). Later phases add more here.
COLUMNS = [
    "play_id", "game_id", "season", "week", "game_date", "season_type",
    "home_team", "away_team", "posteam", "defteam",
    "qtr", "quarter_seconds_remaining", "game_seconds_remaining",
    "down", "ydstogo", "yardline_100", "score_differential",
    "play_type", "pass", "rush", "qb_scramble", "sack", "interception",
    "fumble_lost", "touchdown", "first_down", "yards_gained", "air_yards",
    "qb_kneel", "qb_spike", "two_point_attempt", "aborted_play",
    "penalty", "penalty_team", "penalty_yards",
    "ep", "epa", "wp", "wpa", "cp", "cpoe", "xpass",
    "passer_player_name", "rusher_player_name", "receiver_player_name",
    "desc",
]


def download(season: int, max_age_hours: float = 12, force: bool = False) -> Path:
    """Download the season file unless a fresh enough copy is already cached."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"play_by_play_{season}.parquet"
    fresh = path.exists() and (time.time() - path.stat().st_mtime) < max_age_hours * 3600
    if force or not fresh:
        url = PBP_URL.format(season=season)
        print(f"Downloading {url}")
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(path)
    return path


def load(season: int, **kwargs) -> pd.DataFrame:
    path = download(season, **kwargs)
    return pd.read_parquet(path, columns=COLUMNS)
