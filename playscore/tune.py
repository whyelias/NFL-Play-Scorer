"""Fit the Process / Result / Execution weights to your hand scores.

For every weighting on a 0.05 grid (each weight 0 to 1, summing to 1), the whole
season is re-scored and compared with your `my_score` on the plays you've
labelled. The weighting with the smallest squared error wins.

A few dozen labels can't pin three weights down on their own, so the fitted
weights are blended with the starting ones (0.45 / 0.35 / 0.20):

    weights = start + n / (n + PRIOR_LABELS) * (fitted - start)

With 20 labels that moves a sixth of the way toward the fit; with 200, two-thirds.
If labels span at least two weeks, a leave-one-week-out check reports whether the
tuned weights also predict a week they weren't fitted on.
"""
from __future__ import annotations

import itertools
import json
from datetime import date

import numpy as np
import pandas as pd

from . import score

STEP = 0.05
PRIOR_LABELS = 100
MIN_LABELS = 10


def grid(step: float = STEP) -> list[dict]:
    n = round(1 / step)
    out = []
    for p, r in itertools.product(range(n + 1), repeat=2):
        if p + r <= n:
            out.append({"process": p / n, "result": r / n, "execution": (n - p - r) / n})
    return out


def _scores(pcts: pd.DataFrame, weights: dict) -> pd.Series:
    return score.play_raw(pcts, weights).rank(pct=True) * 100


def _sse(pcts, idx, y, weights) -> float:
    return float(((_scores(pcts, weights).loc[idx].to_numpy() - y) ** 2).sum())


def fit(pcts: pd.DataFrame, idx, y, candidates) -> dict:
    errs = [_sse(pcts, idx, y, w) for w in candidates]
    return candidates[int(np.argmin(errs))]


def shrink(fitted: dict, n: int) -> dict:
    a = n / (n + PRIOR_LABELS)
    start = score.DEFAULT_WEIGHTS
    return {k: round(start[k] + a * (fitted[k] - start[k]), 3) for k in start}


def tune(scored: pd.DataFrame, labels: pd.DataFrame) -> dict | None:
    """Weights fitted to `labels` for one output's season of scored plays.
    None if there are too few labelled plays in this output."""
    df = scored.reset_index(drop=True)
    pcts = score.component_pcts(df)
    lab = labels.merge(df[["play_key"]].reset_index(), on="play_key")
    n = len(lab)
    if n < MIN_LABELS:
        return None
    idx, y = lab["index"].to_numpy(), lab["my_score"].to_numpy()
    candidates = grid()
    fitted = fit(pcts, idx, y, candidates)
    weights = shrink(fitted, n)

    def rmse(w, i=idx, t=y):
        return float(np.sqrt(_sse(pcts, i, t, w) / len(t)))

    out = {
        **weights,
        "fitted": fitted,
        "labels": n,
        "weeks": sorted(int(w) for w in lab["week"].unique()),
        "edited": int((lab["my_score"] - lab["program_score"]).abs().gt(0.05).sum()),
        "rmse_start": round(rmse(score.DEFAULT_WEIGHTS), 2),
        "rmse_tuned": round(rmse(weights), 2),
        "updated": date.today().isoformat(),
    }
    # Leave one week out: fit on the other weeks, test on this one.
    weeks = lab["week"].unique()
    if len(weeks) >= 2:
        errs_start, errs_cv = [], []
        for wk in weeks:
            test = lab["week"] == wk
            w = shrink(fit(pcts, idx[~test], y[~test], candidates), int((~test).sum()))
            errs_cv.append(_sse(pcts, idx[test], y[test], w))
            errs_start.append(_sse(pcts, idx[test], y[test], score.DEFAULT_WEIGHTS))
        out["holdout_rmse_start"] = round(float(np.sqrt(sum(errs_start) / n)), 2)
        out["holdout_rmse_tuned"] = round(float(np.sqrt(sum(errs_cv) / n)), 2)
    return out


def save(variant: str, result: dict) -> None:
    saved = json.loads(score.WEIGHTS_FILE.read_text()) if score.WEIGHTS_FILE.exists() else {}
    saved[variant] = result
    score.WEIGHTS_FILE.write_text(json.dumps(saved, indent=2) + "\n")


def describe(result: dict) -> str:
    w = ", ".join(f"{k} {result[k]:.2f}" for k in score.DEFAULT_WEIGHTS)
    f = ", ".join(f"{k} {result['fitted'][k]:.2f}" for k in score.DEFAULT_WEIGHTS)
    lines = [
        f"Tuned weights: {w}",
        f"  best fit on your labels alone: {f} "
        f"(blended with the starting weights; {result['labels']} labels, "
        f"{result['edited']} changed from the program's score, weeks {result['weeks']})",
        f"  error vs your scores (RMSE, points): start {result['rmse_start']}, "
        f"tuned {result['rmse_tuned']}",
    ]
    if "holdout_rmse_tuned" in result:
        lines.append(f"  on weeks left out of the fit: start {result['holdout_rmse_start']}, "
                     f"tuned {result['holdout_rmse_tuned']}")
    if result["edited"] == 0:
        lines.append("  Note: you haven't changed any scores yet, so the labels just "
                     "agree with the current weights.")
    return "\n".join(lines)
