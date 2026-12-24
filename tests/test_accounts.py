"""Accounts: the pages, and the protections behind them."""
import re
import sqlite3
import time
from io import BytesIO

import pytest
from PIL import Image

from web.accounts import Settings, limits, passwords, pictures, store
from web.accounts.settings import from_env
from web.app import create_app

GOOD = "purple tractor lagoon"
SAME = {"Sec-Fetch-Site": "same-origin"}


class Outbox(list):
    def send(self, to, subject, body):
        self.append((to, subject, body))


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path, tmp_path, Settings("https://picks.test", tmp_path / "a.db", Outbox()))


@pytest.fixture
def mail(app):
    return app.extensions["accounts"].mailer


@pytest.fixture
def sql(app):
    con = store.connect(app.extensions["accounts"].database)
    yield con
    con.close()


class Browser:
    def __init__(self, app, address="203.0.113.1"):
        self.client = app.test_client()
        self.env = {"base_url": "https://picks.test", "headers": SAME | {"X-Forwarded-For": address}}

    def get(self, url):
        return self.client.get(url, **self.env)

    def post(self, url, **form):
        return self.client.post(url, data=form, **self.env)

    def name(self):
        """Who the site says is logged in."""
        m = re.search(r'aria-label="Your account, (\w+)"', self.get("/about").text)
        return m and m[1]


@pytest.fixture
def browser(app):
    return Browser(app)


def code_in(message):
    return re.search(r"https://picks\.test/\S+\?code=(\S+)", message[2])[1]


def join(app, mail, email="kit@example.com", username="Kit"):
    b = Browser(app)
    b.post("/signup", email=email)
    resp = b.post("/signup/finish", code=code_in(mail[-1]), username=username, password=GOOD)
    assert resp.status_code == 303, resp.text
    return b


def test_sign_up_log_out_and_log_in(app, mail, browser):
    assert "Check your email" in browser.post("/signup", email=" Kit@Example.com ").text
    assert mail[0][0] == "kit@example.com"
    code = code_in(mail[0])
    for _ in range(2):  # opening the link, as mail scanners do, doesn't use it up
        assert "Create account" in browser.get(f"/signup/finish?code={code}").text
    resp = browser.post("/signup/finish", code=code, username="Kit", password=GOOD)
    cookie = resp.headers["Set-Cookie"]
    assert cookie.startswith("__Host-session=")
    assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"))
    assert browser.name() == "Kit"
    assert browser.get(f"/signup/finish?code={code}").status_code == 400  # used

    browser.post("/logout")
    assert browser.name() is None
    assert browser.post("/login", email="kit@example.com", password="wrong password").status_code == 400
    assert browser.name() is None
    assert browser.post("/login", email="KIT@example.com", password=GOOD).status_code == 303
    assert browser.name() == "Kit"


def test_nothing_secret_is_stored(app, mail, sql):
    b = join(app, mail)
    Browser(app).post("/forgot", email="kit@example.com")
    everything = "\n".join(sql.iterdump())
    assert "$argon2id$v=19$m=19456,t=2,p=1$" in everything
    session = b.client.get_cookie("__Host-session", "picks.test").value
    for secret in (GOOD, session, code_in(mail[0]), code_in(mail[-1])):
        assert secret not in everything


def test_pages_dont_reveal_who_has_an_account(app, mail, browser):
    join(app, mail)
    for page in ("/signup", "/forgot"):
        known = browser.post(page, email="kit@example.com")
        unknown = browser.post(page, email="someone@example.com")
        assert known.status_code == unknown.status_code == 200
        assert known.text.replace("kit@", "someone@") == unknown.text
    assert [m[1] for m in mail[1:]] == ["You already have a Picklescores account",
                                        "Finish your Picklescores account",
                                        "Reset your Picklescores password"]
    wrong = browser.post("/login", email="kit@example.com", password="x" * 12)
    nobody = browser.post("/login", email="none@example.com", password="x" * 12)
    assert wrong.text.replace("kit@", "none@") == nobody.text


def test_reset_logs_out_everywhere(app, mail, browser):
    thief = join(app, mail)
    browser.post("/forgot", email="kit@example.com")
    code = code_in(mail[-1])
    assert browser.post("/reset", code=code, password="short").status_code == 400
    assert browser.post("/reset", code=code, password="a brand new sentence").status_code == 303
    assert browser.name() == "Kit" and thief.name() is None
    assert mail[-1][1] == "Your Picklescores password was changed"
    assert browser.post("/reset", code=code, password="yet another sentence").status_code == 400
    assert Browser(app).post("/login", email="kit@example.com", password=GOOD).status_code == 400


def test_links_expire_and_only_do_their_own_job(app, mail, browser, sql):
    join(app, mail)
    browser.post("/forgot", email="kit@example.com")
    reset = code_in(mail[-1])
    assert browser.get(f"/signup/finish?code={reset}").status_code == 400
    assert browser.get(f"/reset?code={reset}").status_code == 200
    sql.execute("UPDATE links SET expires_at = ?", (int(time.time()) - 1,))
    assert browser.get(f"/reset?code={reset}").status_code == 400


def test_sessions_end_after_30_days_without_a_visit(app, mail, sql):
    b = join(app, mail)
    sql.execute("UPDATE sessions SET last_seen = last_seen - ?", (2 * store.DAY,))
    assert "Set-Cookie" in b.get("/about").headers  # renewed
    assert "Set-Cookie" not in b.get("/about").headers
    sql.execute("UPDATE sessions SET last_seen = last_seen - ?", (31 * store.DAY,))
    assert b.name() is None


def test_login_tries_are_limited(app, mail):
    join(app, mail)
    guesser, owner = Browser(app, "198.51.100.9"), Browser(app)
    for _ in range(5):
        assert guesser.post("/login", email="kit@example.com", password="guess").status_code == 400
    assert guesser.post("/login", email="kit@example.com", password=GOOD).status_code == 429
    assert owner.post("/login", email="kit@example.com", password=GOOD).status_code == 303  # not locked out


def test_emails_are_limited(app, mail, browser):
    for _ in range(3):
        assert browser.post("/signup", email="a@example.com").status_code == 200
    assert browser.post("/signup", email="a@example.com").status_code == 429
    app.extensions["accounts"].emails_per_day = 4
    assert Browser(app, "192.0.2.1").post("/signup", email="b@example.com").status_code == 200
    assert Browser(app, "192.0.2.2").post("/signup", email="c@example.com").status_code == 429
    assert len(mail) == 4


def test_limits_count_a_home_as_one_visitor(sql):
    assert limits.network("2001:db8:1:2:aaaa::1") == limits.network("2001:db8:1:2:bbbb::9")
    assert limits.network("::ffff:203.0.113.1") == "203.0.113.1"
    assert limits.allow(sql, ("k", 1, 60)) and not limits.allow(sql, ("k", 1, 60))
    sql.execute("UPDATE tries SET at = at - 61")
    assert limits.allow(sql, ("k", 1, 60))


@pytest.mark.parametrize("headers, status", [
    ({"Sec-Fetch-Site": "cross-site"}, 403), ({"Sec-Fetch-Site": "same-site"}, 403), ({}, 403),
    ({"Origin": "https://evil.test"}, 403), ({"Origin": "https://picks.test"}, 303), (SAME, 303)])
def test_other_sites_cant_send_forms(app, mail, headers, status):
    b = join(app, mail)
    resp = b.client.post("/account/username", data={"username": "Changed"},
                         base_url="https://picks.test", headers=headers)
    assert resp.status_code == status
    assert b.name() == ("Changed" if status == 303 else "Kit")


@pytest.mark.parametrize("target, goes_to", [
    ("/account", "/account"), ("//evil.test", "/"), ("https://evil.test", "/"), ("/\\evil.test", "/"),
    ("/%0d%0aX: 1\r\n", "/")])
def test_login_only_goes_to_this_site(app, mail, browser, target, goes_to):
    join(app, mail)
    resp = browser.post("/login", email="kit@example.com", password=GOOD, next=target)
    assert resp.headers["Location"] == goes_to


@pytest.mark.parametrize("password, fine", [
    ("short", False), ("football2026!", False), ("P@ssw0rd1234", False), ("aaaaaaaaaaaaaa", False),
    ("83920174655", False), ("kit_smith rules", False), ("x" * 129, False), (GOOD, True), ("naïve über café", True)])
def test_password_rules(password, fine):
    assert (passwords.problem(password, "Kit_Smith") is None) == fine


def test_usernames(app, mail, browser):
    kit = join(app, mail)
    join(app, mail, "sam@example.com", "Sam")
    for bad in ("SAM", "ab", "a" * 21, "has space", "Kit<b>", "Admin_1", "pickle_scores"):
        assert kit.post("/account/username", username=bad).status_code == 400, bad
    assert kit.post("/account/username", username="kit_2").status_code == 303
    assert kit.name() == "kit_2"
    browser.post("/signup", email="new@example.com")
    code = code_in(mail[-1])
    assert "taken" in browser.post("/signup/finish", code=code, username="sam", password=GOOD).text
    assert browser.post("/signup/finish", code=code, username="Newest", password=GOOD).status_code == 303


def _photo(fmt, size=(900, 600), **options):
    out = BytesIO()
    Image.new("RGB", size, "red").save(out, fmt, **options)
    return out.getvalue()


def test_pictures(app, mail, sql):
    b = join(app, mail)
    exif = Image.Exif()
    exif[0x010E] = "taken at home"
    assert b.post("/account/picture", picture=(BytesIO(_photo("JPEG", exif=exif)), "me.jpg")).status_code == 303
    url = re.search(r"/pictures/[\w-]+", b.get("/account").text)[0]
    resp = Browser(app).get(url)
    assert resp.mimetype == "image/webp" and b"taken at home" not in resp.data
    assert Image.open(BytesIO(resp.data)).size == (256, 256)
    for bad in (b"<svg onload=alert(1)>", b"", _photo("PNG")[:200], _photo("BMP")):
        assert b.post("/account/picture", picture=(BytesIO(bad), "x.png")).status_code == 400
    assert b.post("/account/picture", picture=(BytesIO(b"x" * 13_000_000), "x.png")).status_code == 413
    b.post("/account/picture", remove="1")
    assert Browser(app).get(url).status_code == 404


def test_a_picture_with_too_many_pixels_is_refused():
    with pytest.raises(pictures.BadPicture, match="too many pixels"):
        pictures.shrink(BytesIO(_photo("PNG", (5000, 5000))))


def test_change_password_and_delete_ask_for_the_current_one(app, mail, sql):
    b, phone = join(app, mail), Browser(app)
    phone.post("/login", email="kit@example.com", password=GOOD)
    assert b.post("/account/password", current="nope", password="a brand new sentence").status_code == 400
    assert b.post("/account/password", current=GOOD, password="a brand new sentence").status_code == 303
    assert b.name() == "Kit" and phone.name() is None
    assert b.post("/account/delete", current=GOOD).status_code == 400
    assert b.post("/account/delete", current="a brand new sentence").status_code == 200
    assert b.name() is None
    for table in ("users", "sessions", "links"):
        assert sql.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_only_an_admin_sees_members(app, mail, browser):
    b = join(app, mail)
    assert browser.get("/admin/members").headers["Location"] == "/login?next=/admin/members"
    assert b.get("/admin/members").status_code == 404 and "Members" not in b.get("/about").text
    run = app.test_cli_runner().invoke
    assert run(args=["accounts", "set-role", "Kit@example.com", "admin"]).exit_code == 0
    assert "kit@example.com" in b.get("/admin/members").text and "Admin" in b.get("/account").text
    assert b.post("/account/username", username="picklescores").status_code == 303
    assert run(args=["accounts", "set-role", "nobody@example.com", "admin"]).exit_code != 0


def test_pages_about_you_arent_cached(app, mail, browser):
    b = join(app, mail)
    assert b.get("/about").headers["Cache-Control"] == "no-store"
    assert browser.get("/about").headers["Cache-Control"] == "no-cache"
    assert "max-age" in browser.get("/about").headers["Strict-Transport-Security"]
    for url in ("/login", "/signup", "/forgot"):
        html = browser.get(url).text
        assert " style=" not in html and "<script>" not in html


def test_accounts_stay_off_until_email_is_set_up(tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    assert from_env(debug=False) is None
    client = create_app(tmp_path, tmp_path).test_client()
    assert client.get("/login").status_code == 404 and "Log in" not in client.get("/about").text
    assert not list(tmp_path.iterdir())
    for name, value in dict(PLAYSCORE_SITE_URL="https://picks.test/", SMTP_HOST="smtp.test", SMTP_USER="u",
                            SMTP_PASSWORD="p", MAIL_FROM="Picks <hi@picks.test>").items():
        monkeypatch.setenv(name, value)
    assert from_env(debug=False).site_url == "https://picks.test"
    monkeypatch.setenv("PLAYSCORE_SITE_URL", "http://picks.test")
    assert from_env(debug=False) is None


def test_the_database_is_private_and_opens_twice(tmp_path):
    path = tmp_path / "x" / "a.db"
    store.prepare(path)
    store.prepare(path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == len(store.MIGRATIONS)
