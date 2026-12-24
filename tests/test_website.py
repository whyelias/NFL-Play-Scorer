"""The website: which weeks appear, the write-up files, and the pages."""
from datetime import date

import pandas as pd
import pytest

from playscore import website
from web import content
from web.app import create_app


def _play(rank, detailed=True):
    p = dict(rank=rank, play_key=f"2026_14_KC_CIN_{rank}", week=14, team="KC", opponent="CIN",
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
            for n in (10, 100):
                (tmp_path / output / f"2026_week{w}_top{n}.json").write_text(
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
        return pd.DataFrame(dict(play_key=keys, posteam="KC", defteam="CIN", desc="a -- play"))

    path = tmp_path / "2026_week14.md"
    assert website.add_writeup_headings(2026, 14, top("p1", "p2"), lambda r: "Q1")
    path.write_text(path.read_text().replace("## p2", "Mine.\n\n## p2"))
    assert not website.add_writeup_headings(2026, 14, top("p2", "p1"), lambda r: "Q1")
    assert website.add_writeup_headings(2026, 14, top("p1", "p3"), lambda r: "Q1")
    assert content.writeups(tmp_path, 2026, 14) == {"p1": "<p>Mine.</p>"}
    assert path.read_text().count("## p1") == 1 and "## p3" in path.read_text()
