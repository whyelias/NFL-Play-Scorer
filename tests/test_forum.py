"""The forum: posting, the filter, reports and the admin's review."""
import re

import pytest

from tests.test_accounts import SAME, Browser, Outbox, code_in, join
from web.accounts import Settings, store as accounts
from web.app import create_app
from web.forum import store, text as writing

DAY = 86400
HELD, REFUSED = "that ref deserves to die", "kill yourself"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path, tmp_path, Settings("https://picks.test", tmp_path / "a.db", Outbox()))


@pytest.fixture
def mail(app):
    return app.extensions["accounts"].mailer


@pytest.fixture
def sql(app):
    con = accounts.connect(app.extensions["accounts"].database)
    yield con
    con.close()


@pytest.fixture
def admin(app, mail):
    b = join(app, mail, "boss@example.com", "Boss")
    app.test_cli_runner().invoke(args=["accounts", "set-role", "boss@example.com", "admin"])
    return b


@pytest.fixture
def kit(app, mail):
    return join(app, mail)


@pytest.fixture
def sam(app, mail):
    return join(app, mail, "sam@example.com", "Sam")


@pytest.fixture
def visitor(app):
    return Browser(app, "198.51.100.7")


def start(who, title="Best play of Week 14", text="It has to be the flea flicker."):
    resp = who.post("/forum/new", category="plays", title=title, text=text)
    return re.search(r"/forum/(\d+)\?", resp.headers["Location"])[1] if resp.status_code == 303 else resp


def reply(who, topic, text):
    return who.post(f"/forum/{topic}/reply", text=text)


def newest(sql):
    return sql.execute("SELECT * FROM forum_posts ORDER BY id DESC LIMIT 1").fetchone()


def judge(admin, sql, decision, post=None, **more):
    row = sql.execute("SELECT * FROM forum_posts WHERE id = ?", (post or newest(sql)["id"],)).fetchone()
    last = sql.execute("SELECT MAX(id) FROM forum_reports").fetchone()[0] or 0
    return admin.post(f"/admin/forum/posts/{row['id']}",
                      **{"decision": decision, "reason": "threat", "revision": row["revision"],
                         "last_report": last} | more)


def test_posting_needs_an_account_and_reading_does_not(kit, visitor):
    assert "Nothing here yet" in visitor.get("/forum").text
    topic = start(kit)
    assert "flea flicker" in visitor.get(f"/forum/{topic}").text and "Kit" in visitor.get("/forum").text
    assert "/login" in visitor.get("/forum/new").headers["Location"]
    assert "/login" in reply(visitor, topic, "hello").headers["Location"]
    assert "hello" not in visitor.get(f"/forum/{topic}").text
    assert "/login" in visitor.get("/forum/posts/1/report").headers["Location"]


def test_topics_and_replies(kit, sam, visitor, sql):
    first, second = start(kit), start(sam, "Worst call", "That punt.")
    page = visitor.get("/forum").text
    assert page.index("Worst call") < page.index("Best play")
    sql.execute("UPDATE forum_posts SET created_at = created_at - 100")
    assert reply(sam, first, "Agreed.").status_code == 303
    page = visitor.get("/forum").text
    assert page.index("Best play") < page.index("Worst call") and "<b>1</b> reply" in page
    assert "Best play" not in visitor.get("/forum?in=games").text
    assert visitor.get("/forum?in=nope").status_code == visitor.get("/forum/99").status_code == 404
    assert second != first


def test_what_is_typed_never_becomes_html(kit, visitor):
    topic = start(kit, "<b>Bold</b> title", "<script>alert(1)</script>\r\nhttps://picklescores.org/a?b=1&c=\"x\" (see).")
    html = visitor.get(f"/forum/{topic}").text
    assert "<script>alert" not in html and "<b>Bold" not in html and "&lt;script&gt;" in html
    assert '<a href="https://picklescores.org/a?b=1&amp;c=" rel="nofollow ugc noopener">' in html
    assert writing.render("one\ntwo\n\nthree") == "<p>one<br>two</p>\n<p>three</p>"
    assert "javascript" not in re.findall(r'href="([^"]*)', str(writing.render("javascript:alert(1)")))


@pytest.mark.parametrize("form", [{"title": "ab"}, {"title": "x" * 121}, {"text": " \n "}, {"text": "x" * 10001},
                                  {"category": "nope"}])
def test_incomplete_topics_keep_what_was_typed(kit, visitor, form):
    resp = kit.post("/forum/new", **{"category": "games", "title": "My title", "text": "My text"} | form)
    assert resp.status_code == 400 and ("My title" in resp.text or "My text" in resp.text)
    assert "Nothing here yet" in visitor.get("/forum").text


def test_a_double_press_posts_once(kit, sql):
    topic = start(kit)
    assert start(kit) == topic
    reply(kit, topic, "Same"), reply(kit, topic, "Same")
    assert sql.execute("SELECT COUNT(*) FROM forum_posts").fetchone()[0] == 2


def test_flagged_posts_are_hidden_until_an_admin_decides(admin, kit, visitor, sql, mail):
    topic = start(admin)
    mail.clear()
    assert reply(kit, topic, HELD).status_code == 303
    url = f"/forum/{topic}"
    assert "deserves to die" not in visitor.get(url).text and "0</b> replies" in visitor.get("/forum").text
    assert "Waiting for a moderator" in kit.get(url).text and "Waiting for a moderator" in kit.get("/forum/mine").text
    assert "Held for review" in admin.get(url).text and "deserves to die" in admin.get("/admin/forum").text
    assert 'value="threat" selected' in admin.get("/admin/forum").text
    assert 'class="count">1<' in admin.get("/about").text

    assert [m[0] for m in mail] == ["boss@example.com"] and "https://picks.test/admin/forum" in mail[0][2]
    reply(kit, topic, HELD + " again")
    assert len(mail) == 1  # one email, not one per post

    judge(admin, sql, "remove")
    assert "deserves" not in visitor.get(url).text and "Removed: threats or violence" in kit.get(url).text
    judge(admin, sql, "keep", post=2)
    assert "deserves to die" in visitor.get(url).text and "Nothing is waiting" in admin.get("/admin/forum").text
    reply(kit, topic, HELD + ", really")
    assert len(mail) == 2  # the queue was cleared, so the next one is news


def test_a_held_topic_is_hidden(admin, kit, sam, visitor, sql):
    topic = start(kit, HELD, "text")
    for who in (sam, visitor):
        assert who.get(f"/forum/{topic}").status_code == 404 and HELD not in who.get("/forum").text
        assert who.get("/forum/posts/1").status_code == 404
    assert reply(sam, topic, "hi").status_code == 404 and reply(kit, topic, "hi").status_code == 403
    judge(admin, sql, "keep")
    assert HELD in visitor.get("/forum").text


def test_the_worst_is_removed_at_once_and_can_be_put_back(admin, kit, sam, visitor, sql, mail):
    topic = start(sam)
    mail.clear()
    resp = reply(kit, topic, REFUSED)
    assert resp.status_code == 400 and "published" in resp.text and not mail
    assert REFUSED not in visitor.get(f"/forum/{topic}").text
    assert "Nothing is waiting" in admin.get("/admin/forum").text
    assert "removed by the filter" in admin.get("/admin/forum").text
    judge(admin, sql, "keep")
    assert REFUSED in visitor.get(f"/forum/{topic}").text


def test_every_report_waits_for_a_person(admin, kit, sam, visitor, sql, mail):
    topic = start(kit)
    mail.clear()
    url = "/forum/posts/1/report"
    assert kit.get(url).status_code == 404  # your own
    assert sam.post(url, reason="nope").status_code == 400
    for _ in range(2):  # twice from one person is one report
        assert "A moderator will read it" in sam.post(url, reason="spam", details="Buy <i>this</i>").text
    assert len(mail) == 1 and "flea flicker" in visitor.get(f"/forum/{topic}").text  # stays up
    # The author can't get out of it by editing or deleting.
    kit.post("/forum/posts/1/edit", title="Nice title", text="Nice text")
    kit.post("/forum/posts/1/delete")
    page = admin.get("/admin/forum").text
    assert "1 report<" in page and "flea flicker" in page and "Buy &lt;i&gt;" in page and "Sam" in page
    judge(admin, sql, "remove")
    assert "Nothing is waiting" in admin.get("/admin/forum").text


def test_a_decision_only_covers_what_the_admin_saw(admin, kit, sam, sql):
    start(kit)
    sam.post("/forum/posts/1/report", reason="spam")
    sam_saw = sql.execute("SELECT MAX(id) FROM forum_reports").fetchone()[0]
    kit.post("/forum/posts/1/edit", title="New title", text="New text")
    resp = judge(admin, sql, "keep", revision=1)
    assert "changed" in resp.headers["Location"] and "changed while" in admin.get(resp.headers["Location"]).text
    assert store.waiting(sql) == 1
    admin.post("/forum/posts/1/report", reason="hate")  # arrives while the admin is deciding
    judge(admin, sql, "keep", last_report=sam_saw)
    assert store.waiting(sql) == 1
    judge(admin, sql, "keep")
    assert store.waiting(sql) == 0


def test_editing(admin, kit, sam, visitor, sql):
    topic = start(kit)
    assert sam.get("/forum/posts/1/edit").status_code == admin.get("/forum/posts/1/edit").status_code == 404
    assert sam.post("/forum/posts/1/delete").status_code == 404
    kit.post("/forum/posts/1/edit", title="Better title", text="Better text")
    page = visitor.get(f"/forum/{topic}").text
    assert "Better title" in page and "Better text" in page and ", edited" in page
    resp = kit.post("/forum/posts/1/edit", title="Better title", text=REFUSED)
    assert resp.status_code == 400 and "wasn&#39;t saved" in resp.text and "Better text" in visitor.get(f"/forum/{topic}").text
    kit.post("/forum/posts/1/edit", title="Better title", text=HELD)
    assert visitor.get(f"/forum/{topic}").status_code == 404
    kit.post("/forum/posts/1/edit", title="Better title", text="Harmless now")  # still waits
    assert visitor.get(f"/forum/{topic}").status_code == 404
    judge(admin, sql, "keep")
    assert "Harmless now" in visitor.get(f"/forum/{topic}").text


def test_deleting(kit, sam, visitor):
    alone, joined = start(kit, "Nobody replied"), start(kit, "Sam replied", "My opening words")
    reply(sam, joined, "Good point")
    for post in (1, 2):
        kit.post(f"/forum/posts/{post}/delete")
    assert visitor.get(f"/forum/{alone}").status_code == kit.get(f"/forum/{alone}").status_code == 404
    page = visitor.get(f"/forum/{joined}").text
    assert "Deleted by its author" in page and "Good point" in page and "My opening words" not in page


def test_taken_down_text_is_erased_later(admin, kit, sam, sql):
    topic = start(sam)
    reply(kit, topic, "Take this away"), reply(kit, topic, "Reported words")
    sam.post("/forum/posts/3/report", reason="hate")
    kit.post("/forum/posts/2/delete"), kit.post("/forum/posts/3/delete")
    sql.execute("UPDATE forum_posts SET state_at = state_at - ?", (31 * DAY,))
    store.erase_old(sql)
    texts = [r["text"] for r in sql.execute("SELECT text FROM forum_posts ORDER BY id")]
    assert texts == ["It has to be the flea flicker.", "", "Reported words"]  # the open report still needs it


def test_suspending(admin, kit, sam, sql):
    topic = start(sam)
    reply(kit, topic, HELD)
    judge(admin, sql, "remove", suspend="7")
    kit_id = newest(sql)["user_id"]
    assert "paused your posting until" in reply(kit, topic, "Hello").text
    assert kit.post("/forum/new", category="plays", title="Title", text="Text").status_code == 403
    assert "Hello</p>" not in sam.get(f"/forum/{topic}").text
    page = f"/admin/forum/members/{kit_id}"
    assert "Let them post again" in admin.get(page).text
    admin.post(page, action="lift")
    assert reply(kit, topic, "I'm back").status_code == 303
    admin.post(page, action="suspend", suspend="forever")
    assert reply(kit, topic, "And again").status_code == 400
    sql.execute("UPDATE forum_suspensions SET until = 1")
    assert reply(kit, topic, "It ran out").status_code == 303

    admin.post(page, action="username")
    assert kit.name() == f"member_{kit_id}"
    boss = sql.execute("SELECT id FROM users WHERE role = 'admin'").fetchone()[0]
    assert admin.post(f"/admin/forum/members/{boss}", action="suspend", suspend="1").status_code == 404


def test_only_admins_moderate(admin, kit, visitor, sql):
    topic = start(kit)
    for url in ("/admin/forum", "/admin/forum/posts/1", "/admin/forum/members/1"):
        assert admin.get(url).status_code == 200 and kit.get(url).status_code == 404
        assert "/login" in visitor.get(url).headers["Location"]
    for url in ("/admin/forum/posts/1", "/admin/forum/members/1", f"/admin/forum/topics/{topic}"):
        assert kit.post(url, decision="remove", action="username", flip="locked").status_code == 404
    assert "/admin/" not in kit.get(f"/forum/{topic}").text
    # Another site can't make an admin's browser do it.
    resp = admin.client.post("/admin/forum/posts/1", data={"decision": "remove"}, base_url="https://picks.test",
                             headers=SAME | {"Sec-Fetch-Site": "cross-site"})
    assert resp.status_code == 403 and newest(sql)["state"] == "visible"


def test_pinning_and_closing(admin, kit, sam, visitor):
    old = start(kit, "Older topic")
    start(sam, "Newer topic")
    admin.post(f"/admin/forum/topics/{old}", flip="pinned")
    admin.post(f"/admin/forum/topics/{old}", flip="locked")
    page = visitor.get("/forum").text
    assert page.index("Older topic") < page.index("Newer topic")
    assert reply(sam, old, "Late").status_code == 403 and reply(admin, old, "Final word").status_code == 303


def test_limits(kit, sql):
    for i in range(5):
        start(kit, f"Topic {i}")
    assert start(kit, "One too many").status_code == 429
    codes = [reply(kit, 1, f"Reply {i}").status_code for i in range(11)]
    assert codes == [303] * 10 + [429]


def test_long_topics_have_pages(kit, sam, visitor, sql):
    topic = start(kit)
    for i in range(35):
        store.add_reply(sql, int(topic), 1, f"Reply number {i}.", "held" if i < 5 else "visible", "", False)
    assert "Page 1 of 2" in visitor.get(f"/forum/{topic}").text
    last = newest(sql)["id"]
    assert visitor.get(f"/forum/posts/{last}").headers["Location"] == f"/forum/{topic}?page=2#post-{last}"
    assert "Reply number 34." in visitor.get(f"/forum/{topic}?page=2").text
    assert visitor.get(f"/forum/{topic}?page=3").status_code == 404


def test_deleting_an_account_keeps_its_posts_without_the_name(admin, kit, visitor, sql):
    topic = start(kit)
    accounts.delete_user(sql, newest(sql)["user_id"])
    page = visitor.get(f"/forum/{topic}").text
    assert "Deleted account" in page and "Kit" not in page and "flea flicker" in page
    assert admin.get("/admin/forum/posts/1").status_code == 200


def test_offensive_usernames_are_refused(app, mail):
    b = Browser(app)
    b.post("/signup", email="x@example.com")
    resp = b.post("/signup/finish", code=code_in(mail[-1]), username="Hitler_1", password="purple tractor lagoon")
    assert resp.status_code == 400 and "allowed" in resp.text


def test_an_older_database_gets_the_forum(tmp_path):
    path = tmp_path / "old.db"
    con = accounts.connect(path)
    for script in accounts.MIGRATIONS[:2]:
        con.executescript(script)
    con.execute("PRAGMA user_version = 2")
    con.execute("INSERT INTO users (email, username, password_hash, created_at) VALUES ('a@b.c', 'Kit', 'x', 1)")
    accounts.prepare(path)
    assert store.topics(con, None, 1) == ([], False)
    assert con.execute("SELECT username FROM users").fetchone()[0] == "Kit"
    con.close()
