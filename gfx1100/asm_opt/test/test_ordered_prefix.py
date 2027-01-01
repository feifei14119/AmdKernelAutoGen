import pytest
from asm_opt.micro import ladder
from asm_opt.test.test_ladder import LG, MODE2, UA, UB, case

STORE = "ds_store_b32 v50, v90"
R1 = "ds_load_b32 v1, v50"
R2 = "ds_load_b32 v2, v51"


def test_preserve_store_completion():
    p, loops = case(MODE2, LG, STORE, R1, R2, LG, UA, UB, "s_barrier")
    _, q, proof = next(ladder.variants(p, loops, counter="lgkm", indexed_writes=True))
    assert q.code[5].text == "s_waitcnt lgkmcnt(1)"
    assert proof["ladder"]["policy"] == "indexed-first-use-v1"
    assert q == ladder.replay(p, loops, proof)
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "lgkm", {5: 1}, {7: 0})
    with pytest.raises(ValueError, match="exposed LDS write"):
        ladder.prove(p, loops, "lgkm", {5: 3}, {6: 0}, indexed_writes=True)
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "lgkm", {5: 1}, {}, indexed_writes=True)
    assert ladder._incoming(p, "lgkm")[5] is None


@pytest.mark.parametrize("event", ["s_load_b32 s4, s[6:7], 0", "s_mov_b32 exec_lo, 0"])
def test_opaque_prefix(event):
    p, loops = case(MODE2, LG, event, STORE, R1, R2, LG, UA, UB, "s_barrier")
    assert not list(ladder.variants(p, loops, counter="lgkm", indexed_writes=True))


def test_last_write_and_join():
    p, loops = case(MODE2, LG, R1, R2, STORE, LG, UA, UB, "s_barrier")
    assert not list(ladder.variants(p, loops, counter="lgkm", indexed_writes=True))
    p, loops = case(
        MODE2,
        LG,
        "s_cbranch_scc0 .short",
        R1,
        "s_branch .join",
        ".short:",
        STORE,
        ".join:",
        R2,
        LG,
        "v_mov_b32 v80, v70",
        UB,
        "s_barrier",
    )
    with pytest.raises(ValueError, match="exposed LDS write"):
        ladder.prove(p, loops, "lgkm", {7: 2}, {8: 0}, indexed_writes=True)
    ladder.prove(p, loops, "lgkm", {7: 1}, {9: 0}, indexed_writes=True)
