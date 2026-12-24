"""Reads what the site shows: the scorer's JSON files and Elias's write-ups.
No pandas here, so the server stays small."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

import markdown

WEEK_FILE = re.compile(r"^(\d{4})_week(\d{2})_top10\.json$")
HEADING = re.compile(r"^##[ \t]+(\S+)[ \t]*$", re.M)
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


def writeups(folder: Path, season: int, week: int) -> dict[str, str]:
    """{play_key: html} for the plays that have something written."""
    text = _text(folder / f"{season}_week{week:02d}.md")
    if text is None:
        return {}
    parts = HEADING.split(COMMENT.sub("", text))
    return {key: markdown.markdown(body.strip())
            for key, body in zip(parts[1::2], parts[2::2]) if body.strip()}
