"""Phase 1 scoring: the Result component only.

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
season. Phase 2/3 add Process and Execution and re-weight
(0.45 / 0.35 / 0.20); this module will then combine them.
"""
import pandas as pd

WPA_WEIGHT = 1.0  # tune once hand-labeled plays exist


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
