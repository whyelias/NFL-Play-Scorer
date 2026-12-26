"""Play scorer CLI.

  python run.py --train             # once: download 2016-2025 and train the Process and Execution models
  python run.py                     # update data, latest week's top 10, two ways (see below)
  python run.py --week 12 --top 20  # a specific week
  python run.py --season-top 25     # best plays of the season so far
  python run.py --calls --week 12   # best and worst calls of a week (Process only)
  python run.py --variant noftn     # only one of the two outputs
  python run.py --top100            # also a lighter top 100 of the week
  python run.py --web               # everything the website shows: top 10, worst 10 and top 100 of every week, and every game
  python run.py --review            # write this week's ~20-play batch to hand-score
  python run.py --tune              # fit the weights to your hand scores (weights.json)
  python run.py --result-only       # Phase 1 scoring, no model needed
  python run.py --refresh           # force a fresh download

Every run writes two separate outputs, each with its own database and report:

  with FTN    data/plays_ftn.db,   results/<report>_with_ftn.txt
              uses FTN charting (box count, blitz rate); only weeks FTN has fully charted
  without FTN data/plays_noftn.db, results/<report>_no_ftn.txt
              no FTN features; every week in the play-by-play

Website files (JSON) go to results/web/<with_ftn|no_ftn>/.
"""
import argparse
import textwrap
from pathlib import Path

import pandas as pd

from playscore import clean, data, db, execution, export, fresh, games, process, review, score, tune, website

RESULTS_DIR = Path(__file__).resolve().parent / "results"
WEB_DIR = RESULTS_DIR / "web"
LABELS = {"ftn": "with_ftn", "noftn": "no_ftn"}
LONG_LIST = 100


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
        if "execution_score" in df.columns:
            line += f"  Execution {r.execution_score:5.1f}"
        out.append(line)
        if has_process:
            box = f", box {int(r.box)}" if "box" in df.columns and pd.notna(r.box) else ""
            out.append(f"    Call: {r.call} ({'shotgun' if r.shotgun else 'under center'}{box}); "
                       f"matchup favoured {r.matchup_favours} by {abs(r.call_adv_matchup):.3f} EPA; "
                       f"player fit {r.player_fit:+.3f} ({r.fit_role})")
        if "execution_raw" in df.columns:
            extra = (f", completion prob {r.cp:.0%}, {int(r.air_yards)} air yards"
                     if r.exec_kind == "throw" else "")
            out.append(f"    Execution: {r.execution_raw:+.2f} EPA over the {r.exec_kind}'s "
                       f"expected {r.xepa_exec:+.2f}{extra}")
        out.append(textwrap.indent(textwrap.fill(r.desc, 90), "    "))
    return "\n".join(out)


def show_light(df, title) -> str:
    """One line per play, for the long list."""
    out = [f"\n{title}", "=" * len(title),
           "  #  Score  Proc   Res  Exec  Play"]
    for i, r in enumerate(df.itertuples(), 1):
        desc = textwrap.shorten(r.desc, 80, placeholder="...")
        out.append(f"{i:>3}  {r.play_score:5.1f} {r.process_score:5.1f} {r.result_score:5.1f} "
                   f"{r.execution_score:5.1f}  Wk{r.week} {r.posteam} vs {r.defteam}, "
                   f"{situation(r)}: {desc}")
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
    ap.add_argument("--train", action="store_true", help="(re)train the Process and Execution models")
    ap.add_argument("--variant", choices=["both", *process.VARIANTS], default="both")
    ap.add_argument("--result-only", action="store_true", help="Phase 1 scoring only")
    ap.add_argument("--top100", action="store_true",
                    help=f"also write a lighter top {LONG_LIST} (text and JSON)")
    ap.add_argument("--web", action="store_true",
                    help="write the website's files for every finished week, and add "
                         "headings for new top and worst plays to writeups/ and batches to labels/")
    ap.add_argument("--review", action="store_true",
                    help="write this week's batch of plays to hand-score (labels/)")
    ap.add_argument("--force-review", action="store_true",
                    help="overwrite an existing batch (discards edits in it)")
    ap.add_argument("--tune", action="store_true",
                    help="fit the weights to your hand scores and save them to weights.json")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()

    if a.train:
        hist = process.train_and_save(a.season - 1)
        execution.train_and_save(hist)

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
    # One hand-scoring batch per week, from the output that covers every week.
    review_variant = "noftn" if "noftn" in variants else variants[0]
    built = process.build([a.season - 1, a.season])
    RESULTS_DIR.mkdir(exist_ok=True)
    finished = []
    if a.web:
        schedule = data.load_schedule(a.season)
        finished = website.complete_weeks(schedule, set(pbp["game_id"]))
        games.write_schedule(schedule, WEB_DIR, fresh.finals())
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
        proc = execution.score(process.score_season(a.season, v, built), v)
        cols = [c for c in process.OUTPUT_COLUMNS + execution.OUTPUT_COLUMNS
                if v == "ftn" or c not in process.FTN_FEATURES]
        scored = plays.merge(proc[["play_key"] + cols], on="play_key", how="left")
        scored = process.add_process(score.score(scored))
        if a.tune:
            result = tune.tune(scored, review.load_labels())
            if result is None:
                print(f"\n[{LABELS[v]}] Fewer than {tune.MIN_LABELS} hand-scored plays in this "
                      "output; weights not tuned. Score plays on the site first.")
            else:
                tune.save(v, result)
                print(f"\n[{LABELS[v]}] " + tune.describe(result))
        weights = score.load_weights(v)
        scored = score.combine(scored, weights)
        db_path = data.DATA_DIR / f"plays_{v}.db"
        db.save(scored, a.season, db_path)

        stem, text = report(a, a.season, db_path, week, last_week)
        w = " / ".join(f"{weights[k]:.2f}" for k in score.DEFAULT_WEIGHTS)
        header = (f"[{LABELS[v]}] Scored {len(scored):,} plays, weeks 1-{last_week}"
                  + (" (last week FTN has fully charted)" if v == "ftn" else "")
                  + f"\nWeights Process / Result / Execution: {w}")
        path = RESULTS_DIR / f"{stem}_{LABELS[v]}.txt"
        path.write_text(header + "\n" + text + "\n")
        print(f"\n{header}\nSaved to {path.relative_to(RESULTS_DIR.parent)}{text}")

        # Website files: the detailed list, and the light top 100 on request.
        web_week = None if a.season_top else week
        span = f"week{week:02d}" if web_week else "season"
        meta = dict(variant=LABELS[v], season=a.season, week=web_week,
                    weeks_covered=last_week, weights=weights)
        if not a.calls:
            top = db.top_plays(a.season, web_week, a.season_top or a.top, db_path)
            n = a.season_top or a.top
            export.write(top, WEB_DIR / LABELS[v] / f"{a.season}_{span}_top{n}.json",
                         kind="detailed", **meta)
        if a.top100:
            long = db.top_plays(a.season, web_week, LONG_LIST, db_path)
            where = f"Week {week}" if web_week else f"{a.season} (weeks 1-{last_week})"
            long_text = show_light(long, f"Top {LONG_LIST} plays, {where}")
            long_path = RESULTS_DIR / f"{a.season}_{span}_top{LONG_LIST}_{LABELS[v]}.txt"
            long_path.write_text(header + "\n" + long_text + "\n")
            export.write(long, WEB_DIR / LABELS[v] / f"{a.season}_{span}_top{LONG_LIST}.json",
                         kind="light", **meta)
            print(f"Top {LONG_LIST} saved to {long_path.relative_to(RESULTS_DIR.parent)}")

        if a.web:
            weeks = [w for w in finished if w <= last_week]
            featured = website.write_weeks(a.season, weeks, db_path, WEB_DIR / LABELS[v],
                                           variant=LABELS[v], weeks_covered=last_week,
                                           weights=weights)
            # The last two weeks: FTN charts a week late, which can change the lists.
            for w in weeks[-2:]:
                website.add_writeup_headings(a.season, w, featured[w], situation)
                if v == review_variant:  # the plays to score by hand; never replaces a batch
                    review.write_batch(scored, a.season, w, situation)
            n_games = games.write_games(a.season, db_path, WEB_DIR / LABELS[v])
            print(f"Website files for {len(weeks)} weeks and {n_games} games written to "
                  f"{(WEB_DIR / LABELS[v]).relative_to(RESULTS_DIR.parent)}")

        if a.review and v == review_variant:
            path, written = review.write_batch(scored, a.season, week, situation,
                                               force=a.force_review)
            rel = path.relative_to(RESULTS_DIR.parent)
            print(f"\nHand-scoring batch for Week {week}: {rel}" if written else
                  f"\n{rel} already exists (it may have your edits); left it alone. "
                  "Use --force-review to replace it.")

if __name__ == "__main__":
    main()
