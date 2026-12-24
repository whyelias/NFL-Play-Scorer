"""JSON files for the website: a detailed top 10 and worst 10 and, optionally, a
lighter top 100, one file per output, week and list.

  results/web/<with_ftn|no_ftn>/<season>_week<NN>_top10.json
  results/web/<with_ftn|no_ftn>/<season>_week<NN>_worst10.json  (--web)
  results/web/<with_ftn|no_ftn>/<season>_week<NN>_top100.json   (--top100 or --web)

The top-10 and worst-10 entries carry everything needed to explain a play (the situation, the
three component scores and what drove each); the top-100 entries carry just
enough for a table row.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path


def _num(v, nd=3):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return round(float(v), nd)


def _clock(r) -> str:
    period = "OT" if r.qtr >= 5 else f"Q{int(r.qtr)}"
    s = int(r.quarter_seconds_remaining)
    return f"{period} {s // 60}:{s % 60:02d}"


def _outcome(r) -> str | None:
    """How the play ended, when that is more than a gain or a loss of yards."""
    returned = " returned for a touchdown" if r.touchdown == 1 else ""
    if r.interception == 1:
        return "interception" + returned
    if r.fumble_lost == 1:
        return "fumble returned for a touchdown" if returned else "fumble lost"
    if r.touchdown == 1:
        return "touchdown"
    if r.down == 4 and r.first_down != 1:
        return "turnover on downs"
    return "sack" if r.sack == 1 else None


def light(rank: int, r) -> dict:
    return {
        "rank": rank,
        "play_key": r.play_key,
        "week": int(r.week),
        "team": r.posteam,
        "opponent": r.defteam,
        "clock": _clock(r),
        "down": None if r.down != r.down else int(r.down),
        "distance": int(r.ydstogo),
        "yardline_100": _num(r.yardline_100, 0),
        "score_diff": int(r.score_differential),
        "outcome": _outcome(r),
        "description": r.desc,
        "play_score": _num(r.play_score, 1),
        "process_score": _num(r.process_score, 1),
        "result_score": _num(r.result_score, 1),
        "execution_score": _num(r.execution_score, 1),
    }


def detailed(rank: int, r) -> dict:
    d = light(rank, r)
    d.update({
        "game_id": r.game_id,
        "play_id": int(r.play_id),
        "win_prob_before": _num(r.wp),
        "result": {"epa": _num(r.epa), "wpa": _num(r.wpa), "yards": _num(r.yards_gained, 0)},
        "process": {
            "call": r.call,
            "formation": "shotgun" if r.shotgun else "under center",
            "box": _num(getattr(r, "box", None), 0),
            "matchup_favours": r.matchup_favours,
            "call_edge_epa": _num(r.call_adv_matchup),
            "key_player_role": r.fit_role,
            "key_player_fit_epa": _num(r.player_fit),
        },
        "execution": {
            "kind": r.exec_kind,
            "expected_epa": _num(r.xepa_exec),
            "over_expected_epa": _num(r.execution_raw),
            "completion_prob": _num(r.cp) if r.exec_kind == "throw" else None,
            "air_yards": _num(r.air_yards, 0) if r.exec_kind == "throw" else None,
        },
    })
    return d


def write(df, path: Path, *, kind: str, variant: str, season: int, week: int | None,
          weeks_covered: int, weights: dict) -> Path:
    make = detailed if kind == "detailed" else light
    payload = {
        "season": season,
        "week": week,
        "output": variant,
        "weeks_covered": [1, weeks_covered],
        "weights": weights,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "plays": [make(i, r) for i, r in enumerate(df.itertuples(), 1)],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1) + "\n")
    return path
