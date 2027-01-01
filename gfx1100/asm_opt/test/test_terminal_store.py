"""Independent checks for terminal graphs. No operator-specific setup."""
from dataclasses import replace
import json

import pytest

from asm_opt.core import digest
from asm_opt.frontend import parse
from asm_opt import terminal_store as terminal
from gpu_sim.depctr import DRAIN, MODE2


VS = "s_waitcnt_vscnt null, 0"
LG = "s_waitcnt lgkmcnt(0)"


def source(n=5, width=32, addr=3, local=True):
    init = [f"v_mov_b32 v{i}, 0" for i in range(90, 98)]
    lines = [MODE2, *init, "s_waitcnt vmcnt(0) lgkmcnt(0)", DRAIN]
    for i in range(n):
        base = 20+4*i
        payload = f"v{base}" if width == 32 else f"v[{base}:{base+width//32-1}]"
        if local:
            lines.extend((f"ds_store_b{width} v10, {payload}", LG,
                          f"ds_load_b{width} {payload}, v11", LG))
        lines.extend((f"v_add_nc_u32 v{addr}, s18, v{addr}", DRAIN,
                      f"global_store_b{width} v{addr}, {payload}, s[4:5]", VS))
    return "\n".join([*lines, "s_endpgm", ""])


def region(s):
    return terminal.region(s, ["v91"], exclusive_output=True)


@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("width,addr,waves", [(32, 1, 1), (64, 14, 3), (128, 9, 8)])
def test_advance_local_reuse_and_preserve_addresses(local, width, addr, waves):
    s = source(local=local, width=width, addr=addr)
    r = region(s)
    preschedule = terminal.pre_schedule(r)
    jobs, report = terminal.explore(r, preschedule, waves=waves, limit=2)
    assert jobs[0] == preschedule and len(jobs) == 2
    assert report["pruned"] > 0 and report["generated"] == report["pruned"]+2
    assert report["serial_cycles"] > 0 and report["waves"] == waves
    assert digest(jobs[0][0].encode()) == report["preschedule_sha256"]
    assert len(set(t["candidate_sha256"] for t in report["trials"])) == report["generated"]
    for text, proof in jobs:
        assert terminal.replay(s, json.loads(json.dumps(proof)), exclusive_output=True) == text
        assert proof["drains"] < s.count(VS)
        vals, busy, addresses = {f"v{addr}": 123}, set(), []
        for x in parse(text).code:
            assert not busy.intersection(x.writes)
            if x.text == VS:
                busy.clear()
            if x.op == "v_add_nc_u32":
                vals[x.writes[0]] = vals[x.text.split()[-1]]+16
            if x.memory == "global:W":
                addresses.append(vals[x.text.split()[1].strip(",")])
                busy.update(x.reads)
        assert addresses == [123 + 16*i for i in range(1, 6)] and not busy
        assert all(v != "v91" for _, _, v in proof["renamed"])
    if local:
        memory = [x.memory for x in parse(jobs[0][0]).code if x.memory]
        assert any(memory[i:i+2] == ["ds:R", "ds:W"] for i in range(len(memory)-1))


def test_replay_rejects_forged_operands_and_order():
    s = source()
    r = region(s)
    _, proof = terminal.pre_schedule(r)
    for field, value in (("depth", 0), ("renamed", []), ("order_sha256", "forged")):
        with pytest.raises(ValueError):
            terminal.replay(s, dict(proof, **{field: value}), exclusive_output=True)
    # Manufacture a structurally valid but semantically different DAG.
    for old, new in (("v10", "v12"), ("v20", "v21"), ("s18", "s19"), ("v11", "v13")):
        damaged = replace(r, body=[line.replace(old, new) for line in r.body])
        with pytest.raises(ValueError, match="reaching definition"):
            terminal.candidate(r, 2, 1, 1, dag=terminal.graph(damaged, 2))


def test_local_store_alias_and_counter_credits():
    s = source().replace("ds_store_b32 v10, v20", f"ds_store_b32 v10, v21\n{LG}\nds_store_b32 v10, v20")
    r = replace(region(s), credits={"vscnt": 2, "lgkmcnt": 1})
    text, _ = terminal.pre_schedule(r)
    pending = stores = 0
    for x in parse(text).code:
        if x.memory == "global:W":
            stores += 1
        if x.memory.startswith("ds:"):
            pending += 1
        if x.text == LG:
            pending = 0
        if x.text == VS:
            stores = 0
        assert stores <= 2 and pending <= 1
    assert not pending and not stores


@pytest.mark.parametrize("unsupported", [
    "s_barrier", "s_waitcnt lgkmcnt(1)", "v_swap_b32 v2, v3", "s_mov_b64 s[2:3], s[8:9]",
    "v_add_co_u32 v8, vcc_lo, v2, v3", "ds_store_b32 v10, v20 gds",
    "s_mov_b32 exec_lo, 0", "global_load_b32 v1, v2, s[4:5]", ".p2align 8",
])
def test_opaque_or_unproved_inputs_fail_closed(unsupported):
    with pytest.raises(ValueError):
        region(source().replace(VS, VS + "\n" + unsupported, 1))
    with pytest.raises(ValueError):
        terminal.region(source(), [], exclusive_output=False)


def test_scalar_xor_carries_status_through_terminal_graph():
    from gpu_sim.isa import parse as decode
    s = source().replace("v_add_nc_u32", "s_xor_b32 s18, s19, 1\nv_add_nc_u32")
    r = region(s)
    code, parents, _ = terminal.graph(r, 2)
    x = next(item for item in code if item.op == "s_xor_b32")
    expected, = decode(x.text)
    assert x.writes == expected.write == ("s18", "scc")
    assert x.reads == expected.read
    assert x.id in parents[x.id+1]
    terminal.pre_schedule(r)


def test_preserve_independent_ds_pair_and_next_fence():
    # Insert a separate publication immediately before the prior stripe's read.
    s = source(width=128).replace("ds_load_b128 v[20:23], v11",
        "ds_store_b128 v10, v[44:47] offset:1024\nds_load_b128 v[20:23], v11")
    text, proof = terminal.pre_schedule(region(s))
    pair = text.split("offset:1024", 1)[1].split("ds_load_b128 v[20:23]", 1)[0]
    assert LG not in pair
    assert LG in text.split("ds_load_b128 v[20:23]", 1)[1].split("ds_store_b128", 1)[0]
    assert terminal.replay(s, proof, exclusive_output=True) == text
