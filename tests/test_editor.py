"""The admin's tools: write-ups, pictures and hand scores."""
import json
import re
import sqlite3
from io import BytesIO

import pytest
from PIL import Image

from tests.test_accounts import Browser, Outbox, _photo, join
from tests.test_website import _play
from web.accounts import Settings, store as accounts_store
from web.app import create_app

KEY = "2026_14_KC_CIN_1"
EDIT = f"/admin/plays/{KEY}"
BATCH = ("play_key,week,team,opponent,situation,description,program_score,process,result,execution,"
         "picked_because,my_score,notes\n"
         f'{KEY},14,KC,CIN,"Q3 10:41, 2&6, score diff -7",first play,99.9,98,98,98,top 10,,\n'
         '2026_14_LA_SF_500,14,SF,LA,"OT 0:30, -&10, score diff +0",batch only,40.5,41,42,43,middle,,\n')


@pytest.fixture
def app(tmp_path):
    (tmp_path / "no_ftn").mkdir()
    for name, count in (("top10", 10), ("top100", 100)):
        (tmp_path / "no_ftn" / f"2026_week14_{name}.json").write_text(
            json.dumps({"plays": [_play(i, count == 10) for i in range(1, count + 1)]}))
    (tmp_path / "2026_week14.md").write_text(f"# Week 14\n## {KEY}\nFrom the *file*.\n")
    (tmp_path / "2026_week14.csv").write_text(BATCH)
    return create_app(tmp_path, tmp_path, Settings("https://picks.test", tmp_path / "a.db", Outbox()), tmp_path)


@pytest.fixture
def admin(app):
    b = join(app, app.extensions["accounts"].mailer)
    app.test_cli_runner().invoke(args=["accounts", "set-role", "kit@example.com", "admin"])
    return b


@pytest.fixture
def visitor(app):
    return Browser(app, "198.51.100.7")


def upload(fmt="PNG", **options):
    return BytesIO(_photo(fmt, **options)), "play.png"


def test_only_an_admin_gets_in(app, admin, visitor):
    member = join(app, app.extensions["accounts"].mailer, "sam@example.com", "Sam")
    for url in (EDIT, "/admin/review", "/admin/review/2026/14"):
        assert admin.get(url).status_code in (200, 302)
        assert "/login" in visitor.get(url).headers["Location"]
        assert member.get(url).status_code == 404
    for url in (EDIT, "/admin/review/2026/14"):
        assert visitor.post(url, text="x").status_code == 303 and member.post(url, text="x").status_code == 404
    assert "/admin/" in admin.get("/2026/week/14").text and "/admin/" in admin.get("/2026/week/14/top100").text
    for other in (member, visitor):
        assert "/admin/" not in other.get("/2026/week/14").text + other.get("/2026/week/14/top100").text


def test_a_writeup_replaces_the_one_in_the_file(admin, visitor):
    assert "From the <em>file</em>." in visitor.get("/2026/week/14").text
    assert "From the *file*." in admin.get(EDIT).text  # starts from it
    admin.post(EDIT, text="From the *file*.", score="50")  # unchanged, so the file still counts
    assert admin.post(EDIT, text="A **great** call.\r\nSecond line.").status_code == 303
    html = visitor.get("/2026/week/14").text
    assert "A <strong>great</strong> call.<br" in html and "file" not in html
    admin.post(EDIT, text=" ")
    assert 'class="writeup"' not in visitor.get("/2026/week/14").text  # emptied, so nothing shows


def test_pictures_on_a_play(admin, visitor):
    assert admin.post(EDIT, picture=upload(size=(3000, 1500)), caption='The "slot" route').status_code == 303
    html = visitor.get("/2026/week/14").text
    assert 'alt="The &#34;slot&#34; route" width="1600" height="800"' in html
    url = re.search(r"/plays/pictures/[\w-]+", html)[0]
    resp = visitor.get(url)
    assert resp.mimetype == "image/webp" and Image.open(BytesIO(resp.data)).size == (1600, 800)

    # A bad file keeps what was typed and saves nothing.
    bad = admin.post(EDIT, text="Typed text", picture=(BytesIO(b"<svg/>"), "x.svg"))
    assert bad.status_code == 400 and "Typed text" in bad.text and "Typed text" not in visitor.get("/2026/week/14").text

    for _ in range(3):
        assert admin.post(EDIT, picture=upload()).status_code == 303
    assert "can have 4 pictures" in admin.post(EDIT, picture=upload()).text
    admin.post(EDIT, **{"remove-1": "on", "caption-2": "New caption"})
    html = visitor.get("/2026/week/14").text
    assert html.count("<figure><a") == 3 and "New caption" in html and visitor.get(url).status_code == 404


def test_a_see_through_drawing_gets_a_white_background(admin, visitor):
    out = BytesIO()
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(out, "PNG")
    out.seek(0)
    admin.post(EDIT, picture=(out, "x.png"))
    url = re.search(r"/plays/pictures/[\w-]+", visitor.get("/2026/week/14").text)[0]
    assert Image.open(BytesIO(visitor.get(url).data)).convert("RGB").getpixel((5, 5)) == (255, 255, 255)


def test_scoring_the_week(app, admin, visitor):
    page = "/admin/review/2026/14"
    assert admin.get("/admin/review").headers["Location"] == page
    html = admin.get(page).text
    assert 'value="99.9"' in html and 'value="40.5"' in html and "0 of 2 scored" in html
    assert "OT 0:30, tied" in html
    other = "2026_14_LA_SF_500"
    bad = admin.post(page, **{f"score-{KEY}": "80", f"score-{other}": "101"})
    assert bad.status_code == 400 and 'value="80"' in bad.text and bad.text.count('class="wrong"') == 1
    assert visitor.get("/hand-scores.csv").text.count("\n") == 1  # nothing was saved

    admin.post(page, **{f"score-{KEY}": "80,25", f"score-{other}": "40.5", f"notes-{other}": "secret note"})
    assert "2 of 2 scored" in admin.get(page).text
    resp = visitor.get("/hand-scores.csv")
    assert resp.text == ("play_key,week,program_score,my_score\n"
                         f"{KEY},14,99.9,80.2\n{other},14,40.5,40.5\n")
    assert "Your score: 80.2" in admin.get("/2026/week/14").text
    assert "Your score" not in visitor.get("/2026/week/14").text
    admin.post(page, **{f"score-{KEY}": "", f"score-{other}": "0"})  # emptied: left out again
    assert visitor.get("/hand-scores.csv").text.endswith(f"my_score\n{other},14,40.5,0.0\n")


@pytest.mark.parametrize("score", ["nan", "inf", "-1", "100.1", "1e1", "ten"])
def test_scores_are_0_to_100(admin, visitor, score):
    assert admin.post(EDIT, score=score).status_code == 400
    assert visitor.get("/hand-scores.csv").text.count("\n") == 1


def test_other_plays(admin):
    admin.post("/admin/plays/2026_14_KC_CIN_77", score="12")  # only in the top 100
    assert "visitors won" in admin.get("/admin/plays/2026_14_KC_CIN_77").text
    assert "Other plays you scored" in admin.get("/admin/review/2026/14").text
    for key in ("2026_14_KC_CIN_999", "2026_99_KC_CIN_1", "nope"):
        assert admin.get(f"/admin/plays/{key}").status_code == 404
    assert admin.get("/admin/review/2026/3").status_code == 404


def test_nothing_the_content_policy_blocks(admin):
    admin.post(EDIT, picture=upload())
    for url in (EDIT, "/admin/review/2026/14", "/2026/week/14"):
        html = admin.get(url).text
        assert " style=" not in html and "<style" not in html and "<script>" not in html


def test_an_older_database_is_brought_up_to_date(tmp_path):
    path = tmp_path / "a.db"
    con = sqlite3.connect(path)
    con.executescript(accounts_store.MIGRATIONS[0] + "PRAGMA user_version = 1;"
                      "INSERT INTO users (email, username, password_hash, created_at) VALUES ('a@b.c', 'Kit', 'x', 1);")
    con.close()
    accounts_store.prepare(path)
    con = sqlite3.connect(path)
    assert con.execute("SELECT username FROM users").fetchone() == ("Kit",)
    assert con.execute("SELECT COUNT(*) FROM hand_scores").fetchone() == (0,)
