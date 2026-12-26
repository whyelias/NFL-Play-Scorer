"""Games rated before nflverse's nightly file has them."""
import json

import pandas as pd
import pytest

from playscore import data, fresh, games

NOW = pd.Timestamp("2026-12-26T06:00", tz="UTC")


@pytest.fixture
def schedule():
    df = pd.DataFrame([
        ("2026_16_HOU_PHI", "2026-12-24", "20:15"),  # yesterday
        ("2026_16_BUF_DEN", "2026-12-25", "18:30"),  # over
        ("2026_16_LA_SEA", "2026-12-25", "20:15"),   # over
        ("2026_16_NE_NYJ", "2026-12-25", "23:30"),   # still on
        ("2026_16_SF_KC", "2026-12-27", "16:25")], columns=["game_id", "gameday", "gametime"])
    return df.assign(season=2026, week=16, away_team="A", home_team="H", away_score=None, home_score=None,
                     overtime=None, location="Home", stadium=None)


def test_recent(schedule):
    assert fresh.recent(schedule, fresh.CHECK_FOR, NOW) == ["2026_16_BUF_DEN", "2026_16_LA_SEA"]
    assert "2026_16_HOU_PHI" in fresh.recent(schedule, fresh.NIGHTLY_LATE, NOW)


def test_unrated(schedule, tmp_path, monkeypatch):
    monkeypatch.setattr(fresh, "_posted", lambda url: "raw_pbp_2026/" in url)
    assert fresh.unrated(schedule, tmp_path, NOW) == ["2026_16_BUF_DEN", "2026_16_LA_SEA"]
    (tmp_path / "no_ftn").mkdir()
    (tmp_path / "no_ftn/2026_games.json").write_text('{"2026_16_BUF_DEN": {}}')
    assert fresh.unrated(schedule, tmp_path, NOW) == ["2026_16_LA_SEA"]
    (tmp_path / fresh.TRIED).write_text('["2026_16_LA_SEA"]')
    assert fresh.unrated(schedule, tmp_path, NOW) == []
    (tmp_path / fresh.TRIED).unlink()
    monkeypatch.setattr(fresh, "_posted", lambda url: False)
    assert fresh.unrated(schedule, tmp_path, NOW) == []


def test_load_adds_only_games_the_nightly_file_lacks(tmp_path, monkeypatch):
    def pbp(rows):
        df = pd.DataFrame(rows, columns=["game_id", "desc", "qtr", "away_score", "home_score"])
        return df.reindex(columns=[*data.COLUMNS, "away_score", "home_score"])
    pbp([("a", "nightly", 1, 0, 0)]).to_parquet(tmp_path / "nightly.parquet")
    pbp([("a", "fresh", 4, 7, 3), ("b", "fresh", 4, 20, 23), ("b", "fresh", 5, 20, 23)]).to_parquet(tmp_path / "fresh.parquet")
    monkeypatch.setattr(data, "download", lambda season: tmp_path / "nightly.parquet")
    monkeypatch.setattr(data, "FRESH_PATH", tmp_path / "fresh.parquet")
    df = data.load(data.CURRENT_SEASON)
    assert list(zip(df.game_id, df.desc)) == [("a", "nightly"), ("b", "fresh"), ("b", "fresh")]
    assert len(data.load(data.CURRENT_SEASON - 1)) == 1
    assert fresh.finals()["b"] == dict(away_score=20, home_score=23, overtime=True)


def test_final_score_stays_until_the_schedule_has_it(schedule, tmp_path):
    final = {"2026_16_LA_SEA": dict(away_score=13, home_score=20, overtime=False)}
    games.write_schedule(schedule, tmp_path / "scored", final)
    known = games.published_finals(tmp_path / "scored", 2026)
    assert known == final
    path = games.write_schedule(schedule, tmp_path / "checked", known)
    assert path.read_text() == (tmp_path / "scored/schedule/2026.json").read_text()
    schedule.loc[2, ["away_score", "home_score", "overtime"]] = [13, 21, 0]  # the schedule wins
    saved = {g["game_id"]: g for g in json.loads(games.write_schedule(schedule, tmp_path, known).read_text())}
    assert saved["2026_16_LA_SEA"]["home_score"] == 21 and saved["2026_16_SF_KC"]["home_score"] is None
