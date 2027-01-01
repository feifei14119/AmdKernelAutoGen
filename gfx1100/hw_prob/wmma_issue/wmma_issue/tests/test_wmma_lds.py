"""No ROCm needed. Reuse the immutable ATT archive rather than picking toolchain defaults."""
import gzip
import json
from pathlib import Path

import pytest

from selfstudy import wmma_lds as probe

ROOT = Path(probe.paths.BUNDLED)


def test_controlled_grid_and_registers():
    patterns = dict(probe.patterns())
    assert len(set(patterns.values())) == len(patterns) == 19
    for i in range(1, 10):
        assert patterns[f"split6_{i}"] == "D"*6 + "M"*i + "D"*6 + "M"*(9-i)
    assert patterns["split4_3"] == "DDDDMMM"*3
    reference = list(probe.body(patterns["cluster"]))
    assert reference[0] == "ds_load_b128 v[80:83], v15 offset:12288"
    assert reference[11] == "ds_load_b128 v[124:127], v20 offset:12800"
    assert reference[12] == probe.WM + " v[176:183], v[128:135], v[152:159], v[176:183]"
    assert reference[20] == probe.WM + " v[240:247], v[144:151], v[168:175], v[240:247]"
    for order in patterns.values():
        if "D" in order and "M" in order:
            lines = list(probe.body(order))
            assert [s for s in lines if s.startswith("ds_")] == reference[:12]
            assert [s for s in lines if s.startswith(probe.WM)] == reference[12:21]
            assert lines[-2:] == [probe.WAIT, probe.MARK]
    for t in probe.THREADS:
        assert all("s_barrier" in c.setup and not c.fence for c in probe.cases(t))


def test_replay_and_query():
    data = probe.report(ROOT / probe.RAW)
    assert data == json.loads((ROOT / probe.REPORT).read_text())
    assert len(data["cases"]) == 38
    for row in data["cases"]:
        assert probe.lookup(data, row["order"], row["threads"]) == row
        assert row["iterations"] == 52
        assert len(row["wmma_gaps"]) == max(row["order"].count("M") - 1, 0)
        assert len(row["ds_gaps"]) == max(row["order"].count("D") - 1, 0)
        assert (row["last_ds_to_marker"] is None) == ("D" not in row["order"])
    assert probe.lookup(data, "M"*9 + "D"*12, 128) is None
    assert probe.lookup(data, "D"*12 + "M"*9, 64) is None
    with pytest.raises(ValueError):
        probe.lookup(dict(data, unit="us"), "", 128)


def test_incomplete_trace_rejected():
    with gzip.open(ROOT / probe.RAW, "rt") as f:
        r = json.load(f)["captures"][0]["cases"]["cluster"]
    r["iterations"][0]["issues"].pop()
    with pytest.raises(ValueError, match="timestamps"):
        probe.validate(r, "D"*12 + "M"*9, 32)


def test_pairwise_gaps_before_median():
    # median(marker) - median(D) = 10 but median(marker - D) = 11
    rows = [[0, 1, 2, 20], [0, 10, 11, 12], [0, 11, 12, 22]]
    records = [{"iterations": [{"issues": row, "start": i*30} for i, row in enumerate(rows)]}]
    s = probe.summarize("MD", records)
    assert s["last_ds_to_marker"]["median"] == 11
    assert s["iteration_interval"]["median"] == 30
