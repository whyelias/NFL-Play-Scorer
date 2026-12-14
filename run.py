"""Phase 1 CLI.

  python run.py                     # update data, show latest week's top 10
  python run.py --week 12 --top 20  # a specific week
  python run.py --season-top 25     # best plays of the season so far
  python run.py --refresh           # force a fresh download
"""
import argparse
import textwrap

from playscore import clean, data, db, score


def show(df, title):
    print(f"\n{title}\n" + "=" * len(title))
    for i, r in enumerate(df.itertuples(), 1):
        period = "OT" if r.qtr >= 5 else f"Q{int(r.qtr)}"
        situation = (f"{period} {int(r.quarter_seconds_remaining)//60}:"
                     f"{int(r.quarter_seconds_remaining)%60:02d}, "
                     f"{int(r.down) if r.down == r.down else '-'}&{int(r.ydstogo)}, "
                     f"score diff {int(r.score_differential):+d}")
        print(f"{i:>2}. [{r.play_score:5.1f}] Wk{r.week} {r.posteam} vs {r.defteam} | {situation}")
        print(f"    EPA {r.epa:+.2f}  WPA {r.wpa:+.3f}")
        print(textwrap.indent(textwrap.fill(r.desc, 90), "    "))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week", type=int)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--season-top", type=int)
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()

    pbp = data.load(a.season, force=a.refresh)
    plays = score.score(clean.scrimmage_plays(pbp))
    db.save(plays, a.season)
    print(f"Scored {len(plays):,} plays, weeks {plays.week.min()}-{plays.week.max()}")

    if a.season_top:
        show(db.top_plays(a.season, None, a.season_top), f"Top {a.season_top} plays of {a.season}")
    else:
        week = a.week or int(plays.week.max())
        show(db.top_plays(a.season, week, a.top), f"Top {a.top} plays, Week {week}")


if __name__ == "__main__":
    main()
