"""Everything the website shows: every finished week of the season, in both
outputs, plus an empty write-up file for you to fill in.

  results/web/<with_ftn|no_ftn>/<season>_week<NN>_top10.json, _worst10.json and _top100.json
  writeups/<season>_week<NN>.md

All weeks are rewritten on every run, because scores are percentiles within the
season and shift as plays are added. A week only appears once all its games are
in the play-by-play, so Thursday's game never shows up as a "top 10" by itself.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from playscore import db, export

WRITEUPS_DIR = Path(__file__).resolve().parent.parent / "writeups"
TOP, LONG = 10, 100
GAME_GIVEN_UP_DAYS = 7  # a game with no plays this long after its date was cancelled

INTRO = """# Week {week}, {season}

<!--
Write under a play's heading; it appears on the site with the play in the top 10 or worst 10.
Leave a play blank to show no write-up. Markdown works (**bold**, *italic*, links).
Keep the "##" lines as they are: they tie each write-up to its play.
-->
"""


def complete_weeks(schedule: pd.DataFrame, played: set[str], today: date | None = None) -> list[int]:
    """Weeks whose every scheduled game has play-by-play."""
    cutoff = ((today or date.today()) - timedelta(days=GAME_GIVEN_UP_DAYS)).isoformat()
    has_plays = schedule["game_id"].isin(played)
    settled = has_plays | (schedule["gameday"].fillna("9999") < cutoff)
    by_week = pd.DataFrame({"week": schedule["week"], "settled": settled, "played": has_plays})
    g = by_week.groupby("week").agg(settled=("settled", "all"), played=("played", "any"))
    return [int(w) for w in g.index[g["settled"] & g["played"]]]


def write_weeks(season: int, weeks: list[int], db_path: Path, out_dir: Path, *,
                variant: str, weeks_covered: int, weights: dict) -> dict[int, pd.DataFrame]:
    """Write the three lists for each week. Returns each week's top 10 and worst
    10 together: the plays that get a write-up."""
    # Only this season's files: a week that is no longer complete must not linger.
    for kind in ("top", "worst"):
        for old in out_dir.glob(f"{season}_week*_{kind}*.json"):
            old.unlink()
    featured = {}
    for week in weeks:
        plays = db.top_plays(season, week, LONG, db_path)
        top = plays.head(TOP)
        worst = db.top_plays(season, week, TOP, db_path, ascending=True)
        for name, rows, kind in ((f"top{TOP}", top, "detailed"), (f"worst{TOP}", worst, "detailed"),
                                 (f"top{LONG}", plays, "light")):
            export.write(rows, out_dir / f"{season}_week{week:02d}_{name}.json",
                         kind=kind, variant=variant, season=season, week=week,
                         weeks_covered=weeks_covered, weights=weights)
        featured[week] = pd.concat([top.assign(list_name=f"Top {TOP}"),
                                    worst.assign(list_name=f"Worst {TOP}")])
    return featured


def add_writeup_headings(season: int, week: int, plays: pd.DataFrame, situation) -> bool:
    """Give every top-10 and worst-10 play a heading to write under. Only ever adds to the
    file, so nothing you wrote is touched. Returns whether it changed."""
    path = WRITEUPS_DIR / f"{season}_week{week:02d}.md"
    text = path.read_text() if path.exists() else INTRO.format(season=season, week=week)
    have = set(re.findall(r"^##[ \t]+(\S+)", text, flags=re.M))
    new = [r for r in plays.itertuples() if r.play_key not in have]
    if not new and path.exists():
        return False
    text = text.rstrip("\n") + "\n"
    for r in new:
        note = f"{r.list_name}: {r.posteam} vs {r.defteam}, {situation(r)}: {r.desc}".replace("--", "-")
        text += f"\n## {r.play_key}\n<!-- {note} -->\n\n"
    WRITEUPS_DIR.mkdir(exist_ok=True)
    path.write_text(text)
    return True
