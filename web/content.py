"""Reads what the site shows from files: the scorer's lists, the write-ups and the
hand-scoring batches kept in the repo. What the admin saves on the site is in web/editor/.
No pandas here, so the server stays small."""
from __future__ import annotations

import csv
import json
import re
from functools import lru_cache
from pathlib import Path

import markdown

# The two outputs are scored separately and never mixed on one page.
OUTPUTS = {"no_ftn": "Without FTN", "with_ftn": "With FTN"}
DEFAULT_OUTPUT = "no_ftn"  # covers every week; FTN charting arrives later
LISTS = {"top10": "Top 10", "worst10": "Worst 10", "top100": "Top 100"}

WEEK_FILE = re.compile(r"^(\d{4})_week(\d{2})_top10\.json$")
HEADING = re.compile(r"^##[ \t]+(\S+)[ \t]*$", re.M)
BATCH_FILE = re.compile(r"^(\d{4})_week(\d{2})\.csv$")
SITUATION = re.compile(r"(\S+ \S+), (\d|-)&(\d+), score diff ([+-]\d+)")
COMMENT = re.compile(r"<!--.*?-->", re.S)


@lru_cache(maxsize=128)
def _read(path: Path, _mtime: int) -> str:
    return path.read_text()


def _text(path: Path) -> str | None:
    try:
        return _read(path.resolve(), path.stat().st_mtime_ns)
    except FileNotFoundError:
        return None


def weeks(data_dir: Path) -> dict[int, list[int]]:
    """{season: [weeks]} available in either output, newest first."""
    found: dict[int, set[int]] = {}
    for path in data_dir.glob("*/*_top10.json"):
        if m := WEEK_FILE.match(path.name):
            found.setdefault(int(m[1]), set()).add(int(m[2]))
    return {s: sorted(found[s], reverse=True) for s in sorted(found, reverse=True)}


def plays(data_dir: Path, output: str, season: int, week: int, name: str) -> dict | None:
    """One list (top10, worst10 or top100), or None if it hasn't been scored."""
    text = _text(data_dir / output / f"{season}_week{week:02d}_{name}.json")
    return json.loads(text) if text is not None else None


def schedule(data_dir: Path, season: int | None = None) -> tuple[int, list[dict]] | None:
    """(season, its games by kickoff), the newest season by default. None if there is none."""
    found = {int(p.stem): p for p in (data_dir / "schedule").glob("*.json") if p.stem.isdigit()}
    season = max(found, default=None) if season is None else season
    games = json.loads(_text(found[season]) or "[]") if season in found else []
    return (season, games) if games else None


def game_averages(data_dir: Path, output: str, season: int) -> dict[str, dict]:
    """{game_id: {team: its average scores}} for every scored game."""
    return json.loads(_text(data_dir / output / f"{season}_games.json") or "{}")


def game_plays(data_dir: Path, output: str, game_id: str) -> list[dict]:
    """Every scored play of a game. Only for a game_id that's in the schedule."""
    return json.loads(_text(data_dir / output / "games" / f"{game_id}.json") or "[]")


def writeup_sources(folder: Path, season: int, week: int) -> dict[str, str]:
    """{play_key: Markdown} for the plays that have something written in the file."""
    text = _text(folder / f"{season}_week{week:02d}.md")
    if text is None:
        return {}
    parts = HEADING.split(COMMENT.sub("", text))
    return {key: body.strip() for key, body in zip(parts[1::2], parts[2::2]) if body.strip()}


def render(text: str, line_breaks: bool = False) -> str:
    """Markdown to HTML. With line_breaks, Enter starts a new line, as people expect in a form."""
    return markdown.markdown(text, extensions=["nl2br"] if line_breaks else [])


def writeups(folder: Path, season: int, week: int) -> dict[str, str]:
    """{play_key: html} from the file."""
    return {key: render(text) for key, text in writeup_sources(folder, season, week).items()}


def batches(folder: Path) -> list[tuple[int, int]]:
    """(season, week) of every hand-scoring batch, oldest first."""
    return sorted((int(m[1]), int(m[2])) for p in folder.glob("*.csv") if (m := BATCH_FILE.match(p.name)))


def batch(folder: Path, season: int, week: int) -> list[dict]:
    """The week's plays to score by hand, in the same shape as the lists' plays."""
    text = _text(folder / f"{season}_week{week:02d}.csv")
    return [_batch_play(row) for row in csv.DictReader((text or "").splitlines())]


def _batch_play(row: dict) -> dict:
    play = {name: row[name] for name in ("play_key", "team", "opponent", "description", "picked_because")}
    play |= {"play_score": float(row["program_score"])}
    play |= {f"{part}_score": float(row[part]) for part in ("process", "result", "execution")}
    if m := SITUATION.fullmatch(row["situation"]):
        play |= {"clock": m[1], "down": None if m[2] == "-" else int(m[2]),
                 "distance": int(m[3]), "score_diff": int(m[4])}
    else:
        play |= {"clock": row["situation"], "down": None, "distance": None, "score_diff": None}
    return play
