"""Turns the official play-by-play text into a sentence that reads easily.
The page keeps the official text too, under "What drove the scores"."""
from __future__ import annotations

import re

# Sentences that aren't about what happened on the play.
ASIDES = re.compile(
    r"\*\* Injury Update.*$"
    r"|\S+ reported in as eligible\."
    r"|Penalty on [^.]*?-\d+-\S+, [^.]*?, (?:declined|offsetting)\."
    r"|\S+ was injured during the play\.(?: His return is \w+\.)?")
CLOCK = re.compile(r"^\s*\(\d*:\d\d\)\s*")
FORMATION = re.compile(r"\((?:No Huddle|Shotgun|No Huddle, Shotgun)\)\s*")
TACKLERS = re.compile(r"\s*(?:\((?:sack split by )?\d+-[^)]*\)|\[\d+-[^\]]*\])")
TEAM_JERSEY = re.compile(r"\b([A-Z]{2,3})-\d+-(?=[A-Z])")
JERSEY = re.compile(r"\b\d+-(?=[A-Z])")
INITIAL = re.compile(r"\b([A-Z][a-z]?)\.(?=[A-Z][a-z'A-Z])")
WORDS = {"INTERCEPTED": "intercepted", "TOUCHDOWN": "touchdown", "FUMBLES": "fumbles",
         "RECOVERED": "recovered", "PENALTY": "Penalty", "pushed ob": "pushed out of bounds",
         "ran ob": "ran out of bounds"}


def headline(description: str) -> str:
    text = description.rsplit("REVERSED.", 1)[-1]  # after a review, only the final ruling
    text = ASIDES.sub("", CLOCK.sub("", text))
    for pattern in (FORMATION, TACKLERS):
        text = pattern.sub("", text)
    text = JERSEY.sub("", TEAM_JERSEY.sub(r"\1 ", text))
    for old, new in WORDS.items():
        text = text.replace(old, new)
    text = INITIAL.sub("\\1.\u00a0", re.sub(r"\s+", " ", text).strip())
    text = re.sub(r"(?<=[a-z0-9]\. )[a-z]", lambda m: m[0].upper(), text)
    return text or description
