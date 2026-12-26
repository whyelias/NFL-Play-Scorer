"""The Scores tab: which week to open on, and what state each game is in."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from itertools import groupby

PLAYOFFS = {19: ("Wild Card", "WC"), 20: ("Divisional Round", "DIV"),
            21: ("Conference Championships", "CONF"), 22: ("Super Bowl", "SB")}
OPENS_BEFORE = timedelta(hours=36)  # the tab moves to a new week the day before its first game
BEST = 5


def week_name(week: int) -> str:
    return PLAYOFFS[week][0] if week in PLAYOFFS else f"Week {week}"


def week_short(week: int) -> str:
    return PLAYOFFS[week][1] if week in PLAYOFFS else str(week)


def day_name(day: str | None) -> str:
    if day is None:
        return "Date to be announced"
    d = date.fromisoformat(day)
    return f"{d:%A, %B} {d.day}"


def short_date(day: str | None) -> str:
    return f"{(d := date.fromisoformat(day)):%b} {d.day}" if day else ""


def current_week(schedule: list[dict], now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    opened = [g["week"] for g in schedule
              if g["kickoff"] and datetime.fromisoformat(g["kickoff"]) - OPENS_BEFORE <= now]
    return max(opened, default=schedule[0]["week"])


def with_state(game: dict, now: datetime | None = None) -> dict:
    """Adds state (final, started or pending), its label, and who won."""
    now = now or datetime.now(timezone.utc)
    if game["away_score"] is not None:
        state, label = "final", "Final, overtime" if game["overtime"] else "Final"
    elif game["kickoff"] and datetime.fromisoformat(game["kickoff"]) <= now:
        state, label = "started", "Kicked off, score not in yet"
    else:
        state, label = "pending", "Pending"
    winner = None
    if state == "final" and game["away_score"] != game["home_score"]:
        winner = game["away"] if game["away_score"] > game["home_score"] else game["home"]
    return game | {"state": state, "label": label, "winner": winner}


def by_day(schedule: list[dict], week: int) -> list[tuple[str, list[dict]]]:
    games = [with_state(g) for g in schedule if g["week"] == week]
    return [(day_name(day), list(group)) for day, group in groupby(games, key=lambda g: g["date"])]


def periods(plays: list[dict]) -> list[tuple[str, list[dict]]]:
    names = {"Q1": "1st quarter", "Q2": "2nd quarter", "Q3": "3rd quarter", "Q4": "4th quarter", "OT": "Overtime"}
    return [(names[key], list(group)) for key, group in groupby(plays, key=lambda p: p["clock"].split()[0])]


def best_and_worst(plays: list[dict]) -> tuple[list[dict], list[dict]]:
    ranked = sorted(plays, key=lambda p: p["rank"])
    return ranked[:BEST], ranked[BEST:][-BEST:][::-1]
