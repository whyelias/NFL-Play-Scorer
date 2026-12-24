"""The website: which weeks appear, the write-up files, and the pages."""
from datetime import date

import pandas as pd
import pytest

from playscore import db, website
from web import content, field, playtext
from web.app import create_app


def _play(rank, detailed=True):
    p = dict(rank=rank, yardline_100=36, outcome=None, play_key=f"2026_14_KC_CIN_{rank}", week=14, team="KC", opponent="CIN",
             clock="Q3 10:41", down=2, distance=6, score_diff=-7, description=f"play <{rank}>",
             play_score=99.9, process_score=98.0, result_score=98.6, execution_score=98.3)
    if detailed:
        p |= dict(
            result=dict(epa=2.6, wpa=0.094, yards=21),
            process=dict(call="pass", formation="shotgun", box=None, matchup_favours="pass",
                         call_edge_epa=0.074, key_player_role="receiver", key_player_fit_epa=0.17),
            execution=dict(kind="throw", expected_epa=0.1, over_expected_epa=2.5,
                           completion_prob=0.75, air_yards=3))
    return p


@pytest.fixture
def client(tmp_path):
    import json
    for output, weeks in (("no_ftn", (13, 14)), ("with_ftn", (13,))):
        (tmp_path / output).mkdir()
        for w in weeks:
            for name, n in (("top10", 10), ("worst10", 10), ("top100", 100)):
                if (output, w, name) == ("no_ftn", 13, "worst10"):
                    continue  # a list the scorer hasn't written yet
                (tmp_path / output / f"2026_week{w}_{name}.json").write_text(
                    json.dumps({"plays": [_play(i, n == 10) for i in range(1, n + 1)]}))
    (tmp_path / "2026_week14.md").write_text(
        "# Week 14\n<!-- intro\n## not_a_heading\n-->\n## 2026_14_KC_CIN_1\n<!-- note -->\n\n"
        "What a **throw**.\n\n## 2026_14_KC_CIN_2\n<!-- note -->\n\n")
    return create_app(tmp_path, tmp_path).test_client()


def test_home_goes_to_the_latest_week(client):
    assert client.get("/").headers["Location"] == "/2026/week/14"


def test_top10_shows_writeups_and_escapes_play_text(client):
    html = client.get("/2026/week/14").text
    assert "What a <strong>throw</strong>." in html
    assert html.count('class="writeup"') == 1  # the blank one shows nothing
    assert "play &lt;1&gt;" in html
    assert "2nd &amp; 6, down 7" in html


def test_top100_and_the_ftn_switch(client):
    assert client.get("/2026/week/14/top100").text.count("<tr>") == 101
    assert client.get("/2026/week/13?data=with_ftn").text.count('class="card"') == 10
    assert "scored with FTN data yet" in client.get("/2026/week/14?data=with_ftn").text


def test_worst10(client):
    html = client.get("/2026/week/14/worst10").text
    assert html.count('class="card"') == 10 and '<body class="worst10">' in html
    missing = client.get("/2026/week/13/worst10")
    assert missing.status_code == 200 and "after the next scoring run" in missing.text


@pytest.mark.parametrize("url", ["/about", "/how-it-works", "/contact", "/forum", "/scores"])
def test_other_pages(client, url):
    assert client.get(url).status_code == 200


def test_nothing_the_content_policy_blocks(client):
    for url in ("/2026/week/14", "/2026/week/14/top100", "/how-it-works"):
        html = client.get(url).text
        assert " style=" not in html and "<style" not in html and "<script>" not in html


@pytest.mark.parametrize("text, expected", [
    ("(10:41) (Shotgun) 15-P.Mahomes pass short right to 87-T.Kelce for 21 yards, TOUCHDOWN.",
     "P.\u00a0Mahomes pass short right to T.\u00a0Kelce for 21 yards, touchdown."),
    ("(1:18) 9-A.Bee pass to 5-C.Dee to KC 1. The Replay Official reviewed the ruling, and the play "
     "was REVERSED. (Shotgun) 9-A.Bee pass to 5-C.Dee for 2 yards (1-E.Eff; 2-G.Gee) [3-H.Aitch].",
     "A.\u00a0Bee pass to C.\u00a0Dee for 2 yards."),
    ("(:25) 6-B.May sacked at TB 25 for -6 yards (sack split by 1-A.Bee and 2-C.Dee). FUMBLES (1-A.Bee), "
     "RECOVERED by KC-3-E.Eff at TB 20. Penalty on TB-7-G.Gee, Offensive Holding, declined.",
     "B.\u00a0May sacked at TB 25 for -6 yards. Fumbles, recovered by KC E.\u00a0Eff at TB 20."),
])
def test_headline(text, expected):
    assert playtext.headline(text) == expected


def _field(description, yardline_100, yards, air, outcome=None):
    p = _play(1) | dict(description=description, yardline_100=yardline_100, outcome=outcome)
    p["result"] = dict(yards=yards)
    p["execution"] = dict(air_yards=air)
    return field.drawing(p)


def test_field_drawing():
    td = _field("pass deep left to X for 42 yards, TOUCHDOWN.", 42, 42, 37, "touchdown")
    assert td["caption"] == "From the CIN 42: 37 yards in the air, 5 yards after the catch"
    assert td["end"][0] == td["goal"] and td["y1"] < td["y0"] and not td["lost"]
    sack = _field("sacked at KC 11 for -9 yards", 80, -9, None, "sack")
    assert sack["end"][0] < sack["start"] and sack["caption"] == "From the KC 20: loss of 9 yards"
    pick = _field("pass short right intended for X INTERCEPTED by Y", 50, 0, 12, "interception")
    assert pick["lost"] and pick["run"] is None
    assert pick["caption"] == "From midfield: intercepted, thrown 12 yards downfield"
    assert _field("run", None, 3, None) is None


def test_write_weeks_makes_a_worst_10(tmp_path):
    n = 30
    db.save(pd.DataFrame(dict(
        play_key=[f"p{i}" for i in range(n)], season=2026, week=14, play_score=[None, *range(1, n)],
        qtr=1, quarter_seconds_remaining=60, down=1, ydstogo=10, yardline_100=50, score_differential=0,
        posteam="KC", defteam="CIN", desc="x", process_score=1, result_score=1, execution_score=1,
        interception=0, fumble_lost=0, touchdown=0, first_down=0, sack=0, game_id="g", play_id=1, wp=.5,
        epa=0, wpa=0, yards_gained=0, call="run", shotgun=0, matchup_favours="run", call_adv_matchup=0,
        fit_role="rusher", player_fit=0, exec_kind="run", xepa_exec=0, execution_raw=0)),
        2026, tmp_path / "plays.db")
    featured = website.write_weeks(2026, [14], tmp_path / "plays.db", tmp_path / "out", variant="no_ftn",
                                   weeks_covered=14, weights={})
    worst = content.plays(tmp_path, "out", 2026, 14, "worst10")["plays"]
    assert [p["play_key"] for p in worst] == [f"p{i}" for i in range(1, 11)]  # not the unscored p0
    assert len(featured[14]) == 20


@pytest.mark.parametrize("url", ["/2026/week/9", "/2025/week/14", "/2026/week/14?data=../x", "/nope"])
def test_unknown_pages_are_404(client, url):
    assert client.get(url).status_code == 404


def test_no_results_yet(tmp_path):
    client = create_app(tmp_path, tmp_path).test_client()
    assert client.get("/").status_code == 503
    assert client.get("/healthz").status_code == 200


def test_only_finished_weeks_count():
    schedule = pd.DataFrame(
        [("a", 15, "2026-12-17"), ("b", 15, "2026-12-21"),
         ("c", 16, "2026-12-24"), ("d", 16, "2026-12-28"), ("e", 17, "2027-01-03")],
        columns=["game_id", "week", "gameday"])
    today = date(2026, 12, 25)
    assert website.complete_weeks(schedule, {"a", "b", "c"}, today) == [15]
    assert website.complete_weeks(schedule, {"a", "c"}, today) == []  # Monday's game not in yet
    # A cancelled game doesn't hold its week back forever.
    assert website.complete_weeks(schedule, {"a", "c"}, date(2027, 1, 2)) == [15]


def test_writeup_headings_never_touch_existing_text(tmp_path, monkeypatch):
    monkeypatch.setattr(website, "WRITEUPS_DIR", tmp_path)

    def top(*keys):
        return pd.DataFrame(dict(play_key=keys, list_name="Top 10", posteam="KC", defteam="CIN", desc="a -- play"))

    path = tmp_path / "2026_week14.md"
    assert website.add_writeup_headings(2026, 14, top("p1", "p2"), lambda r: "Q1")
    path.write_text(path.read_text().replace("## p2", "Mine.\n\n## p2"))
    assert not website.add_writeup_headings(2026, 14, top("p2", "p1"), lambda r: "Q1")
    assert website.add_writeup_headings(2026, 14, top("p1", "p3"), lambda r: "Q1")
    assert content.writeups(tmp_path, 2026, 14) == {"p1": "<p>Mine.</p>"}
    assert path.read_text().count("## p1") == 1 and "## p3" in path.read_text()
