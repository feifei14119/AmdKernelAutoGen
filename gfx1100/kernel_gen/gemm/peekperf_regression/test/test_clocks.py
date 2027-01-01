"""Offline tests for same-dispatch counters and the recorded holdouts."""

import json
from pathlib import Path
from hw_prob.wmma_issue.wmma_issue.selfstudy import paths
from copy import deepcopy

import pytest

from peekperf_regression.clock_study import clock_model as m
from peekperf_regression.clock_study.clock_probe import FIXTURE, FP, instrument


@pytest.fixture(scope="module")
def evidence():
    return m.replay()


def test_replay(evidence):
    got = m.derive(evidence)
    got["evidence_sha256"] = m.EVIDENCE_SHA
    assert json.loads(json.dumps(got)) == json.loads(
        (Path(paths.BUNDLED) / "clock_model_v1.json").read_text()
    )
    assert len(got["matrix"]) == 12
    assert len(evidence["rows"]) == 60
    assert got["matrix"][FP] == {"shader_cycles": 34, "att_ticks": 17}
    assert got["matrix"][FP + "__c0"] == {"shader_cycles": 33, "att_ticks": 16}
    assert got["matrix"]["wmma_i32_16x16x16_iu4"] == {"shader_cycles": 18, "att_ticks": 18}
    assert got["gemm"]["shader_cycles_per_tile"] == 766.75


def test_shape_and_clock_wrap():
    assert m.delta(5, 2**20 - 3) == 8
    with pytest.raises(ValueError):
        m.stats([{"waves": [], "khz": 100000}], "gemm")
    src = FIXTURE.read_text()

    def loop(s):
        return s.split(".Lquad129:\n")[1].split(".Ldone129:\n")[0]

    assert loop(instrument(src, "light", 20)) == loop(src)
    assert loop(instrument(src, "gemm", 20)).endswith(loop(src))


def test_reject_holdout(evidence):
    group = m.observations(evidence)[FP, 0]
    group[32]["period"] = [999] * 4
    with pytest.raises(ValueError, match="holdout"):
        m.calibrate(group)


def test_missing_wave_and_wrong_att(evidence):
    row = deepcopy(evidence["rows"][FP + "-0-64"])
    row["captures"][0]["traces"].pop()
    with pytest.raises(ValueError, match="incomplete"):
        m.summarize(row, FP, 64)
    item = deepcopy(evidence["rows"][FP + "-0-16"])
    for trace in item["captures"][0]["traces"]:
        trace["wmma"] = list(range(80))
    bad = dict(evidence, rows={**evidence["rows"], FP + "-0-16": item})
    with pytest.raises(ValueError, match="ATT tail mismatch"):
        m.derive(bad)


def test_explicit_units():
    from hw_prob.wmma_issue.wmma_issue.selfstudy.throughput import predict, predict_shader

    assert predict(m.FP, 0) == 17
    assert predict_shader(m.FP) == 34
    assert predict_shader(m.FP + "__c0") == 33
    assert predict_shader("wmma_i32_16x16x16_iu4") == 18
    assert predict_shader(m.FP, 3) == 38
    assert predict(m.FP, 3) == 21
    for kwargs in [{"threads": 32}, {"grid": 96}, {"wave_size": 64}, {"valu_count": 5}]:
        with pytest.raises(ValueError):
            predict_shader(m.FP, **kwargs)
    with pytest.raises(ValueError):
        predict_shader(m.FP + "__c0", 1)


def test_lds_replay_and_ranking():
    raw = m.replay(m.LDS_EVIDENCE)
    got = m.derive_lds(raw)
    got["evidence_sha256"] = m.LDS_EVIDENCE_SHA
    assert json.loads(json.dumps(got)) == json.loads(
        (m.EVIDENCE.parent / "lds_clock_model_v1.json").read_text()
    )
    assert len(raw["rows"]) == 57
    assert sum(w["identified"] for w in got["windows"].values()) == 18
    shape = {"grid": 48, "threads": 128, "wave_size": 32, "lds_bytes": 49152}
    assert m.lds_window("matrix", **shape) == 306
    assert m.lds_window("cluster", **shape) == 342
    assert m.lds_window("split6_1", **shape) == 367

    def gap(name):
        return m.median(t["att_gap"] for t in got["windows"][name]["points"][48]["traces"])

    assert gap("split6_1") < gap("cluster")
    for name in ("empty", "unknown"):
        with pytest.raises(ValueError):
            m.lds_window(name, **shape)
    with pytest.raises(ValueError):
        m.lds_window("cluster", **dict(shape, threads=32))
    raw["rows"]["lds_matrix-0-32"]["captures"][0]["traces"][1]["iterations"].pop()
    with pytest.raises(ValueError, match="trip count"):
        m.derive_lds(raw)
