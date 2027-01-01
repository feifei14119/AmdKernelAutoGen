import pytest
from gpu_sim.capture import measure
from gpu_sim.profile import load
from gpu_sim.validation import comparison, ranking, replay


def test_repeat():
    r = replay(load())
    assert all(s["passed"] for s in r["lds"])
    assert r["transfer"]["count"] == 48 and r["trace"]["passed"]
    assert r["trace"]["count"] == 27
    with pytest.raises(ValueError):
        measure(load())


def test_non_generic_archive_rejected(tmp_path):
    import json
    import lzma
    from gpu_sim.profile import digest

    archive = tmp_path / "old.json.xz"
    data = {"provider": {"schema": "old"}}
    with lzma.open(archive, "xt") as f:
        json.dump({"data": data, "sha256": digest(data)}, f)
    with pytest.raises(ValueError, match="v2 hardware suite"):
        replay(load(), archive)


def test_ties():
    r = ranking([comparison(i, 100, 100 + 10 * i) for i in range(5)])
    assert r["coverage"] == 0 and not r["passed"]
    assert r["top_k_recall_range"] == [1 / 3, 1.0]


def test_provider_boundary():
    from gpu_sim.api import analyze
    from gpu_sim.profile import digest

    result = replay(load())
    assert result["provider"] == "gfx1100-gpu-sim-prob/2"
    # The historical provider predates the independent scheduling panel.
    # Require byte-identical prior parameters after projecting out that extension.
    from copy import deepcopy
    legacy = deepcopy(load())
    legacy.pop("placement")
    legacy["evidence"].pop("placement")
    legacy["parameter_evidence"].pop("placement")
    assert legacy["assumptions"].pop("va_retire") == {"matrix": 52, "vector": 16, "trans": 21}
    legacy["evidence"].pop("scheduling")
    legacy["parameter_evidence"].pop("assumptions.va_retire")
    assert result["frozen"]["profile"] == digest(legacy)
    observed = analyze(dict(kind="att", waves=4, op="read16"))
    assert observed["status"] == "observed" and len(observed["rows"]) == 32
    with pytest.raises(ValueError):
        analyze(dict(kind="att", assembly="s_barrier"))


def test_mixed_archive():
    from gpu_sim.validation import mixed_loops

    groups = mixed_loops(load())["panels"]
    for waves in [1, 2, 4]:
        train, holdout = [groups[f"{waves}w_{split}"] for split in ("train", "holdout")]
        assert (train["count"], holdout["count"]) == (68, 34)
        assert not {r["name"] for r in train["rows"]} & {r["name"] for r in holdout["rows"]}
        assert holdout["mean_error"] < holdout["prior_mean_error"]
        assert holdout["unconverged"] == 0
        assert holdout["unstable"] > 0 and not holdout["passed"]


def test_long_panels():
    from gpu_sim.profile import ROOT
    from gpu_sim.validation import mixed_loops
    from hw_prob.gpu_sim_prob.mixed import cases

    for name, mode in [("pressure", True), ("sync", "sync")]:
        panels = mixed_loops(load(), ROOT / f"reports/{name}-20261217.json.xz")["panels"]
        for key, r in panels.items():
            split = key.split("_")[1]
            assert [x["name"] for x in r["rows"]] == [
                pattern for pattern, s in cases(mode) if s == split
            ]
            assert r["unconverged"] == 0


def test_aligned_replay():
    from gpu_sim.validation import aligned_cuts

    odd = aligned_cuts(load())["odd"]
    a, b = odd["baseline"], odd["sensitivity"]
    assert a["count"] == b["count"] == 96
    assert a["significant"] == b["significant"] > 0
    assert b["correct"] > a["correct"]
    assert all(r["split"] == "holdout" and r["pc"] % 128 == 4 for r in a["rows"])


def test_calibration_boundary():
    from gpu_sim.profile import CALIBRATION, execution_parameters, read

    data = read(CALIBRATION / "execution.json")
    p = load()
    estimates = execution_parameters(data)
    for key, name in (
        ("vector_latency", "vgpr_latency"),
        ("vector_service", "vector_service"),
        ("trans_latency", "trans_latency"),
        ("trans_service", "trans_service"),
    ):
        assert estimates[key]["value"] == p["assumptions"][name]
        assert p["parameter_evidence"][name]["status"] == "identified"
    assert p["parameter_evidence"]["publish_delay"]["status"] == "hypothesis"
    for pattern in ("execution/max/1/16", "execution/exp/2/16"):
        with pytest.raises(ValueError, match="holdout"):
            execution_parameters(dict(data, train=[dict(pattern=pattern)]))


def test_unseen_forecast():
    from gpu_sim.audit.transfer import replay_panel
    from gpu_sim.profile import digest
    from hw_prob.gpu_sim_prob.mixed import body, cases

    keys = cases("unseen")
    assert len(keys) == 48 and all(split == "holdout" for _, split in keys)
    paths = {key: tuple(body(key)) for key, _ in keys}
    assert len(set(paths.values())) == 48
    result = replay_panel("unseen", load())
    assert result["groups"]["non_wmma"]["count"] == 144
    assert set(r["name"] for r in result["rows"]) == {
        f"{w}/{key}" for key in paths for w in (1, 2, 4)
    }
    assert result["forecasts"] == digest(
        {
            r["name"]: [
                digest(".Lwindow:\n" + "\n".join(paths[r["name"].split("/", 1)[1]])),
                r["prior"],
                r["prior_converged"],
            ]
            for r in result["rows"]
        }
    )
