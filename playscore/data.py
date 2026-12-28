"""Download nflverse data files and cache them locally."""
from __future__ import annotations

import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

RELEASES = "https://github.com/nflverse/nflverse-data/releases/download"
PBP_URL = RELEASES + "/pbp/play_by_play_{season}.parquet"
PARTICIPATION_URL = RELEASES + "/pbp_participation/pbp_participation_{season}.parquet"
SCHEDULE_URL = RELEASES + "/schedules/games.parquet"
FTN_URL = RELEASES + "/ftn_charting/ftn_charting_{season}.parquet"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
RETRY_WAITS = [10, 20, 40, 60]  # seconds between tries for a file that has to be there
FRESH_PATH = DATA_DIR / "fresh.parquet"  # games the nightly file doesn't have yet (see fresh.py)

CURRENT_SEASON = 2026
FIRST_SEASON = 2016   # first season used to train the Phase 2 model
FIRST_FTN_SEASON = 2022

# Only the columns the scorer needs (the full file has ~370).
COLUMNS = [
    "play_id", "game_id", "season", "week", "game_date", "season_type",
    "home_team", "away_team", "posteam", "defteam",
    "qtr", "quarter_seconds_remaining", "half_seconds_remaining", "game_seconds_remaining",
    "down", "ydstogo", "yardline_100", "score_differential",
    "posteam_timeouts_remaining", "defteam_timeouts_remaining",
    "play_type", "pass", "rush", "qb_dropback", "qb_scramble", "sack", "interception",
    "fumble_lost", "touchdown", "first_down", "yards_gained", "air_yards",
    "shotgun", "no_huddle", "pass_length", "pass_location", "run_location",
    "qb_kneel", "qb_spike", "two_point_attempt", "aborted_play",
    "penalty", "penalty_team", "penalty_yards",
    "ep", "epa", "wp", "wpa", "cp", "cpoe", "xpass",
    "complete_pass", "run_gap", "yards_after_catch", "xyac_mean_yardage",
    "passer_player_id", "rusher_player_id", "receiver_player_id",
    "passer_player_name", "rusher_player_name", "receiver_player_name",
    "desc",
]


def _download(url: str, path: Path, required: bool) -> None:
    """nflverse replaces a file by deleting it and uploading the new one, so a file that has
    to be there (`required`) can be missing for a moment: wait and try again."""
    for wait in [*(RETRY_WAITS if required else []), None]:
        try:
            urllib.request.urlretrieve(url, path)
            return
        except urllib.error.HTTPError as e:
            if wait is None or (e.code != 404 and e.code < 500):
                raise
            print(f"  got a {e.code}; trying again in {wait} s", flush=True)
            time.sleep(wait)


def _fetch(url: str, path: Path, max_age_hours: float | None, force: bool,
           required: bool = False) -> Path | None:
    """Download url to path unless a fresh enough copy exists. max_age_hours=None
    means a cached copy never expires (finished seasons don't change).
    Returns None if the file doesn't exist upstream (e.g. not published yet), unless it's
    `required`: then it raises, rather than carry on without the file or with an old copy."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # When we last downloaded it, recorded in a side file. The file's own mtime
    # can't be trusted: git sets it to checkout time, so a stale copy that was
    # committed to the repo used to look freshly downloaded.
    stamp = path.with_name(path.name + ".fetched")
    if max_age_hours is None:
        fresh = path.exists()
    else:
        fetched = float(stamp.read_text()) if stamp.exists() and path.exists() else 0.0
        fresh = (time.time() - fetched) < max_age_hours * 3600
    if force or not fresh:
        print(f"Downloading {url}")
        tmp = path.with_suffix(".part")
        try:
            _download(url, tmp, required)
        except urllib.error.HTTPError as e:
            if e.code == 404 and not required:
                print("  not published yet")
                return path if path.exists() else None
            raise
        tmp.replace(path)
        stamp.write_text(str(time.time()))
    return path


def _max_age(season: int, max_age_hours: float) -> float | None:
    return max_age_hours if season >= CURRENT_SEASON else None


def download(season: int, max_age_hours: float = 12, force: bool = False) -> Path:
    """Play-by-play file for one season."""
    path = DATA_DIR / f"play_by_play_{season}.parquet"
    return _fetch(PBP_URL.format(season=season), path, _max_age(season, max_age_hours), force,
                  required=True)


def load(season: int, **kwargs) -> pd.DataFrame:
    path = download(season, **kwargs)
    df = pd.read_parquet(path, columns=COLUMNS)
    if season == CURRENT_SEASON and FRESH_PATH.exists():
        fresh = pd.read_parquet(FRESH_PATH, columns=COLUMNS)
        fresh = fresh[~fresh["game_id"].isin(df["game_id"])]
        if not fresh.empty:
            df = pd.concat([df, fresh], ignore_index=True)
    return df


def load_many(seasons, **kwargs) -> pd.DataFrame:
    return pd.concat([load(s, **kwargs) for s in seasons], ignore_index=True)


def load_participation(season: int, max_age_hours: float = 12, force: bool = False):
    """Formation, box count, coverage (man/zone, shell) and pressure per play.
    Published after each season, so the current season is usually missing (None)."""
    path = DATA_DIR / f"pbp_participation_{season}.parquet"
    path = _fetch(PARTICIPATION_URL.format(season=season), path,
                  _max_age(season, max_age_hours), force)
    if path is None:
        return None
    df = pd.read_parquet(path, columns=[
        "nflverse_game_id", "play_id", "defenders_in_box", "was_pressure",
        "defense_man_zone_type", "defense_coverage_type",
    ])
    return df.rename(columns={"nflverse_game_id": "game_id"})


def load_ftn(season: int, max_age_hours: float = 12, force: bool = False):
    """FTN charting (box count, blitzers, play action, motion...). 2022 onward,
    updated during the season."""
    if season < FIRST_FTN_SEASON:
        return None
    path = DATA_DIR / f"ftn_charting_{season}.parquet"
    path = _fetch(FTN_URL.format(season=season), path, _max_age(season, max_age_hours), force)
    if path is None:
        return None
    df = pd.read_parquet(path, columns=[
        "nflverse_game_id", "nflverse_play_id", "n_defense_box", "n_blitzers",
        "n_pass_rushers", "is_play_action", "is_motion", "is_screen_pass", "is_rpo",
    ])
    return df.rename(columns={"nflverse_game_id": "game_id", "nflverse_play_id": "play_id"})


def load_schedule(season: int) -> pd.DataFrame:
    """Every scheduled game of one season, played or not."""
    path = _fetch(SCHEDULE_URL, DATA_DIR / "games.parquet", 12, False, required=True)
    df = pd.read_parquet(path, columns=[
        "game_id", "season", "week", "gameday", "gametime", "away_team", "home_team",
        "away_score", "home_score", "overtime", "location", "stadium"])
    return df[df["season"] == season].reset_index(drop=True)
