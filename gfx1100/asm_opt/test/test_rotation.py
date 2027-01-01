"""General read-only dead slots, checked with non-matrix instructions."""

from copy import deepcopy

import pytest

from asm_opt.analysis import cfg, liveness
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import bridge, generations, rotation

VM = "global_load_b32 v10, v1, s[2:3]"
DS = "ds_load_b32 v5, v0"
WAIT_VM = "s_waitcnt vmcnt(0)"
WAIT_DS = "s_waitcnt lgkmcnt(0)"
READ = "v_mov_b32 v7, v10"
WORK = "v_mov_b32 v8, v5"
USE = "v_mul_f32 v6, v5, v9"


def make(body):
    p = parse("\n".join([MODE2, *body, "s_endpgm", ".amdhsa_next_free_vgpr 12"]))
    loops = [dict(positions=list(range(1, len(p.code)-1)))]
    return p, loops


def setup():
    return [VM, WAIT_VM, READ, DRAIN, WORK, DRAIN, DS, WAIT_DS, USE, DRAIN, VM, WAIT_VM]


def proof(p, loops, runs):
    _, spans = generations.ranges(p, loops, None, [], include_fences=True)
    return rotation.prove(p, loops, spans, runs)


def test_first_use_and_return_in_same_step():
    p, loops = make(setup())
    tag, q, info = next(bridge.variants(p, loops, rotation=True))
    assert tag.endswith("_rotate_local")
    runs = info["allocation"]["batch"]
    assert runs == [dict(lo=5, width=1, target=10, sites=[7,9])]
    base, change = proof(p, loops, runs)
    assert change == info["allocation"]
    assert liveness(p.code,cfg(p)[0])[0] == liveness(base.code,cfg(base)[0])[0]
    assert "ds_load_b32 v10, v0" in q.source
    assert "v_mul_f32 v6, v10, v9" in q.source
    assert "v_mov_b32 v7, v10" in q.source
    assert not list(bridge.variants(p, loops, rotation=True, fixed_only=True))
    assert not list(bridge.variants(p, loops, rotation=True, allowed={1,2,3,4,5,6,7,9,10,11,12}))
    assert not list(bridge.variants(p, loops, rotation=True, scopes=[list(range(1,8)),list(range(8,13))]))
    for key, value in [("sites",[7]),("width",2),("target",1),("target",5)]:
        bad = deepcopy(runs)
        bad[0][key] = value
        with pytest.raises(ValueError):
            proof(p, loops, bad)


@pytest.mark.parametrize("prefix", [
    [READ, DRAIN],  # hardware live-in
    ["s_mov_b32 exec_lo, 0"],
    ["v_mov_b32 v10, v0", DRAIN],
    ["ds_load_b32 v4, v10", WAIT_DS],  # address
    ["ds_store_b32 v0, v10", WAIT_DS],
    ["v_readfirstlane_b32 s5, v10", DRAIN],
    ["v_readlane_b32 s5, v8, 0"],
])
def test_no_permission_from_a_later_assignment(prefix):
    p, loops = make(prefix + setup())
    assert not list(bridge.variants(p, loops, rotation=True))


def test_backedge_and_alternate_exit_see_old_value():
    for body in [
        setup()[:2] + [".body:"] + setup()[2:10] + ["s_cbranch_scc0 .body"],
        setup()[:10] + ["s_cbranch_scc1 .skip", VM, WAIT_VM, ".skip:", READ, DRAIN],
    ]:
        p, loops = make(body)
        assert not list(bridge.variants(p, loops, rotation=True))
        with pytest.raises(ValueError):
            proof(p, loops, [dict(lo=5, width=1, target=10, sites=[7,9])])


@pytest.mark.parametrize("first,second,wait,use", [
    (VM,DS,WAIT_DS,WAIT_VM), ("ds_load_b32 v10, v0", "global_load_b32 v5, v1, s[2:3]", WAIT_VM,WAIT_DS),
])
def test_dead_result_still_pending_across_counters(first,second,wait,use):
    # The first load is dead in SSA, but a later unguarded WAW is not safe.
    p, loops = make([first, WORK, DRAIN, second, wait, USE, DRAIN, use, first, use, READ, DRAIN])
    with pytest.raises(ValueError, match="pending transfer return"):
        proof(p, loops, [dict(lo=5, width=1, target=10, sites=[4,6])])
    assert not list(bridge.variants(p, loops, rotation=True))


def test_incomplete_new_definition_and_masked_use():
    p, loops = make(setup()[:7] + ["s_waitcnt lgkmcnt(63)"] + setup()[8:])
    with pytest.raises(ValueError, match="pending transfer return"):
        proof(p, loops, [dict(lo=5, width=1, target=10, sites=[7,9])])
    # A physical return must never overwrite a read without an intervening drain.
    bad = setup()[:3] + [DS,WAIT_DS,USE,DRAIN,VM,WAIT_VM]
    p, loops = make(bad)
    with pytest.raises(ValueError, match="needs depctr"):
        proof(p, loops, [dict(lo=5, width=1, target=10, sites=[4,6])])


def test_full_width_and_released_slot_rotation():
    # New input 1 occupies a released donor and input 2 takes its former slot.
    body = [VM, WAIT_VM, READ, DRAIN, "ds_load_b32 v5, v0", WAIT_DS, WORK,
            DRAIN, "v_mov_b32 v3, v11", DRAIN, DS, "ds_load_b32 v11, v0", WAIT_DS,
            "v_add_f32 v6, v5, v11", DRAIN, VM, WAIT_VM]
    p, loops = make(body)
    runs = [dict(lo=5, width=1, target=10, sites=[11,14]),
            dict(lo=11, width=1, target=5, sites=[12,14])]
    base, _ = proof(p, loops, runs)
    assert base.code[14].text == "v_add_f32 v6, v10, v5"
    with pytest.raises(ValueError):
        proof(p, loops, [dict(runs[0]), dict(runs[1], target=10)])
    p, loops = make([VM, WAIT_VM, READ, DRAIN, WORK, DRAIN, "ds_load_b64 v[4:5], v0",
                     WAIT_DS, "v_add_f32 v6, v4, v5", DRAIN])
    with pytest.raises(ValueError):
        proof(p, loops, [dict(lo=5, width=1, target=10, sites=[7,9])])


def test_prior_writes_are_not_enough_to_release_the_slot():
    # Hidden VM / DS waits, unrelated or duplicated wait fields cannot be
    # used as a finite proof of completion.
    for bad in ["s_waitcnt vmcnt(0)", "s_waitcnt lgkmcnt(1) lgkmcnt(0)"]:
        rows = setup()
        rows[7] = bad
        p, loops = make(rows)
        assert not list(bridge.variants(p, loops, rotation=True))
