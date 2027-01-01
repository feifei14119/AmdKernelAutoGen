import json
import pytest
from . import clock_pair as cp

BASE = cp.op.SOURCE.parent / "baseline/clock_pair"


def test_raw_pair():
    m = json.loads((BASE / "manifest.json").read_text())
    assert cp.sha(BASE / "clock_pair.json") == m["files"]["clock_pair.json"]
    panel = json.loads((BASE / "clock_pair.json").read_text())
    assert len(cp.replay(BASE, panel)) == 6
    for i, r in enumerate(panel["runs"]):
        assert r == json.loads((BASE / f"state{i}.json").read_text())


@pytest.mark.parametrize("field", ["state", "pci", "requested_mhz", "raw_sha256", "mode"])
def test_reject_corruption(field):
    panel = json.loads((BASE / "clock_pair.json").read_text())
    r = panel["runs"][0]
    if field in ("state", "mode"):
        r["released"][field] = 1
    elif field == "pci":
        panel["pci"] = "0000:01:01.0"
    else:
        r[field] = None
    with pytest.raises(ValueError):
        cp.replay(BASE, panel)
