"""The playoff bracket, checked against the last five postseasons (results from nflverse)."""
import csv
from collections import defaultdict
from pathlib import Path

import pytest

from web import playoffs
from web.app import create_app

SEEDS = {
    2021: ("TEN KC BUF CIN LV NE PIT", "GB TB DAL LA ARI SF PHI"),
    2022: ("KC BUF CIN JAX LAC BAL MIA", "PHI SF MIN TB DAL NYG SEA"),
    2023: ("BAL BUF KC HOU CLE MIA PIT", "SF DAL DET TB PHI LA GB"),
    2024: ("KC BUF BAL HOU LAC PIT DEN", "DET PHI TB LA MIN WAS GB"),
    2025: ("DEN NE JAX PIT HOU BUF LAC", "SEA CHI PHI CAR LA SF GB"),
}


@pytest.fixture(scope="module")
def seasons():
    found = defaultdict(list)
    with open(Path(__file__).parent / "results_2021_2025.csv") as f:
        for r in csv.DictReader(f):
            scores = [int(r[k]) if r[k] else None for k in ("away_score", "home_score")]
            found[int(r["season"])].append(dict(
                game_id=f"{r['season']}_{int(r['week']):02d}_{r['away_team']}_{r['home_team']}", week=int(r["week"]),
                date=r["gameday"], time=None, kickoff=None, away=r["away_team"], home=r["home_team"],
                away_score=scores[0], home_score=scores[1], overtime=False, neutral=False, stadium=None))
    return found


def _through(schedule, listed, played):
    """The schedule as it stood when games up to one week were listed and up to another played."""
    return [g if g["week"] <= played else g | dict(away_score=None, home_score=None)
            for g in schedule if g["week"] <= listed]


def _teams(match):
    return {s["team"] for s in match["sides"] if s}


@pytest.mark.parametrize("season", SEEDS)
@pytest.mark.parametrize("listed", [19, 22])
def test_seeds(seasons, season, listed):
    for conference, expected in zip(("AFC", "NFC"), SEEDS[season]):
        found = playoffs.seeds(_through(seasons[season], listed, listed), conference)
        assert " ".join(sorted(found, key=found.get)) == expected
        assert sorted(found.values()) == list(range(1, 8))


@pytest.mark.parametrize("season", SEEDS)
def test_lines_join_each_game_to_the_one_it_led_to(seasons, season):
    bracket = playoffs.bracket(seasons[season])
    for c in bracket["conferences"]:
        wild, divisional, (final,) = c["rounds"]
        assert c["linked"] and [len(wild), len(divisional)] == [4, 2]
        for i, m in enumerate(wild):
            assert (m["sides"][0]["team"] if m["kind"] == "bye" else m["game"]["winner"]) in _teams(divisional[i // 2])
        assert {m["game"]["winner"] for m in divisional} == _teams(final)
        assert final["game"]["winner"] in _teams(bracket["final"])
    assert [playoffs.CONFERENCE[s["team"]] for s in bracket["final"]["sides"]] == ["AFC", "NFC"]


def test_before_and_between_rounds(seasons):
    empty = playoffs.bracket(_through(seasons[2025], 18, 18))
    assert not any(_teams(m) for c in empty["conferences"] for r in c["rounds"] for m in r if m["sides"][0])
    afc = playoffs.bracket(_through(seasons[2025], 19, 18))["conferences"][0]
    assert not afc["linked"]  # who plays the top seed depends on the results
    assert _teams(afc["rounds"][1][0]) == {"DEN"} and afc["rounds"][1][1]["kind"] == "open"
    # Only one of the two Divisional games listed so far, and it isn't the top seed's.
    part = [g for g in _through(seasons[2025], 20, 19) if g["game_id"] != "2025_20_BUF_DEN"]
    top, other = playoffs.bracket(part)["conferences"][0]["rounds"][1]
    assert _teams(top) == {"DEN"} and _teams(other) == {"HOU", "NE"}


def test_a_tie_that_cannot_be_broken_leaves_the_seeds_out():
    wild = [dict(week=19, away=a, home=h, away_score=None, home_score=None)
            for a, h in (("LV", "BUF"), ("MIA", "BAL"), ("CLE", "HOU"))]
    assert playoffs.seeds(wild, "AFC") == {}


def test_pages(tmp_path, seasons):
    import json
    (tmp_path / "schedule").mkdir()
    (tmp_path / "schedule/2025.json").write_text(json.dumps(seasons[2025]))
    client = create_app(tmp_path, tmp_path).test_client()
    bracket = client.get("/scores/2025/playoffs").text
    assert bracket.count('class="match"') == 13 and "Champions" in bracket and " style=" not in bracket
    listing = client.get("/scores/2025/playoffs?view=list").text
    assert listing.count('class="game final"') == 13 and "Conference Championships" in listing
    assert client.get("/scores/2024/playoffs").status_code == 404
    assert "/scores/2025/playoffs" in client.get("/scores/2025/week/18").text
    assert "Playoff bracket" in client.get("/scores/2025/2025_22_SEA_NE").text
    (tmp_path / "schedule/2025.json").write_text(json.dumps(_through(seasons[2025], 18, 18)))
    assert "To be decided" in client.get("/scores/2025/playoffs").text
    assert "Matchups to be decided" in client.get("/scores/2025/playoffs?view=list").text
