import json
from pathlib import Path

import pytest

from harness import dataset


@pytest.fixture
def inputs():
    return dataset.probes.load()


def test_real_training_folds_and_repetition(tmp_path, inputs):
    rows, meta = inputs
    report = dataset.build(tmp_path)
    assert report["promoted"] is False
    folder = Path(report["directory"])
    frozen = json.loads((folder / "frozen.json").read_text())
    assert sum(r["challenger"]["groups"] for r in report["results"].values()) == len({
        r["group"] for r in rows if r["split"] == "holdout"})
    for family, model in frozen["folds"].items():
        samples = json.loads((folder / family / "train.json").read_text())
        assert all(set(pair) == {"x","y"} for pair in samples)
        assert model["training_groups"] == len({
            r["group"] for r in rows if r["split"] == "train" and r["family"] != family})
        assert model["weights"] == dataset.fit(samples)
    again = dataset.build(tmp_path)
    assert report["results"] == again["results"]
    assert report["model_sha256"] == again["model_sha256"]
    assert len(json.loads((Path(again["directory"])/"series.json").read_text())) == 2
    next(folder.glob("*/train.json")).write_text("[]")
    with pytest.raises(ValueError, match="training data changed"):
        dataset.build(tmp_path)


@pytest.mark.parametrize("key", ["source", "graph", "group"])
def test_reject_cross_split_overlap(inputs, key):
    rows, meta = inputs
    training = next(r for r in rows if r["split"]=="train")
    test = next(r for r in rows if r["split"]=="holdout")
    test[key] = training[key]
    with pytest.raises(ValueError, match="overlapping"):
        dataset.split(rows, meta["split"])


@pytest.mark.parametrize("key", ["winner", "history", "problem_id", "tile", "pipeline", "rank"])
def test_forbid_identity_and_history(inputs, key):
    rows, meta = inputs
    rows[0]["features"][key] = 0.5
    with pytest.raises(ValueError, match="unauthorized"):
        dataset.split(rows, meta["split"])


def test_heldout_labels_never_fit(inputs, tmp_path, monkeypatch):
    rows, meta = inputs
    monkeypatch.setattr(dataset.probes, "load", lambda: (rows,meta))
    first = dataset.build(tmp_path)
    for row in rows:
        if row["split"] == "holdout":
            row["actual"] = 1 / row["actual"]
    second = dataset.build(tmp_path)
    assert first["model_sha256"] == second["model_sha256"]
    assert first["results"] != second["results"]
    with pytest.raises(ValueError, match="held-out"):
        list(dataset.pairs(dataset.split(rows, meta["split"])["holdout"], 0))


def test_ties_and_order_invariance(inputs):
    rows, meta = inputs
    panels = dataset.split(rows, meta["split"])["holdout"]
    zeros = [0] * len(dataset.FEATURES)
    for row in panels[0]:
        row["estimate"] = 1
    a = dataset.evaluate(panels, zeros, meta["policy"])
    b = dataset.evaluate([list(reversed(g)) for g in panels], zeros, meta["policy"])
    assert a == b and a["counts"]["predicted_tie"] > 0
    panels[0][0]["stable"] = False
    assert dataset.evaluate(panels, zeros, meta["policy"])["counts"]["uncovered"] > 0


@pytest.mark.parametrize("file", ["report.json", "frozen.json", "series.json"])
def test_tampering_blocks_aggregation(tmp_path, file):
    result = dataset.build(tmp_path)
    folder = Path(result["directory"])
    path = folder / file
    content = json.loads(path.read_text())
    if file == "report.json":
        next(iter(content["results"].values()))["challenger"]["mean_regret"] = -99
    elif file == "frozen.json":
        next(iter(content["folds"].values()))["weights"][0] = -99
    else:
        content[0]["mean_family_regret"] = -99
    path.write_text(json.dumps(content))
    with pytest.raises(ValueError, match="ranking receipt changed"):
        dataset.build(tmp_path)
    assert list(folder.parent.glob("*/series.json")) == [folder / "series.json"]


def test_unindexed_report_cannot_enter_series(tmp_path):
    folder = Path(dataset.build(tmp_path)["directory"])
    forged = folder.parent / ("f"*32)
    forged.mkdir()
    (forged / "report.json").write_text('{"challenger":{"mean_regret":-99}}')
    new = Path(dataset.build(tmp_path)["directory"])
    series = json.loads((new / "series.json").read_text())
    assert {point["id"] for point in series} == {folder.name, new.name}
