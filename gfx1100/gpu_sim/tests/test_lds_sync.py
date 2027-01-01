import pytest

from gpu_sim.engine import simulate
from gpu_sim.isa import parse
from gpu_sim.profile import load

P = load()
WAIT = "s_waitcnt lgkmcnt(0)"
BAR = "s_barrier"


def events(*lines):
    result = simulate(P, parse("\n".join(lines)), detail=True, iterations=4)
    return [e for e in result["events"] if not e["iteration"] and not e["wave"]]


@pytest.mark.parametrize("op", ["load", "store"])
@pytest.mark.parametrize("width,reg", [(32, "v4"), (64, "v[4:5]"), (128, "v[4:7]")])
def test_sync_order(width, reg, op):
    args = f"{reg}, v0" if op == "load" else f"v0, {reg}"
    ds = f"ds_{op}_b{width} {args}"
    request, wait, bar, repeat = events(ds, WAIT, BAR, BAR)
    assert wait["start"] == request["done"]
    assert bar["issue"] == wait["done"] + P["assumptions"]["lds_tail"]["sync"]
    assert repeat["issue"] == bar["done"]
    request, bar, wait = events(ds, BAR, WAIT)
    assert request["reserved_until"] <= bar["issue"] < request["done"]
    assert bar["pending_at_issue"]["lgkmcnt"] == 1
    assert wait["issue"] == bar["lds_fence_until"] >= bar["done"]
    assert wait["start"] == max(request["done"], wait["issue"])


def test_partial_and_combined():
    load1 = "ds_load_b128 v[4:7], v0"
    load2 = "ds_load_b128 v[8:11], v0"
    a, b, partial, full, bar = events(load1, load2, "s_waitcnt lgkmcnt(1)", WAIT, BAR)
    assert partial["start"] == a["done"] < full["start"] == b["done"]
    assert partial["pending_at_start"]["lgkmcnt"] == 1
    assert full["pending_at_start"]["lgkmcnt"] == 0
    assert bar["issue"] == full["done"] + P["assumptions"]["lds_tail"]["sync"]
    vm = "global_load_b32 v12, v0, s[2:3]"
    for form in ("0", "vmcnt(0) & lgkmcnt(0)", "vmcnt(0) lgkmcnt(0)"):
        g, ds, wait, bar = events(vm, load1, "s_waitcnt " + form, BAR)
        assert wait["start"] == g["done"] > ds["done"]
        assert bar["issue"] == wait["done"]
    assert dict(parse("s_waitcnt 0x420")[0].wait) == {"lgkmcnt": 2, "vmcnt": 1}


def test_unrelated_counters_and_repeated_wait():
    g, ds, bar, wait, repeat = events(
        "global_load_b32 v12, v0, s[2:3]", "ds_load_b32 v1, v0", BAR,
        "s_waitcnt vmcnt(0)", WAIT,
    )
    assert bar["done"] < wait["start"] == g["done"]
    assert ds["done"] < repeat["issue"] == repeat["start"]
    store, wait, drain = events(
        "global_store_b32 v0, v12, s[2:3]", "s_waitcnt 0", "s_waitcnt_vscnt null, 0"
    )
    assert wait["start"] == wait["issue"] < store["done"] == drain["start"]
    smem, wait, bar = events("s_load_b32 s4, s[0:1], 0", WAIT, BAR)
    assert smem["done"] == wait["start"] and bar["issue"] == wait["done"]


def test_salu_and_idle_time():
    load = "ds_load_b32 v1, v0"
    first = events(load, WAIT, BAR)[-1]
    busy = events(load, WAIT, *["s_mov_b32 s30, 1"] * 8, BAR)[-1]
    assert busy["issue"] == first["issue"] + 8
    _, _, idle, bar = events(load, WAIT, "s_nop 15", BAR)
    assert bar["issue"] == idle["done"]


@pytest.mark.parametrize("operand", ["65536", "lgkmcnt(64)", "vmcnt(2) &", "lgkmcnt(1) lgkmcnt(0)"])
def test_invalid_wait(operand):
    with pytest.raises(ValueError):
        parse("s_waitcnt " + operand)


def test_rendezvous_does_not_drain_or_serialize_independent_matrix():
    reads = [f"ds_load_b128 v[{64+i*4}:{67+i*4}], v0" for i in range(11)]
    matrix = "v_wmma_f32_16x16x16_f16 v[24:31], v[8:15], v[16:23], v[24:31]"
    last, bar, compute, wait = events(*reads, BAR, matrix, WAIT)[-4:]
    assert bar["done"] == compute["issue"] < last["done"]
    assert compute["start"] < bar["lds_fence_until"] == wait["issue"]
    assert wait["start"] >= last["done"]
    assert bar["pending_at_issue"]["lgkmcnt"] > 1
    _, bar, noop = events(*reads, BAR, "s_waitcnt lgkmcnt(15)")[-3:]
    assert noop["issue"] == noop["start"] == bar["done"]


def test_barrier_allows_lds_enqueue_while_shared_port_is_busy():
    stores = ["ds_store_b128 v0, v[4:7]"] * 10
    last, bar, read, wait = events(*stores, BAR, "ds_load_b128 v[8:11], v0", WAIT)[-4:]
    assert bar["done"] == read["issue"] < bar["lds_fence_until"]
    assert read["start"] >= last["reserved_until"]
    assert wait["start"] >= max(last["done"], read["done"])


def test_partial_wake_does_not_hold_compute():
    loads = [f"ds_load_b128 v[{64+i*4}:{67+i*4}], v0" for i in range(7)]
    matrix = "v_wmma_f32_16x16x16_f16 v[24:31], v[8:15], v[16:23], v[24:31]"
    part, bar, compute, wait = events(*loads, "s_waitcnt lgkmcnt(3)", BAR, matrix, WAIT)[-4:]
    assert part["pending_at_start"]["lgkmcnt"] == 3
    assert bar["issue"] == part["done"]
    assert compute["issue"] == bar["done"] < bar["lds_fence_until"]
    assert wait["issue"] >= bar["lds_fence_until"]


def test_lds_archives():
    from gpu_sim.audit import lds_sync as audit
    from hw_prob.gpu_sim_prob import lds_sync

    seen = set()
    for path, names in (
        (audit.ARCHIVE, lds_sync.ORIGINAL),
        (audit.CONFIRM, lds_sync.CONFIRM),
        (audit.VERIFY, lds_sync.VERIFY),
        (audit.RECHECK, lds_sync.RECHECK),
        (audit.BLIND, lds_sync.BLIND),
    ):
        report = audit.replay(P, path, names)
        assert len(report["panels"]) == len(names)
        for panel in report["panels"].values():
            assert panel["tolerance"] == 0.05
            assert panel["passed"] == (panel["accepted"] == panel["count"])
            if report["matches_frozen"]:
                assert panel["frozen_accepted"] == panel["accepted"]
            for row in panel["rows"]:
                assert row["name"] not in seen
                seen.add(row["name"])
                if path != audit.ARCHIVE:
                    assert row["att_gap_ticks"] and row["pc"] >= 0
    assert len(seen) == 1690
