import pytest
from gpu_sim.audit.isolation import audit, inventory, structure
from gpu_sim.audit.diversity import replay
from gpu_sim.profile import load


def test_register_rename_and_fanout():
    a = ["v_add_f32 v4,v5,v6", "v_mul_f32 v7,v4,v6"]
    b = ["v_add_f32 v14,v15,v16", "v_mul_f32 v17,v14,v16"]
    assert structure(a) == structure(b * 2)
    assert structure(a)[0] != structure([a[0], "v_mul_f32 v7,v8,v6"])[0]


def test_control_scope():
    rows = inventory()
    stats = audit(rows)
    assert stats["overlap"]["body"]["overlap"] > 0
    assert stats["overlap"]["graph"]["overlap"] >= stats["overlap"]["body"]["overlap"]
    with pytest.raises(ValueError, match="same configuration"):
        audit(rows + [dict(rows[0], split="holdout")])


def test_equal_work_archive():
    report = replay(load())
    assert report["count"] == 108 and report["usage"] == "regression_only"
    assert all(r["prior"] > 0 and r["observed"] > 0 for r in report["rows"])
