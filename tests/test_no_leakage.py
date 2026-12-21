"""The Phase 2 features for a game must not depend on that game or later ones."""
import numpy as np
import pandas as pd

from playscore import process, tendencies


def _plays(epa_week2: float) -> pd.DataFrame:
    rows = []
    for season in (2024, 2025):
        for week in (1, 2, 3):
            for i in range(20):
                epa = epa_week2 if (season == 2025 and week == 2) else 0.1 * (i % 3)
                rows.append(dict(
                    season=season, week=week, posteam="AAA", defteam="BBB",
                    qb_dropback=i % 2, epa=epa, down=1, wp=0.5,
                    box=7.0, blitz=np.nan, man=np.nan, pressure=np.nan,
                    **{c.lower(): np.nan for c in tendencies.COVERAGES}))
    return pd.DataFrame(rows)


def test_to_date_features_ignore_current_and_later_weeks():
    a = tendencies.to_date_features(_plays(epa_week2=0.0))
    b = tendencies.to_date_features(_plays(epa_week2=5.0))
    key = ["season", "week", "team"]
    a, b = a.set_index(key).sort_index(), b.set_index(key).sort_index()
    # Changing 2025 week 2 must not move 2025 weeks 1-2 ...
    for wk in (1, 2):
        pd.testing.assert_series_equal(a.loc[(2025, wk, "BBB")], b.loc[(2025, wk, "BBB")])
    # ... but does move week 3, which comes after it.
    assert not np.allclose(a.loc[(2025, 3, "BBB")]["def_pass_epa"],
                           b.loc[(2025, 3, "BBB")]["def_pass_epa"])


def test_player_fit_uses_earlier_weeks_only():
    df = pd.DataFrame(dict(
        season=[2025] * 3, week=[1, 2, 3], fit_player=["p"] * 3,
        fit_role=["rusher"] * 3, resid=[1.0, 1.0, 1.0]))
    fit = process.player_fit(df).to_numpy()
    assert fit[0] == 0  # nothing before week 1
    assert 0 < fit[1] < fit[2]
