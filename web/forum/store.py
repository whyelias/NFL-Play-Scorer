"""Topics, posts, reports and suspensions. The tables are created with the
accounts ones, in web/accounts/store.py.

A post is in one of four states:
  visible
  held     hidden until an admin decides
  removed  taken down by an admin or the filter
  deleted  taken down by its author
Taken-down text is kept for a while so an admin can still judge a report or undo
a mistake, and is then erased."""
from __future__ import annotations

import time

from web.accounts.store import DAY, transaction

KEEP_DAYS = 30
TOPICS_PER_PAGE, POSTS_PER_PAGE = 30, 30

_ACTIVE = ("COALESCE((SELECT MAX(created_at) FROM forum_posts WHERE topic_id = t.id AND state = 'visible'), "
           "t.created_at)")
_REPLIES = "(SELECT COUNT(*) FROM forum_posts WHERE topic_id = t.id AND state = 'visible' AND NOT opening)"
# A topic whose author deleted it stays while others' replies are in it.
_OPEN = f"(o.state = 'visible' OR (o.state = 'deleted' AND {_REPLIES} > 0))"
_TOPIC = (f"SELECT t.*, o.id AS opening_id, o.user_id, o.state, o.created_at AS started_at, "
          f"u.username, u.picture_key, {_REPLIES} AS replies, {_ACTIVE} AS active_at, {_OPEN} AS open "
          "FROM forum_topics t JOIN forum_posts o ON o.topic_id = t.id AND o.opening "
          "LEFT JOIN users u ON u.id = o.user_id ")
_POST = ("SELECT p.*, u.username, u.picture_key, u.role, t.title, t.category, t.locked "
         "FROM forum_posts p JOIN forum_topics t ON t.id = p.topic_id LEFT JOIN users u ON u.id = p.user_id ")
_REPORTED = "EXISTS (SELECT 1 FROM forum_reports r WHERE r.post_id = p.id AND r.handled_at IS NULL)"
_WAITING = f"(p.state = 'held' OR {_REPORTED})"


# Reading

def topics(con, category: str | None, page: int) -> tuple[list, bool]:
    """(topics, whether there are more)"""
    rows = con.execute(
        f"{_TOPIC} WHERE {_OPEN} AND (? IS NULL OR t.category = ?) "
        "ORDER BY t.pinned DESC, active_at DESC, t.id DESC LIMIT ? OFFSET ?",
        (category, category, TOPICS_PER_PAGE + 1, (page - 1) * TOPICS_PER_PAGE)).fetchall()
    return rows[:TOPICS_PER_PAGE], len(rows) > TOPICS_PER_PAGE


def topic(con, topic_id: int):
    return con.execute(f"{_TOPIC} WHERE t.id = ?", (topic_id,)).fetchone()


# What one reader sees in a topic: visible posts, their own unless they deleted
# them, and for an admin the held ones. The opening post always keeps its place.
_SEEN = ("(p.state = 'visible' OR p.opening OR (p.user_id = :me AND p.state != 'deleted') "
         "OR (:admin AND p.state = 'held'))")


def posts(con, topic_id: int, me: int | None, admin: bool, page: int) -> tuple[list, int]:
    """(posts, number of pages)"""
    values = {"topic": topic_id, "me": me, "admin": admin,
              "most": POSTS_PER_PAGE, "skip": (page - 1) * POSTS_PER_PAGE}
    total = con.execute(f"SELECT COUNT(*) FROM forum_posts p WHERE topic_id = :topic AND {_SEEN}",
                        values).fetchone()[0]
    rows = con.execute(f"{_POST} WHERE p.topic_id = :topic AND {_SEEN} ORDER BY p.id LIMIT :most OFFSET :skip",
                       values).fetchall()
    return rows, max(1, -(-total // POSTS_PER_PAGE))


def page_of(con, post, me: int | None, admin: bool) -> int:
    before = con.execute(f"SELECT COUNT(*) FROM forum_posts p WHERE topic_id = :topic AND id < :id AND {_SEEN}",
                         {"topic": post["topic_id"], "id": post["id"], "me": me, "admin": admin}).fetchone()[0]
    return before // POSTS_PER_PAGE + 1


def post(con, post_id: int):
    return con.execute(f"{_POST} WHERE p.id = ?", (post_id,)).fetchone()


def posts_by(con, user_id: int, limit: int = 100) -> list:
    return con.execute(f"{_POST} WHERE p.user_id = ? ORDER BY p.id DESC LIMIT ?", (user_id, limit)).fetchall()


def visible_count(con, user_id: int) -> int:
    return con.execute("SELECT COUNT(*) FROM forum_posts WHERE user_id = ? AND state = 'visible'",
                       (user_id,)).fetchone()[0]


# Writing

def _add(con, topic_id, user_id, opening, text, state, reason, urgent, now) -> int:
    return con.execute(
        "INSERT INTO forum_posts (topic_id, user_id, opening, text, state, reason, urgent, created_at, state_at, "
        "decided_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (topic_id, user_id, opening, text, state, reason, urgent, now, now,
         "" if state == "visible" else "filter")).lastrowid


def add_topic(con, user_id: int, category: str, title: str, text: str, state: str, reason: str, urgent: bool) -> int:
    now = int(time.time())
    with transaction(con):
        topic_id = con.execute("INSERT INTO forum_topics (category, title, created_at) VALUES (?, ?, ?)",
                               (category, title, now)).lastrowid
        return _add(con, topic_id, user_id, True, text, state, reason, urgent, now)


def add_reply(con, topic_id: int, user_id: int, text: str, state: str, reason: str, urgent: bool) -> int:
    return _add(con, topic_id, user_id, False, text, state, reason, urgent, int(time.time()))


def just_posted(con, user_id: int, text: str, title: str | None, topic_id: int | None):
    """The same thing sent moments ago, which is what a double press looks like."""
    return con.execute(
        f"{_POST} WHERE p.user_id = ? AND p.text = ? AND p.created_at > ? AND p.state != 'deleted' "
        "AND ((? IS NULL AND p.opening AND t.title = ?) OR (NOT p.opening AND p.topic_id = ?))",
        (user_id, text, int(time.time()) - 300, topic_id, title, topic_id)).fetchone()


def edit(con, post, title: str | None, text: str, hold: str, urgent: bool) -> bool:
    """`hold` is why an admin should look first, or "". A held post stays held.
    False if the post was taken down in the meantime."""
    now = int(time.time())
    with transaction(con):
        if not con.execute("UPDATE forum_posts SET text = ?, edited_at = ?, revision = revision + 1 "
                           "WHERE id = ? AND state IN ('visible', 'held')", (text, now, post["id"])).rowcount:
            return False
        if title is not None:
            con.execute("UPDATE forum_topics SET title = ? WHERE id = ?", (title, post["topic_id"]))
        if hold:
            con.execute("UPDATE forum_posts SET state = 'held', reason = ?, urgent = ?, state_at = ?, "
                        "decided_by = 'filter' WHERE id = ?", (hold, urgent, now, post["id"]))
        return True


def delete(con, post_id: int) -> None:
    con.execute("UPDATE forum_posts SET state = 'deleted', state_at = ?, decided_by = '' "
                "WHERE id = ? AND state IN ('visible', 'held')", (int(time.time()), post_id))


def set_topic(con, topic_id: int, *, pinned: bool, locked: bool) -> None:
    con.execute("UPDATE forum_topics SET pinned = ?, locked = ? WHERE id = ?", (pinned, locked, topic_id))


# Reports and the review queue

def report(con, post, user_id: int, reason: str, details: str) -> bool:
    """False if this person already has a report waiting on this post. The text is
    kept as it was, so editing the post doesn't hide what was reported."""
    seen = f"{post['title']}\n\n{post['text']}" if post["opening"] else post["text"]
    with transaction(con):
        if con.execute("SELECT 1 FROM forum_reports WHERE post_id = ? AND user_id = ? AND handled_at IS NULL",
                       (post["id"], user_id)).fetchone():
            return False
        con.execute("INSERT INTO forum_reports (post_id, user_id, reason, details, seen_text, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (post["id"], user_id, reason, details, seen, int(time.time())))
        return True


def waiting(con) -> int:
    return con.execute(f"SELECT COUNT(*) FROM forum_posts p WHERE {_WAITING}").fetchone()[0]


def queue(con, limit: int = 50) -> list[tuple]:
    """(post, its open reports), most urgent first, then oldest first."""
    rows = con.execute(f"{_POST} WHERE {_WAITING} ORDER BY (p.state = 'held' AND p.urgent) DESC, p.state_at, p.id "
                       "LIMIT ?", (limit,)).fetchall()
    return [(row, con.execute("SELECT r.*, u.username FROM forum_reports r LEFT JOIN users u ON u.id = r.user_id "
                              "WHERE post_id = ? AND handled_at IS NULL ORDER BY r.id", (row["id"],)).fetchall())
            for row in rows]


def decide(con, post_id: int, *, keep: bool, reason: str, admin: str, revision: int, last_report: int) -> bool:
    """Only settles what the admin was looking at. False if the post changed since;
    a report that came in after `last_report` stays open."""
    now = int(time.time())
    with transaction(con):
        found = con.execute("SELECT * FROM forum_posts WHERE id = ?", (post_id,)).fetchone()
        if found is None or found["revision"] != revision:
            return False
        if keep and found["state"] in ("held", "removed"):
            con.execute("UPDATE forum_posts SET state = 'visible', reason = '', urgent = 0, state_at = ?, "
                        "decided_by = ? WHERE id = ?", (now, admin, post_id))
        elif not keep:
            con.execute("UPDATE forum_posts SET state = 'removed', reason = ?, urgent = 0, state_at = ?, "
                        "decided_by = ? WHERE id = ?", (reason, now, admin, post_id))
        con.execute("UPDATE forum_reports SET handled_at = ? WHERE post_id = ? AND id <= ? AND handled_at IS NULL",
                    (now, post_id, last_report))
        return True


def removed(con, limit: int = 50) -> list:
    """Recently removed posts whose text is still there, so they can be put back."""
    return con.execute(f"{_POST} WHERE p.state = 'removed' AND p.text != '' ORDER BY p.state_at DESC, p.id DESC "
                       "LIMIT ?", (limit,)).fetchall()


def erase_old(con) -> None:
    """Empties posts that were taken down a while ago, unless a report on them is still open."""
    before = int(time.time()) - KEEP_DAYS * DAY
    with transaction(con):
        con.execute(f"UPDATE forum_posts AS p SET text = '' WHERE state IN ('removed', 'deleted') AND state_at < ? "
                    f"AND text != '' AND NOT {_REPORTED}", (before,))
        con.execute("UPDATE forum_topics SET title = 'Removed topic' WHERE id IN (SELECT topic_id FROM forum_posts "
                    "WHERE opening AND text = '' AND state = 'removed')")
        con.execute("UPDATE forum_reports SET seen_text = '', details = '' WHERE handled_at < ?", (before,))


# Suspensions

def suspend(con, user_id: int, days: int | None) -> None:
    """None means until an admin lifts it."""
    until = None if days is None else int(time.time()) + days * DAY
    con.execute("INSERT INTO forum_suspensions VALUES (?, ?) ON CONFLICT (user_id) DO UPDATE SET until = excluded.until",
                (user_id, until))


def lift(con, user_id: int) -> None:
    con.execute("DELETE FROM forum_suspensions WHERE user_id = ?", (user_id,))


def suspension(con, user_id: int):
    """The row, or None if they may post."""
    return con.execute("SELECT * FROM forum_suspensions WHERE user_id = ? AND (until IS NULL OR until > ?)",
                       (user_id, int(time.time()))).fetchone()
