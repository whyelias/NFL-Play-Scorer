"""Phase 3: the hand-scoring batch and the weight tuning."""
import numpy as np
import pandas as pd

from playscore import review, score, tune


def _season(n=3000, weeks=(12, 13, 14), seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({
        "play_key": [f"p{i}" for i in range(n)],
        "week": rng.choice(weeks, n),
        "process_raw": rng.random(n),
        "result_raw": rng.random(n),
        "execution_raw": rng.random(n),
        "posteam": "AAA", "defteam": "BBB", "desc": "a play",
    })
    df = score.combine(df)
    for k, c in [("process", "process_raw"), ("result", "result_raw")]:
        df[f"{k}_score"] = df[c].rank(pct=True) * 100
    return df


def test_batch_mixes_top_middle_bottom_and_disagreements():
    df = _season()
    wk = df[df["week"] == 14]
    batch = review.pick(wk, seed=1)
    assert len(batch) == 20
    assert batch["play_key"].is_unique
    counts = batch["picked_because"].value_counts()
    assert counts["top 10"] == 10
    assert set(batch.loc[batch["picked_because"] == "top 10", "play_key"]) == set(
        wk.nlargest(10, "play_raw")["play_key"])
    assert counts["near bottom"] == 3 and counts["middle"] == 3
    # Same week, same seed: same plays.
    assert list(review.pick(wk, seed=1)["play_key"]) == list(batch["play_key"])


def test_tuning_moves_toward_the_weights_behind_the_labels():
    df = _season()
    true = {"process": 0.1, "result": 0.7, "execution": 0.2}
    target = score.play_raw(score.component_pcts(df), true).rank(pct=True) * 100
    rng = np.random.default_rng(3)
    lab = df.sample(300, random_state=4)[["play_key", "week", "play_score"]]
    lab = lab.rename(columns={"play_score": "program_score"})
    lab["my_score"] = (target.loc[lab.index] + rng.normal(0, 3, len(lab))).clip(0, 100)
    out = tune.tune(df, lab)
    assert abs(out["fitted"]["process"] - 0.1) <= 0.1
    assert abs(out["fitted"]["result"] - 0.7) <= 0.1
    # Blended with the start: 300 labels move it three-quarters of the way.
    assert out["result"] > score.DEFAULT_WEIGHTS["result"]
    assert out["rmse_tuned"] < out["rmse_start"]
    assert out["holdout_rmse_tuned"] < out["holdout_rmse_start"]
    assert abs(sum(out[k] for k in score.DEFAULT_WEIGHTS) - 1) < 1e-6


def test_too_few_labels_leaves_weights_alone():
    df = _season()
    lab = df.head(5)[["play_key", "week"]].assign(my_score=50.0, program_score=50.0)
    assert tune.tune(df, lab) is None


def test_a_new_batch_has_no_scores_and_the_sites_scores_win(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "LABELS_DIR", tmp_path)
    df = _season().assign(execution_score=50.0)
    path, written = review.write_batch(df, 2026, 14, lambda r: "Q1 1:00, 1&10, score diff +0")
    assert written and review.load_labels().empty
    sheet = pd.read_csv(path)
    keys = list(sheet["play_key"])
    sheet["my_score"] = [70.0, 60.0] + [None] * 18  # typed into the file
    sheet.to_csv(path, index=False)
    (tmp_path / "from_site.csv").write_text(
        f"play_key,week,program_score,my_score\n{keys[0]},14,99.0,12.5\np1,3,40.0,55.0\n")
    lab = review.load_labels().set_index("play_key")
    assert dict(lab["my_score"]) == {keys[0]: 12.5, keys[1]: 60.0, "p1": 55.0}
    assert lab["week"].dtype.kind in "if" and not review.write_batch(df, 2026, 14, None)[1]


def test_load_labels_skips_blank_scores(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "LABELS_DIR", tmp_path)
    pd.DataFrame({"play_key": ["a", "b", "c"], "week": [1, 1, 1],
                  "program_score": [90, 50, 10], "my_score": [95, None, 130]}).to_csv(
        tmp_path / "2026_week01.csv", index=False)
    lab = review.load_labels()
    assert list(lab["play_key"]) == ["a", "c"]
    assert lab["my_score"].max() == 100
