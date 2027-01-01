import pytest
import json
from gpu_sim.engine import simulate
from gpu_sim.isa import metadata, parse
from gpu_sim.memory import Hierarchy
from gpu_sim.profile import ROOT, load

P = load()
SPEC = json.loads((ROOT / "examples/core.json").read_text())
SRC = (ROOT / "examples" / SPEC["file"]).read_text()
M = "v_wmma_f32_16x16x16_f16 v[80:87], v[16:23], v[24:31], v[80:87]"


def run(src, **kw):
    return simulate(P, parse(src), iterations=8, detail=True, **kw)


def test_real():
    code = parse(SRC, SPEC["entry"], SPEC["branches"])
    assert sum(x.unit == "matrix" for x in code) == 72
    assert sum(x.unit == "lds_write" for x in code) == 24
    assert metadata(SRC) == dict(vgpr=248, sgpr=32, lds=49152)
    r = simulate(P, code, steps=4)
    assert r["period"] >= 612 and r["converged"]
    with pytest.raises(ValueError):
        parse("v_unknown v0, v1")
    with pytest.raises(ValueError):
        parse("s_cbranch_scc1 missing")
    with pytest.raises(ValueError):
        parse("s_waitcnt depctr(0)")


def test_alu_clock():
    for waves in [1, 4, 8, 12]:
        r = run((M + "\n") * 16, waves=waves)
        assert r["period"] == 34 * 16 * max(1, waves // 4)
    events = run(M + "\nv_add_f32 v8, v80, v1", waves=1)["events"]
    assert events[1]["start"] >= events[0]["done"]


def test_wait_and_barrier():
    src = """global_load_b128 v[4:7], v0, s[2:3]
global_load_b128 v[8:11], v0, s[2:3]
s_waitcnt vmcnt(1)
s_waitcnt vmcnt(0)
s_barrier
v_add_f32 v1, v5, v6"""
    r = run(src, waves=4, groups=2)
    ev = [x for x in r["events"] if not x["iteration"]]
    a, b, c, d, bar, final = [x for x in ev if x["wave"] == 0]
    assert c["issue"] < a["done"] <= c["start"] < b["done"] <= d["start"]
    assert c["done"] <= d["issue"] and d["done"] <= bar["issue"]
    assert c["reserved_until"] < c["start"] and c["service_reason"] == "vmcnt"
    assert final["issue"] >= max(x["issue"] for x in ev if x["wave"] < 4 and x["index"] == 4) + 15
    assert bar["issue"] >= d["issue"] and final["issue"] >= bar["done"] > bar["issue"]


def test_banks_and_cache():
    code = "ds_load_b32 v2, v1\ns_waitcnt lgkmcnt(0)"
    assert run(code, addresses={"0": [128 * i for i in range(32)]})["period"] > run(code)["period"]
    a = Hierarchy(P, "auto")
    addr = list(range(0, 128, 4))
    assert a.request(addr, 4, 0, 0) == ("DRAM", 1)
    assert a.request(addr, 4, 0, 1)[0] == "DRAM"
    assert a.request(addr, 4, 0, 1000)[0] == "GL0"
    assert a.request(addr, 4, 3, 1001)[0] == "GL1"
    with pytest.raises(ValueError):
        a.request(None, 4, 0, 1000)


def test_vgpr_and_partial_writes():
    a = run("".join(f"v_fma_f32 v{32 + i % 8}, v0, v4, v12\n" for i in range(32)), waves=1)
    b = run("".join(f"v_fma_f32 v{32 + i % 8}, v0, v1, v2\n" for i in range(32)), waves=1)
    assert a["period"] > b["period"]
    src = "ds_load_b128 v[4:7], v0\nv_mov_b32 v6, v1"
    a, b = run(src, waves=1)["events"][:2]
    assert a["done"] <= b["start"]


@pytest.mark.parametrize("op", P["matrix"])
def test_matrix_forms(op):
    n = 2 if "iu4" in op else 4 if "iu8" in op else 8
    accum = "0" if op.endswith("__c0") else "v[80:87]"
    line = f"{op.split('__')[0]} v[80:87], v[0:{n - 1}], v[8:{7 + n}], {accum}"
    assert run(line, waves=1)["period"] == P["matrix"][op]


def test_visibility():
    with pytest.raises(ValueError):
        parse(".macro bad")
    with pytest.raises(ValueError):
        parse("s_branch missing")
    with pytest.raises(ValueError):
        parse("v_wmma_i32_16x16x16_iu4 v[80:87], v1, v2, 0")
    r = run("global_store_b32 v1, v2, s[0:1]\ns_waitcnt_vscnt null, 0", waves=1)
    store, wait = r["events"][:2]
    assert wait["issue"] < store["done"] == wait["start"] < wait["done"]
    assert wait["service_reason"] == "vscnt"


def test_independent_ordered_writes():
    src = "".join(
        f"v_fma_f32 v104, v{8 + i * 12}, v{12 + i * 12}, v{16 + i * 12}\n" for i in range(8)
    )
    assert run(src, waves=4)["period"] == 40
    mov = run("v_mov_b32 v8, 0\n" * 32, waves=1)
    assert mov["period"] == 32
    assert run("v_add_f32 v8, v8, v1\n" * 32, waves=1)["period"] >= 160


def test_shared_simd_fairness():
    for waves in [4, 8, 12, 16]:
        r = run("v_mov_b32 v8, 0\n" * 32, waves=waves)
        assert r["converged"] and r["period"] == 32 * waves // 4
        r = run("ds_store_b32 v4, v8\n" * 32, waves=waves)
        assert r["converged"] and r["period"] == 32 * waves


def test_outstanding_limit():
    result = run("ds_store_b32 v4, v8\n" * 64, waves=6)
    assert result["stalls"]["lgkmcnt full"] > 0
    assert result["average_sclk"] / 64 == pytest.approx(8, rel=0.02)


def test_encoding_extensions_and_dispatch_hypothesis():
    from gpu_sim.isa import encoded_size

    assert encoded_size("v_mul_lo_u32 v23, 1536, v7") == 12
    assert encoded_size("v_add_nc_u32 v20, 6144+1*1536, v20") == 8
    assert encoded_size("v_add_nc_u32 v8, 32*2, v23") == 4
    assert encoded_size("s_mul_i32 s26, s26, 0xaaaaaaab") == 8
    assert encoded_size("v_bfe_u32 v2, v0, 4, 1") == 8
    seq = "ds_store_b128 v0, v[4:7]\n" * 4 + "global_load_b128 v[8:11], v0, s[4:5]"
    normal = run(seq, waves=1)["events"]
    ordered = run(seq, waves=1, ordered_lds_dispatch=True)["events"]
    assert normal[4]["issue"] < normal[3]["start"]
    assert ordered[3]["start"] <= ordered[4]["issue"] < ordered[3]["done"]


def test_mixed_lds_contention_and_reset():
    from gpu_sim.engine import LDSBurst

    burst = LDSBurst()
    for _ in range(12):
        assert not burst.reserve(P, 4, 100, 0, False)
    for _ in range(2):
        assert not burst.reserve(P, 4, 110, 0, True)
    assert burst.reserve(P, 4, 110, 0, True) == 100 + 13 * 12 + 3 * 10
    burst.reset()
    assert not burst.reserve(P, 4, 500, 0, True)
    for _ in range(12):
        burst.reserve(P, 1, 500, 0, False)
    assert all(not burst.reserve(P, 1, 520, 0, True) for _ in range(4))


def test_wave_ingress_spacing_is_not_double_charged():
    code = "".join(f"ds_load_b128 v[{4 * i + 4}:{4 * i + 7}], v0\n" for i in range(12))
    code += "s_waitcnt lgkmcnt(0)\ns_mov_b32 s30, 1\ns_sub_u32 s44, s44, 1\ns_cmp_gt_u32 s44, 0\ns_branch .Lr"
    r = run(".Lr:\n" + code, waves=4)
    assert r["period"] == pytest.approx(192.15625, rel=0.02)


def test_admitted_wait_does_not_hold_issue_port():
    r = run("ds_load_b32 v1, v0\ns_waitcnt lgkmcnt(0)\ns_mov_b32 s3, 1", waves=8)
    ev = [e for e in r["events"] if not e["iteration"]]
    a, b, c = [e for e in ev if e["wave"] == 0]
    other = next(e for e in ev if e["wave"] == 4 and e["index"] == 1)
    assert b["issue"] != other["issue"]
    assert max(b["issue"], other["issue"]) < min(b["start"], other["start"])
    assert a["done"] <= b["start"]
    assert c["issue"] >= b["done"]


def test_store_drain_and_sync_deadlines():
    stores = "ds_store_b128 v0, v[4:7]\n" * 11
    wait = "s_waitcnt lgkmcnt(0)\n"
    two = run(stores + wait + "s_barrier", waves=2)["events"]
    drained = [e for e in two if e["wave"] == 0 and e["iteration"] == 0]
    assert drained[11]["service_reason"] == "LDS write drain"
    assert drained[11]["start"] == 156
    assert drained[12]["issue"] == 157
    four = run(stores + wait + "s_barrier\ns_barrier", waves=4)["events"]
    first = [e for e in four if not e["iteration"] and not e["wave"]]
    assert first[11]["service_reason"] == "lgkmcnt"
    assert first[12]["issue"] == first[11]["done"] + 14
    assert first[13]["issue"] == first[12]["done"]


def test_lds_gap_scope():
    from hw_prob.gpu_sim_prob.mixed import body

    def period(count, level, p):
        code = parse(
            ".Lwindow:\n" + "\n".join(body("D" * 12 + "G" * count + "W" * 6 + "M" * 9 + "V")),
            branches={".Lwindow": True},
        )
        return simulate(p, code, cache=level)["period"]

    prior = load()
    del prior["assumptions"]["lds_tail"]
    assert period(2, "GL0", P) > period(2, "GL0", prior)
    for count, level in [(3, "GL0"), (2, "GL2")]:
        assert period(count, level, P) == period(count, level, prior)


def test_split_is_opt_in():
    from hw_prob.gpu_sim_prob.mixed import body

    def test_case(n, enabled):
        code = parse(
            ".Lwindow:\n" + "\n".join(body("D" * n + "MM" + "D" * (12 - n) + "M" * 7 + "TB")),
            branches={".Lwindow": True},
        )
        return simulate(P, code, split_sensitivity=enabled)

    assert test_case(6, False)["period"] == test_case(2, False)["period"]
    assert test_case(6, True)["period"] > test_case(2, True)["period"]
    assert any("sensitivity" in x for x in test_case(6, True)["warnings"])
