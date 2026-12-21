"""Result score (Phase 1) and the combined play score.

Result_raw = pct(EPA) + WPA_WEIGHT * pct(WPA)

Why percentile ranks: EPA is in points (about -10 to +7) and WPA is a
probability (-1 to +1), so each must be put on a common scale before adding.
Z-scores don't work here: WPA is far more heavy-tailed than EPA (kurtosis ~16
vs ~5), so a few late-game plays reached 9+ SDs on WPA and swamped EPA no
matter what WPA_WEIGHT said. Percentile ranks give both components the same
0-1 range, so WPA_WEIGHT is the real relative weight.

Leverage: WPA already grows in close, late games (the same 10-yard gain moves
win probability far more with 1:00 left in a tie game than in a blowout), so
it carries the leverage term from the spec without a separate multiplier.

PlayScore (0-100) = percentile of Result_raw among all scored plays this
season. Phase 2 adds Process (process.py), Phase 3 adds Execution (execution.py),
and combine() weights the three. The weights start at the spec's 0.45 / 0.35 /
0.20 and are replaced by the tuned ones in weights.json (written by tune.py from
hand-scored plays) once it exists.
"""
import json
from pathlib import Path

import pandas as pd

WPA_WEIGHT = 1.0  # tune once hand-labeled plays exist

# Starting weights from the formula spec, used until weights.json has tuned ones.
DEFAULT_WEIGHTS = {"process": 0.45, "result": 0.35, "execution": 0.20}
COMPONENTS = {"process": "process_raw", "result": "result_raw", "execution": "execution_raw"}
WEIGHTS_FILE = Path(__file__).resolve().parent.parent / "weights.json"


def load_weights(variant: str) -> dict:
    """Tuned weights for this variant if weights.json has them, else the defaults."""
    if WEIGHTS_FILE.exists():
        saved = json.loads(WEIGHTS_FILE.read_text()).get(variant)
        if saved:
            return {k: float(saved[k]) for k in DEFAULT_WEIGHTS}
    return dict(DEFAULT_WEIGHTS)


def scaled(s: pd.Series) -> pd.Series:
    """Percentile rank (0-1) within the season."""
    return s.rank(pct=True)


def score(plays: pd.DataFrame, wpa_weight: float = WPA_WEIGHT) -> pd.DataFrame:
    df = plays.copy()
    df["pct_epa"] = scaled(df["epa"])
    df["pct_wpa"] = scaled(df["wpa"])
    df["result_raw"] = df["pct_epa"] + wpa_weight * df["pct_wpa"]
    df["result_score"] = (df["result_raw"].rank(pct=True) * 100).round(1)
    df["play_score"] = df["result_score"]  # only component so far
    return df


def play_raw(pcts: pd.DataFrame, weights: dict) -> pd.Series:
    """Weighted average of the component percentiles (columns named like
    COMPONENTS' keys)."""
    total = sum(weights.values())
    return sum(w * pcts[k] for k, w in weights.items()) / total


def component_pcts(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({k: df[c].rank(pct=True) for k, c in COMPONENTS.items()})


def combine(df: pd.DataFrame, weights: dict | None = None) -> pd.DataFrame:
    """play_score from Process, Result and Execution, each as a season percentile
    (0-1), weighted, then turned back into a 0-100 percentile."""
    df = df.copy()
    weights = weights or dict(DEFAULT_WEIGHTS)
    df["execution_score"] = (df["execution_raw"].rank(pct=True) * 100).round(1)
    df["play_raw"] = play_raw(component_pcts(df), weights)
    df["play_score"] = (df["play_raw"].rank(pct=True) * 100).round(1)
    return df
