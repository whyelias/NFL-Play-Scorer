"""Play scorer CLI.

  python run.py --train             # once: download 2016-2025 and train the Phase 2 models
  python run.py                     # update data, latest week's top 10, two ways (see below)
  python run.py --week 12 --top 20  # a specific week
  python run.py --season-top 25     # best plays of the season so far
  python run.py --calls --week 12   # best and worst calls of a week (Process only)
  python run.py --variant noftn     # only one of the two outputs
  python run.py --result-only       # Phase 1 scoring, no model needed
  python run.py --refresh           # force a fresh download

Every run writes two separate outputs, each with its own database and report:

  with FTN    data/plays_ftn.db,   results/<report>_with_ftn.txt
              uses FTN charting (box count, blitz rate); only weeks FTN has fully charted
  without FTN data/plays_noftn.db, results/<report>_no_ftn.txt
              no FTN features; every week in the play-by-play
"""
import argparse
import textwrap
from pathlib import Path

import pandas as pd

from playscore import clean, data, db, process, score

RESULTS_DIR = Path(__file__).resolve().parent / "results"
LABELS = {"ftn": "with_ftn", "noftn": "no_ftn"}


def situation(r):
    period = "OT" if r.qtr >= 5 else f"Q{int(r.qtr)}"
    return (f"{period} {int(r.quarter_seconds_remaining)//60}:"
            f"{int(r.quarter_seconds_remaining)%60:02d}, "
            f"{int(r.down) if r.down == r.down else '-'}&{int(r.ydstogo)}, "
            f"score diff {int(r.score_differential):+d}")


def show(df, title, key="play_score") -> str:
    out = [f"\n{title}", "=" * len(title)]
    has_process = "process_score" in df.columns and df["process_score"].notna().all()
    for i, r in enumerate(df.itertuples(), 1):
        out.append(f"{i:>2}. [{getattr(r, key):5.1f}] Wk{r.week} {r.posteam} vs {r.defteam} | {situation(r)}")
        line = f"    EPA {r.epa:+.2f}  WPA {r.wpa:+.3f}  Result {r.result_score:5.1f}"
        if has_process:
            line += f"  Process {r.process_score:5.1f}"
        out.append(line)
        if has_process:
            box = f", box {int(r.box)}" if "box" in df.columns and pd.notna(r.box) else ""
            out.append(f"    Call: {r.call} ({'shotgun' if r.shotgun else 'under center'}{box}); "
                       f"matchup favoured {r.matchup_favours} by {abs(r.call_adv_matchup):.3f} EPA; "
                       f"player fit {r.player_fit:+.3f} ({r.fit_role})")
        out.append(textwrap.indent(textwrap.fill(r.desc, 90), "    "))
    return "\n".join(out)


def report(a, season, db_path, week, last_week) -> tuple[str, str]:
    """(file stem, text) for the requested view."""
    if a.calls:
        best = db.top_plays(season, week, a.top, db_path, order_by="process_raw")
        worst = db.top_plays(season, week, a.top, db_path, order_by="process_raw", ascending=True)
        return (f"week{week}_calls", show(best, f"Best {a.top} calls, Week {week}", "process_score")
                + "\n" + show(worst, f"Worst {a.top} calls, Week {week}", "process_score"))
    if a.season_top:
        return (f"season_top{a.season_top}",
                show(db.top_plays(season, None, a.season_top, db_path),
                     f"Top {a.season_top} plays of {season} (weeks 1-{last_week})"))
    return (f"week{week}_top{a.top}",
            show(db.top_plays(season, week, a.top, db_path), f"Top {a.top} plays, Week {week}"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=data.CURRENT_SEASON)
    ap.add_argument("--week", type=int)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--season-top", type=int)
    ap.add_argument("--calls", action="store_true", help="best and worst calls of the week")
    ap.add_argument("--train", action="store_true", help="(re)train the Phase 2 models")
    ap.add_argument("--variant", choices=["both", *process.VARIANTS], default="both")
    ap.add_argument("--result-only", action="store_true", help="Phase 1 scoring only")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()

    if a.train:
        process.train_and_save(a.season - 1)

    pbp = data.load(a.season, force=a.refresh)
    plays_all = clean.scrimmage_plays(pbp)

    if a.result_only:
        plays = score.score(plays_all)
        db.save(plays, a.season)
        week = a.week or int(plays.week.max())
        print(f"Scored {len(plays):,} plays, weeks 1-{int(plays.week.max())}")
        print(report(a, a.season, db.DB_PATH, week, int(plays.week.max()))[1])
        return

    variants = process.VARIANTS if a.variant == "both" else (a.variant,)
    built = process.build([a.season - 1, a.season])
    RESULTS_DIR.mkdir(exist_ok=True)
    for v in variants:
        plays = plays_all
        if v == "ftn":
            cut = process.last_charted_week(a.season, plays_all)
            plays = plays_all[plays_all["week"] <= cut]
            if plays.empty:
                print("\n[with FTN] FTN hasn't charted a full week yet; skipped.")
                continue
        last_week = int(plays["week"].max())
        week = a.week or last_week
        if week > last_week:
            print(f"\n[{LABELS[v]}] Week {week} isn't scored in this output "
                  f"(it covers weeks 1-{last_week}); skipped.")
            continue
        proc = process.score_season(a.season, v, built)
        cols = [c for c in process.OUTPUT_COLUMNS
                if v == "ftn" or c not in process.FTN_FEATURES]
        scored = plays.merge(proc[["play_key"] + cols], on="play_key", how="left")
        scored = score.combine(process.add_process(score.score(scored)))
        db_path = data.DATA_DIR / f"plays_{v}.db"
        db.save(scored, a.season, db_path)

        stem, text = report(a, a.season, db_path, week, last_week)
        header = (f"[{LABELS[v]}] Scored {len(scored):,} plays, weeks 1-{last_week}"
                  + (" (last week FTN has fully charted)" if v == "ftn" else ""))
        path = RESULTS_DIR / f"{stem}_{LABELS[v]}.txt"
        path.write_text(header + "\n" + text + "\n")
        print(f"\n{header}\nSaved to {path.relative_to(RESULTS_DIR.parent)}{text}")


if __name__ == "__main__":
    main()
