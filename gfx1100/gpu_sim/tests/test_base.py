import pytest
from gpu_sim.bounds import bank_factor, dag, pure
from gpu_sim.profile import (
    DEFAULT,
    RECORD,
    WMMA,
    compile_profile,
    delta,
    load,
    peak,
    read,
    residency,
    save,
)


def test_import(tmp_path):
    data = read(RECORD)
    assert compile_profile(data) == read(DEFAULT)
    del data["captures"]["issue_trace"]
    with pytest.raises(ValueError, match="issue_trace"):
        compile_profile(data)
    p = read(DEFAULT)
    p["device"]["wave"] = 64
    save(tmp_path / "bad", p)
    with pytest.raises(ValueError):
        load(tmp_path / "bad")
    with pytest.raises(FileExistsError):
        save(tmp_path / "bad", p)
    assert delta(2**20 - 3, 4, 1) == 7
    with pytest.raises(ValueError):
        delta(0, 2, 420)


def test_residency():
    p = load()
    rows = read(RECORD)["captures"]["lds_residency"]["samples"]["rows"]
    for r in rows:
        assert residency(p, r["waves"], r["vgpr"], lds=r["bytes"])["capacity"] == peak(r)
    v = residency(p, 4, 248, 32, 49152)
    assert v["capacity"] == 2 and v["waves_on_busiest_wgp"] == [1] * 4
    assert residency(p, 4, 248, 32, 24576, grid=240)["capacity"] == 5
    assert residency(p, 4, 248, 32, 0, 24576, partitions=2)["capacity"] == 4
    with pytest.raises(ValueError):
        residency(p, 4, 248, lds=65536, dynamic=4)


def test_graph():
    nodes = [dict(id="A", cycles=80), dict(id="B", cycles=40), dict(id="C", after=["B"], cycles=60)]
    assert dag(nodes)["lower_bound"] == 100
    nodes[0]["work"] = {"x": 80}
    nodes[1]["work"] = {"x": 40}
    assert dag(nodes)["lower_bound"] == 120
    nodes[1]["after"] = ["C"]
    with pytest.raises(ValueError):
        dag(nodes)


def test_service():
    p = load()
    assert 102 < pure(p, WMMA, 12) < 105
    assert bank_factor(p, [0] * 32, 4) == 1
    assert bank_factor(p, [0] * 32, 4, True) == 32
    assert bank_factor(p, [128 * i for i in range(32)], 16) == 8
