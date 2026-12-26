"""The accounts database: one SQLite file that only the site's own user can read.

Session cookies and emailed links are random codes. Only their hashes are kept
here, so a copy of the database can't be used to log in as anyone."""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DAY = 86400
SESSION_DAYS = 30  # since the last visit
LINK_HOURS = {"signup": 24, "reset": 1}

# One entry per version. Add new ones at the end; never change an old one.
MIGRATIONS = ["""
CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
  picture BLOB,
  picture_key TEXT UNIQUE,
  created_at INTEGER NOT NULL
);
CREATE TABLE sessions (
  code_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  last_seen INTEGER NOT NULL
);
CREATE INDEX sessions_user ON sessions(user_id);
CREATE TABLE links (
  code_hash TEXT PRIMARY KEY,
  purpose TEXT NOT NULL,
  email TEXT NOT NULL COLLATE NOCASE,
  expires_at INTEGER NOT NULL
);
CREATE TABLE tries (key TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX tries_key ON tries(key, at);
CREATE INDEX tries_at ON tries(at);
""", """
CREATE TABLE writeups (play_key TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE hand_scores (
  play_key TEXT PRIMARY KEY,
  my_score REAL,
  program_score REAL NOT NULL,
  notes TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE TABLE play_pictures (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  play_key TEXT NOT NULL,
  key TEXT NOT NULL UNIQUE,
  data BLOB NOT NULL,
  width INTEGER NOT NULL,
  height INTEGER NOT NULL,
  caption TEXT NOT NULL
);
CREATE INDEX play_pictures_play ON play_pictures(play_key);
""", """
CREATE TABLE forum_topics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category TEXT NOT NULL,
  title TEXT NOT NULL,
  pinned INTEGER NOT NULL DEFAULT 0,
  locked INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
CREATE TABLE forum_posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  topic_id INTEGER NOT NULL REFERENCES forum_topics(id) ON DELETE CASCADE,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  opening INTEGER NOT NULL,
  text TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('visible', 'held', 'removed', 'deleted')),
  reason TEXT NOT NULL DEFAULT '',
  urgent INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL,
  edited_at INTEGER,
  state_at INTEGER NOT NULL,
  decided_by TEXT NOT NULL DEFAULT ''
);
CREATE INDEX forum_posts_topic ON forum_posts(topic_id, id);
CREATE INDEX forum_posts_user ON forum_posts(user_id, id);
CREATE INDEX forum_posts_state ON forum_posts(state, state_at);
CREATE TABLE forum_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  post_id INTEGER NOT NULL REFERENCES forum_posts(id) ON DELETE CASCADE,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  reason TEXT NOT NULL,
  details TEXT NOT NULL,
  seen_text TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  handled_at INTEGER
);
CREATE INDEX forum_reports_post ON forum_reports(post_id);
CREATE INDEX forum_reports_open ON forum_reports(post_id) WHERE handled_at IS NULL;
CREATE INDEX forum_reports_user ON forum_reports(user_id);
CREATE TABLE forum_suspensions (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  until INTEGER
);
"""]
USER = "users.id, email, username, password_hash, role, picture_key, created_at"


class Taken(Exception):
    """args[0] is 'email' or 'username'."""


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=5, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@contextmanager
def transaction(con):
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def prepare(path: Path) -> None:
    """Creates the database, or brings an older one up to date."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    con = connect(path)
    try:
        con.execute("PRAGMA journal_mode = WAL")
        with transaction(con):
            version = con.execute("PRAGMA user_version").fetchone()[0]
            for script in MIGRATIONS[version:]:
                for statement in script.split(";"):
                    con.execute(statement)
            con.execute(f"PRAGMA user_version = {max(version, len(MIGRATIONS))}")
    finally:
        con.close()


def _hash(code: str) -> str:
    # These codes are long and random, so unlike passwords a fast hash is enough.
    return hashlib.sha256(code.encode()).hexdigest()


# Accounts

def user_by_email(con, email: str):
    return con.execute(f"SELECT {USER} FROM users WHERE email = ?", (email,)).fetchone()


def user_by_id(con, user_id: int):
    return con.execute(f"SELECT {USER} FROM users WHERE id = ?", (user_id,)).fetchone()


def admin_emails(con) -> list[str]:
    return [row["email"] for row in con.execute("SELECT email FROM users WHERE role = 'admin' ORDER BY id")]


def _write_user(con, sql: str, values: tuple):
    try:
        return con.execute(sql, values)
    except sqlite3.IntegrityError as error:
        for column in ("email", "username"):
            if f"users.{column}" in str(error):
                raise Taken(column) from None
        raise


def set_username(con, user_id: int, username: str) -> None:
    _write_user(con, "UPDATE users SET username = ? WHERE id = ?", (username, user_id))


def set_picture(con, user_id: int, picture: bytes | None) -> None:
    # A new key each time, so browsers can keep a picture forever.
    key = secrets.token_urlsafe(16) if picture else None
    con.execute("UPDATE users SET picture = ?, picture_key = ? WHERE id = ?", (picture, key, user_id))


def picture(con, key: str) -> bytes | None:
    row = con.execute("SELECT picture FROM users WHERE picture_key = ?", (key,)).fetchone()
    return row["picture"] if row else None


def set_password(con, user_id: int, password_hash: str) -> None:
    """Also logs the account out everywhere and cancels its reset links."""
    with transaction(con):
        _set_password(con, user_id, password_hash)


def _set_password(con, user_id, password_hash):
    con.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))
    con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    con.execute("DELETE FROM links WHERE purpose = 'reset' AND email = "
                "(SELECT email FROM users WHERE id = ?)", (user_id,))


def upgrade_hash(con, user_id: int, password_hash: str) -> None:
    """Same password, newer hash settings: nobody is logged out."""
    con.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))


def set_role(con, email: str, role: str) -> bool:
    return con.execute("UPDATE users SET role = ? WHERE email = ?", (role, email)).rowcount == 1


def delete_user(con, user_id: int) -> None:
    with transaction(con):
        con.execute("DELETE FROM links WHERE email = (SELECT email FROM users WHERE id = ?)", (user_id,))
        con.execute("DELETE FROM users WHERE id = ?", (user_id,))


def members(con, limit: int = 200):
    total = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return total, con.execute(f"SELECT {USER} FROM users ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


# Sessions

def start_session(con, user_id: int) -> str:
    code, now = secrets.token_urlsafe(32), int(time.time())
    con.execute("DELETE FROM sessions WHERE last_seen < ?", (now - SESSION_DAYS * DAY,))
    con.execute("INSERT INTO sessions VALUES (?, ?, ?)", (_hash(code), user_id, now))
    return code


def session_user(con, code: str):
    """(user, renewed). Renewed at most once a day, to avoid a write per page."""
    now = int(time.time())
    row = con.execute(
        f"SELECT {USER}, last_seen FROM sessions JOIN users ON users.id = user_id "
        "WHERE code_hash = ? AND last_seen >= ?", (_hash(code), now - SESSION_DAYS * DAY)).fetchone()
    if row is None:
        return None, False
    renewed = row["last_seen"] < now - DAY
    if renewed:
        con.execute("UPDATE sessions SET last_seen = ? WHERE code_hash = ?", (now, _hash(code)))
    return row, renewed


def end_session(con, code: str) -> None:
    con.execute("DELETE FROM sessions WHERE code_hash = ?", (_hash(code),))


# Emailed links

def create_link(con, purpose: str, email: str) -> str:
    code, now = secrets.token_urlsafe(32), int(time.time())
    con.execute("DELETE FROM links WHERE expires_at < ?", (now,))
    con.execute("INSERT INTO links VALUES (?, ?, ?, ?)",
                (_hash(code), purpose, email, now + LINK_HOURS[purpose] * 3600))
    return code


def link_email(con, purpose: str, code: str) -> str | None:
    """The address the link was sent to, if it's still good. Doesn't use it up."""
    row = con.execute("SELECT email FROM links WHERE code_hash = ? AND purpose = ? AND expires_at >= ?",
                      (_hash(code), purpose, int(time.time()))).fetchone()
    return row["email"] if row else None


def finish_signup(con, code: str, username: str, password_hash: str) -> int | None:
    """Uses up the link and creates the account, both or neither."""
    with transaction(con):
        email = link_email(con, "signup", code)
        if email is None:
            return None
        user_id = _write_user(
            con, "INSERT INTO users (email, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (email, username, password_hash, int(time.time()))).lastrowid
        con.execute("DELETE FROM links WHERE purpose = 'signup' AND email = ?", (email,))
        return user_id


def finish_reset(con, code: str, password_hash: str):
    """Uses up the link and sets the password. Returns the user."""
    with transaction(con):
        email = link_email(con, "reset", code)
        user = email and user_by_email(con, email)
        if not user:
            return None
        _set_password(con, user["id"], password_hash)
        return user
