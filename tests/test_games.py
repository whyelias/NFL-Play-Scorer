"""The Scores tab: the schedule and game files, which week opens, and the pages."""
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from playscore import db, games as scorer_games
from web import games
from web.app import create_app


def _schedule(rows):
    df = pd.DataFrame(rows, columns=["week", "away_team", "home_team", "gameday", "gametime", "away_score", "home_score"])
    df["game_id"] = [f"2026_{w:02d}_{a}_{h}" for w, a, h in zip(df.week, df.away_team, df.home_team)]
    return df.assign(season=2026, overtime=[1.0] + [None] * (len(df) - 1), location="Home", stadium="A Stadium")


@pytest.fixture
def site(tmp_path):
    late = [(18, f"A{i}", f"H{i}", "2099-01-10", "13:00", None, None) for i in range(12)]
    scorer_games.write_schedule(_schedule([
        (15, "KC", "CIN", "2026-12-20", "13:00", 20, 23),
        (15, "GB", "CHI", "2026-12-21", "20:15", 17, 10),
        (16, "BUF", "DEN", "2026-12-25", "16:30", None, None),
        (17, "SF", "SEA", "2099-01-03", "16:25", None, None), *late,
        (19, "LA", "TB", "2099-01-16", "16:30", None, None)]), tmp_path)
    n = 12
    plays = pd.DataFrame(dict(
        play_key=[f"2026_15_KC_CIN_{i}" for i in range(n)], play_id=range(n), game_id="2026_15_KC_CIN",
        season=2026, week=15, play_score=[None, *range(10, 10 * n, 10)], qtr=[1] * 6 + [5] * 6,
        quarter_seconds_remaining=[900 - i for i in range(n)], down=1, ydstogo=10, yardline_100=50,
        score_differential=0, posteam=["KC", "CIN"] * 6, defteam=["CIN", "KC"] * 6, desc="a <play>",
        process_score=50, result_score=40, execution_score=30, interception=0, fumble_lost=0,
        touchdown=0, first_down=0, sack=0))
    db.save(plays.sample(frac=1, random_state=1), 2026, tmp_path / "plays.db")
    assert scorer_games.write_games(2026, tmp_path / "plays.db", tmp_path / "no_ftn") == 1
    return tmp_path


def test_schedule_file(site):
    saved = {g["game_id"]: g for g in json.loads((site / "schedule/2026.json").read_text())}
    done = saved["2026_15_KC_CIN"]
    assert (done["away_score"], done["home_score"], done["overtime"]) == (20, 23, True)
    assert (done["time"], done["kickoff"]) == ("1:00 PM", "2026-12-20T18:00:00+00:00")
    assert saved["2026_16_BUF_DEN"]["away_score"] is None
    # Every Week 18 game at one time is a placeholder, a single playoff game isn't.
    assert saved["2026_18_A1_H1"]["time"] is None and saved["2026_19_LA_TB"]["time"] == "4:30 PM"


def test_game_files(site):
    plays = json.loads((site / "no_ftn/games/2026_15_KC_CIN.json").read_text())
    assert [p["play_key"][-2:].strip("_") for p in plays] == [str(i) for i in range(1, 12)]  # in order, not the unscored one
    assert plays[-1]["rank"] == 1 and plays[0]["rank"] == 11
    teams = json.loads((site / "no_ftn/2026_games.json").read_text())["2026_15_KC_CIN"]
    assert teams["KC"] == dict(plays=5, play_score=60.0, process_score=50.0, result_score=40.0, execution_score=30.0)


@pytest.mark.parametrize("now, week", [
    ("2026-09-01T00:00", 15), ("2026-12-22T15:00", 15), ("2026-12-24T12:00", 16), ("2026-12-29T00:00", 16)])
def test_current_week(site, now, week):
    schedule = json.loads((site / "schedule/2026.json").read_text())
    assert games.current_week(schedule, datetime.fromisoformat(now).replace(tzinfo=timezone.utc)) == week


def test_state():
    game = dict(kickoff="2026-12-25T21:30:00+00:00", away="BUF", home="DEN", away_score=None, home_score=None, overtime=False)
    before, after = (datetime(2026, 12, 25, h, tzinfo=timezone.utc) for h in (20, 22))
    assert games.with_state(game, before)["state"] == "pending"
    assert games.with_state(game, after)["state"] == "started"
    assert games.with_state(game | dict(away_score=24, home_score=20), after)["winner"] == "BUF"
    assert games.with_state(game | dict(away_score=20, home_score=20), after)["winner"] is None


def test_pages(site):
    client = create_app(site, site).test_client()
    assert client.get("/scores").headers["Location"].startswith("/scores/2026/week/")
    week = client.get("/scores/2026/week/15").text
    assert "Final, overtime" in week and "60.0 average play score" in week and "Monday, December 21" in week
    assert "Pending" in client.get("/scores/2026/week/17").text
    assert "Time to be announced" in client.get("/scores/2026/week/18").text
    assert client.get("/scores/2026/week/19").headers["Location"] == "/scores/2026/playoffs?view=list"
    game = client.get("/scores/2026/2026_15_KC_CIN").text
    assert "Best plays" in game and "Overtime</h3>" in game and "a &lt;play&gt;" in game
    assert "scored with FTN data yet" in client.get("/scores/2026/2026_15_KC_CIN?data=with_ftn").text
    assert "been rated yet" in client.get("/scores/2026/2026_15_GB_CHI").text
    assert "been played yet" in client.get("/scores/2026/2026_17_SF_SEA").text
    for page in (week, game):
        assert " style=" not in page and "<style" not in page


@pytest.mark.parametrize("url", ["/scores/2026/week/9", "/scores/2025/week/15", "/scores/2026/nope",
                                 "/scores/2026/..%2f2026_games", "/scores/2026/week/15?data=../x"])
def test_unknown_games_are_404(site, url):
    assert create_app(site, site).test_client().get(url).status_code == 404
