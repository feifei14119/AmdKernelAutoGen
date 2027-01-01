"""The operator replays actual borrowed destinations, independent of family text."""

from copy import deepcopy
import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import bridge
from asm_opt_plugin.generations import replay


@pytest.mark.parametrize("fifo", [True, False])
def test_replay_rotation(fifo):
    p = parse("\n".join([
        MODE2, "global_load_b32 v10, v1, s[2:3]", "s_waitcnt vmcnt(0)",
        "v_mov_b32 v7, v10", DRAIN, "v_mov_b32 v8, v5", DRAIN,
        "ds_load_b32 v5, v0", "s_waitcnt lgkmcnt(0)", "v_mul_f32 v6, v5, v9", DRAIN,
        "global_load_b32 v10, v1, s[2:3]", "s_waitcnt vmcnt(0)", "s_endpgm",
        ".amdhsa_next_free_vgpr 12",
    ]))
    region = list(range(1,13))
    loops = [dict(positions=region)]
    _, child, proof = next(bridge.variants(p, loops, rotation=True, fifo=fifo))
    allowed = set(region)
    replay(p, child, proof, (), allowed, [region], loops=loops)
    for attr in ("bridge", "arithmetic"):
        bad = deepcopy(proof)
        del bad["depctr"][attr]
        with pytest.raises(ValueError):
            replay(p, child, bad, (), allowed, [region], loops=loops)
    with pytest.raises(ValueError):
        replay(p, child, proof, (), allowed, [region])
    with pytest.raises(ValueError):
        replay(p, child, proof, (), allowed, [region], loops=[
            dict(positions=region[:8]), dict(positions=region[8:])
        ])
    with pytest.raises(ValueError, match="operator edge"):
        replay(p, child, proof, [Edge(3,4,"Semantic","ordered")], allowed,[region],loops=loops)
