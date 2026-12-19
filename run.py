"""Play scorer CLI.

  python run.py --train             # once: download 2016-2025 and train the Phase 2 model
  python run.py                     # update data, show latest week's top 10
  python run.py --week 12 --top 20  # a specific week
  python run.py --season-top 25     # best plays of the season so far
  python run.py --calls --week 12   # best and worst calls of a week (Process only)
  python run.py --result-only       # Phase 1 scoring, no model needed
  python run.py --refresh           # force a fresh download
"""
import argparse
import textwrap

import pandas as pd

from playscore import clean, data, db, process, score


def situation(r):
    period = "OT" if r.qtr >= 5 else f"Q{int(r.qtr)}"
    return (f"{period} {int(r.quarter_seconds_remaining)//60}:"
            f"{int(r.quarter_seconds_remaining)%60:02d}, "
            f"{int(r.down) if r.down == r.down else '-'}&{int(r.ydstogo)}, "
            f"score diff {int(r.score_differential):+d}")


def show(df, title, key="play_score"):
    print(f"\n{title}\n" + "=" * len(title))
    has_process = "process_score" in df.columns and df["process_score"].notna().all()
    for i, r in enumerate(df.itertuples(), 1):
        print(f"{i:>2}. [{getattr(r, key):5.1f}] Wk{r.week} {r.posteam} vs {r.defteam} | {situation(r)}")
        line = f"    EPA {r.epa:+.2f}  WPA {r.wpa:+.3f}  Result {r.result_score:5.1f}"
        if has_process:
            line += f"  Process {r.process_score:5.1f}"
        print(line)
        if has_process:
            box = f"box {int(r.box)}" if pd.notna(r.box) else "box ?"
            print(f"    Call: {r.call} ({'shotgun' if r.shotgun else 'under center'}, {box}); "
                  f"matchup favoured {r.matchup_favours} by {abs(r.call_adv_matchup):.3f} EPA; "
                  f"player fit {r.player_fit:+.3f} ({r.fit_role})")
        print(textwrap.indent(textwrap.fill(r.desc, 90), "    "))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=data.CURRENT_SEASON)
    ap.add_argument("--week", type=int)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--season-top", type=int)
    ap.add_argument("--calls", action="store_true", help="best and worst calls of the week")
    ap.add_argument("--train", action="store_true", help="(re)train the Phase 2 model")
    ap.add_argument("--result-only", action="store_true", help="Phase 1 scoring only")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()

    if a.train:
        process.train_and_save(a.season - 1)

    pbp = data.load(a.season, force=a.refresh)
    plays = score.score(clean.scrimmage_plays(pbp))
    if not a.result_only:
        proc = process.score_season(a.season)
        plays = plays.merge(proc[["play_key"] + process.OUTPUT_COLUMNS],
                            on="play_key", how="left")
        plays = score.combine(process.add_process(plays))
    db.save(plays, a.season)
    print(f"Scored {len(plays):,} plays, weeks {plays.week.min()}-{plays.week.max()}")

    week = a.week or int(plays.week.max())
    if a.calls and not a.result_only:
        show(db.top_plays(a.season, week, a.top, order_by="process_raw"),
             f"Best {a.top} calls, Week {week}", key="process_score")
        show(db.top_plays(a.season, week, a.top, order_by="process_raw", ascending=True),
             f"Worst {a.top} calls, Week {week}", key="process_score")
    elif a.season_top:
        show(db.top_plays(a.season, None, a.season_top), f"Top {a.season_top} plays of {a.season}")
    else:
        show(db.top_plays(a.season, week, a.top), f"Top {a.top} plays, Week {week}")


if __name__ == "__main__":
    main()
