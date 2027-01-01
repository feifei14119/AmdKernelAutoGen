"""The product VM queue must never rely on a particular launch K."""

from types import SimpleNamespace

import pytest
from S3_asm.product_isa import Requests
from S3_asm.product_queue import inherited_suffixes, verify_queue
from asm_opt.depctr import MODE2


def load(name, t):
    return {"op": "global_load", "id": [name, t, 0], "fragment": 0}


def wait(name, t):
    return {"op": "wait_vmem", "after": [[name, t, 0]]}


def model(prime, steps, period=1):
    return SimpleNamespace(
        prime=prime,
        steps=steps,
        period=period,
        batch=len(steps),
        core=[row for step in steps for row in step],
        rings={},
    )


def test_transient_and_coalesced_consumers():
    # A's first wait would permit 8. B is another inherited consumer,
    # with no new local producer in between, so it must constrain that
    # same physical immediate. Prime order differs from the steady order.
    prime = [load("A", 0), load("A", 1), load("B", 0), load("A", 2), load("B", 1)]
    step = [load("B", 2), wait("A", 0), wait("B", 0), load("A", 3)]
    r = model(prime, [step], period=3)
    assert inherited_suffixes(r) == [4, 4, 6]
    vm = Requests(4)
    vm.add(["B", 2, 0], 2)
    assert vm.wait(step[1]) == ["s_waitcnt vmcnt(6)"]
    assert vm.wait(step[2]) == []
    assert vm.wait(wait("B", 2)) == ["s_waitcnt vmcnt(0)"]


def test_multiphase_and_fallbacks():
    prime = [load("X", 0), load("X", 1), load("X", 2)]
    r = model(
        prime, [[wait("X", 0), load("X", 3)], [load("X", 4), wait("X", 1)]], period=4
    )
    assert inherited_suffixes(r) == [4] * 4
    r.rings = {"X": {}}
    r.rows = {"X": 3}
    r.chunks = 32
    r.threads = 128
    assert inherited_suffixes(r) == [0] * 4
    r.rows["X"] = 4
    assert inherited_suffixes(r) == [4] * 4
    r.core[0]["max_outstanding"] = 0
    assert inherited_suffixes(r) == [0] * 4
    del r.core[0]["max_outstanding"]
    r.core[0]["after"].append(["missing", 0, 0])
    assert inherited_suffixes(r) == [0] * 4


def test_no_wait_sentinel_and_forced_drain():
    for count in (62, 63, 64, 127):
        vm = Requests()
        vm.add(["first", 0, 0], 2)
        vm.add(["young", 0, 0], count)
        assert vm.wait(wait("first", 0)) == ["s_waitcnt vmcnt(62)"]
        assert vm.wait(wait("young", 0)) == ["s_waitcnt vmcnt(0)"]
    vm = Requests(9)
    assert vm.wait(wait("old", 0)) == ["s_waitcnt vmcnt(9)"]
    assert vm.wait(dict(wait("old", 0), max_outstanding=0)) == ["s_waitcnt vmcnt(0)"]


A = "global_load_b32 v1, v5, s[2:3]"
B = "global_load_b64 v[2:3], v[6:7], off"
USE = "ds_store_b32 v8, v1"
PART = "s_waitcnt vmcnt(1)"
FULL = "s_waitcnt vmcnt(0)"
DRAIN = "s_waitcnt vmcnt(0) lgkmcnt(0)"
LG = "s_waitcnt lgkmcnt(0)"


def source(*ops):
    return "\n".join([MODE2, *ops, ".Lconsume:", DRAIN, "s_endpgm"])


def test_publication_and_short_exit():
    s = source(
        A,
        "s_cbranch_scc1 .tail",
        B,
        PART,
        USE,
        LG,
        "s_barrier",
        FULL,
        "s_branch .Lconsume",
        ".tail:",
        FULL,
        USE,
    )
    verify_queue(s)
    with pytest.raises(ValueError):
        verify_queue(s.replace(LG + "\ns_barrier", "s_barrier"))
    with pytest.raises(ValueError):
        verify_queue(s.replace(".tail:\n" + FULL, ".tail:\n" + PART))


def test_backedge_exposes_overwrite_only_on_second_pass():
    s = source(A, ".body:", B, PART, USE, LG, "s_barrier", FULL, "s_cbranch_scc1 .body")
    verify_queue(s)
    with pytest.raises(ValueError):
        verify_queue(s.replace(FULL + "\ns_cbranch", PART + "\ns_cbranch"))


@pytest.mark.parametrize(
    "op",
    [
        "s_mov_b32 exec_lo, 0",
        "s_and_saveexec_b32 s4, s8",
        "s_cselect_b32 exec_lo, -1, 0",
        "v_cmpx_eq_f32 vcc_lo, v7, v8",
        "ds_load_b32 v2, v9",
        "ds_store_b32 v9, v3",
        "v_mov_b32 v7, 0",
        "v_mov_b32 v3, 0",
        "flat_load_b32 v9, v[5:6]",
        "image_sample v10, v11, s[8:15], s[16:19]",
        "global_load_b32 v20, v21, s[6:7] glc",
        "global_load_b32 v20, v21, s[6:7] lds",
        "global_store_b32 v9, v10, s[2:3]",
        "s_clause 1\nglobal_load_b32 v21, v5, s[0:1]\nglobal_load_b32 v22, v5, s[0:1]",
    ],
)
def test_reject_mixed_or_unproven_effects(op):
    with pytest.raises(ValueError):
        verify_queue(source(A, B, PART, op, FULL))
