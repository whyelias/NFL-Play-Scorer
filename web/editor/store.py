"""Write-ups, hand scores and pictures. The tables are created with the accounts
ones, in web/accounts/store.py."""
from __future__ import annotations

import secrets
import time


def writeup(con, play_key: str) -> str | None:
    """None if nothing was ever saved on the site; "" if it was emptied there."""
    row = con.execute("SELECT text FROM writeups WHERE play_key = ?", (play_key,)).fetchone()
    return row["text"] if row else None


def writeups(con, prefix: str) -> dict[str, str]:
    return {r["play_key"]: r["text"] for r in con.execute(
        "SELECT play_key, text FROM writeups WHERE substr(play_key, 1, ?) = ?", (len(prefix), prefix))}


def set_writeup(con, play_key: str, text: str) -> None:
    con.execute("INSERT INTO writeups VALUES (?, ?, ?) ON CONFLICT (play_key) "
                "DO UPDATE SET text = excluded.text, updated_at = excluded.updated_at",
                (play_key, text, int(time.time())))


def score(con, play_key: str):
    return con.execute("SELECT * FROM hand_scores WHERE play_key = ?", (play_key,)).fetchone()


def scores(con, prefix: str = "") -> dict:
    return {r["play_key"]: r for r in con.execute(
        "SELECT * FROM hand_scores WHERE substr(play_key, 1, ?) = ? ORDER BY play_key", (len(prefix), prefix))}


def set_score(con, play_key: str, my_score: float | None, program_score: float, notes: str) -> None:
    """None takes the score away again; notes can stay without one."""
    if my_score is None and not notes:
        con.execute("DELETE FROM hand_scores WHERE play_key = ?", (play_key,))
        return
    con.execute("INSERT INTO hand_scores VALUES (?, ?, ?, ?, ?) ON CONFLICT (play_key) DO UPDATE SET "
                "my_score = excluded.my_score, program_score = excluded.program_score, "
                "notes = excluded.notes, updated_at = excluded.updated_at",
                (play_key, my_score, program_score, notes, int(time.time())))


PICTURE = "id, play_key, key, caption, width, height"


def pictures(con, prefix: str) -> dict[str, list]:
    """{play_key: its pictures, oldest first}, for keys that start with `prefix`."""
    found: dict[str, list] = {}
    for row in con.execute(f"SELECT {PICTURE} FROM play_pictures WHERE substr(play_key, 1, ?) = ? ORDER BY id",
                           (len(prefix), prefix)):
        found.setdefault(row["play_key"], []).append(row)
    return found


def add_picture(con, play_key: str, picture, caption: str) -> None:
    con.execute("INSERT INTO play_pictures (play_key, key, data, width, height, caption) VALUES (?, ?, ?, ?, ?, ?)",
                (play_key, secrets.token_urlsafe(16), picture.data, picture.width, picture.height, caption))


def set_caption(con, picture_id: int, caption: str) -> None:
    con.execute("UPDATE play_pictures SET caption = ? WHERE id = ?", (caption, picture_id))


def remove_picture(con, picture_id: int) -> None:
    con.execute("DELETE FROM play_pictures WHERE id = ?", (picture_id,))


def picture_data(con, key: str) -> bytes | None:
    row = con.execute("SELECT data FROM play_pictures WHERE key = ?", (key,)).fetchone()
    return row["data"] if row else None
