"""Keep only real offensive snaps worth scoring."""
import pandas as pd


def scrimmage_plays(pbp: pd.DataFrame, keep_def_penalties: bool = False) -> pd.DataFrame:
    """Runs, passes, sacks and scrambles. Drops kneels, spikes, special teams,
    two-point tries, aborted snaps, no-play penalties and rows missing EPA/WPA.

    Also drops plays where an accepted defensive penalty was enforced on the play:
    nflverse folds those penalty yards into EPA/WPA, which would score the
    defender's mistake rather than the play. Penalties enforced between downs
    (e.g. after a touchdown) don't change the play's EPA, so those plays stay.

    keep_def_penalties=True keeps them. The Phase 2 model trains that way: drawing
    pass interference is a real, repeatable payoff of some calls (deep shots), so
    leaving those plays out would undervalue those calls."""
    def_penalty_on_play = (
        (pbp["penalty"] == 1)
        & (pbp["penalty_team"] == pbp["defteam"])
        & ~pbp["desc"].str.contains("enforced between downs", na=False)
    )
    df = pbp[
        pbp["play_type"].isin(["pass", "run"])
        & (pbp["qb_kneel"] != 1)
        & (pbp["qb_spike"] != 1)
        & (pbp["two_point_attempt"] != 1)
        & (pbp["aborted_play"] != 1)
        & pbp["epa"].notna()
        & pbp["wpa"].notna()
        & (keep_def_penalties | ~def_penalty_on_play)
    ].copy()
    df["def_penalty_on_play"] = def_penalty_on_play.loc[df.index].to_numpy()
    df["play_key"] = df["game_id"] + "_" + df["play_id"].astype(int).astype(str)
    return df.reset_index(drop=True)
