import pytest
from gpu_sim.depctr import MODE2, DRAIN, vdst
from gpu_sim.isa import decode, parse
from gpu_sim.fast import Model, State, steady
from gpu_sim.fast.diagnostics import explain
from gpu_sim.engine import simulate
from gpu_sim.profile import load
from gpu_sim.state import State as Detailed

V = "v_add_f32 v7, v1, v2"
L = "ds_load_b32 v3, v4"
P = load()


def test_mode_decoder():
    assert decode(MODE2).dep_mode == 2 and decode(MODE2).size == 8
    for i in range(16):
        x = decode(f"s_waitcnt_depctr depctr_va_vdst({i})")
        assert x.wait == decode(f"s_waitcnt_depctr {hex(0xF9F | (i << 12))}").wait
    assert vdst("s_waitcnt_depctr 0xffe3") == 15
    assert decode("s_waitcnt_depctr 0xff9f").wait == ()
    assert decode("s_waitcnt_depctr 0x0f9f").wait == (("va_vdst", 0),)
    for src in [
        MODE2[:-1] + "1",
        MODE2[:-1] + "3",
        "s_waitcnt_depctr depctr_va_vdst(16)",
        "s_waitcnt_depctr 0xffe3",
    ]:
        with pytest.raises(ValueError):
            decode(src)
    seq = parse(MODE2 + "\n.L:\n" + V + "\n" + L + "\ns_branch .L", entry=".L")
    assert all(x.dep_mode == 2 for x in seq) and seq[0].pc == 8


def test_detailed_dispatch_and_fork():
    def launch(mode):
        code = parse(MODE2[:-1] + str(mode) + "\n" + V + "\n" + L)
        return simulate(P, code, waves=1, iterations=4, detail=True)["events"]

    a, b = launch(0), launch(2)
    assert a[2]["start"] >= a[1]["done"]
    assert b[2]["start"] < b[1]["done"]
    d = Detailed(P, waves=1)
    d.step(MODE2)
    producer = d.step(V)
    assert d.query(DRAIN)["done"] >= producer["done"]
    assert d.step(L)["start"] < producer["done"]


def test_reduced_dispatch_and_partial():
    m = Model(P, waves=1)

    def op(s):
        return m.compile(decode(s))

    normal = State()
    normal.step(op(V))
    relaxed = State()
    relaxed.step(op(MODE2))
    relaxed.step(op(V))
    assert normal.step(op(L)) >= op(V).latency
    assert relaxed.fork().step(op(L)) == 2
    assert relaxed.fork().step(op(DRAIN)) >= 1 + op(V).latency
    assert relaxed.fork().step(op(DRAIN.replace("(0)", "(1)"))) == 2
    code = [op(x) for x in [MODE2, V, DRAIN, L]]
    assert explain(code)["period"] == steady(code)["period"]


def test_isolated_wave_scheduling_holdout():
    from gpu_sim.profile import CALIBRATION, read

    panel = read(CALIBRATION / "scheduling.json")
    assert panel["columns"] == ["mode0", "mode2", "mode2_drain"]
    measured = iter(panel["sclk_per_packet"])
    model = Model(P, waves=1)
    for n in (1, 4):
        for op in (
            "v_add_f32 v32, v16, v17",
            "v_exp_f32 v32, v16",
            "v_wmma_f32_16x16x16_f16 v[32:39], v[16:23], v[24:31], v[32:39]",
        ):
            for mode, fence in ((0, []), (2, []), (2, [DRAIN])):
                body = [op] * n + fence + [L, "s_waitcnt lgkmcnt(0)"]
                code = [decode(x, dep_mode=mode) for x in body]
                events = simulate(P, code, waves=1, iterations=8, detail=True)["events"]
                expected = next(measured)
                reduced = list(map(model.compile, code))
                detailed = events[-1]["done"] - events[-len(code) - 1]["done"]
                assert detailed == pytest.approx(expected, rel=0.05)
                assert steady(reduced)["period"] == pytest.approx(expected, rel=0.05)
                assert explain(reduced)["period"] == steady(reduced)["period"]
    assert not list(measured)


def test_llvm_depctr_field():
    """Cross-check the four-bit immediate independently of the simulator."""
    import re
    import shutil
    import subprocess

    mc = shutil.which("llvm-mc") or shutil.which("/opt/rocm/llvm/bin/llvm-mc")
    if not mc:
        pytest.skip("LLVM assembler unavailable")
    lines = [f"s_waitcnt_depctr depctr_va_vdst({n})" for n in range(16)]
    output = subprocess.check_output(
        [mc, "-triple=amdgcn", "-mcpu=gfx1100", "-show-encoding"],
        text=True, input="\n".join(lines) + "\n",
    )
    words = re.findall(r"encoding: \[(.*)\]", output)
    assert len(words) == 16
    for n, word in enumerate(words):
        v = int.from_bytes(bytes(int(x, 0) for x in word.split(",")), "little")
        assert v == 0xBF880F9F + (n << 12)
        assert vdst("s_waitcnt_depctr " + hex(v & 65535)) == n


def test_late_source_exposure():
    d = Detailed(P, waves=1)
    d.step(MODE2)
    d.step(V)
    overwrite = "ds_load_b32 v1, v4"
    assert d.query(overwrite)["war_exposure"]["v1"] > 0
    d.step(DRAIN)
    assert not d.step(overwrite)["war_exposure"]
    m = Model(P,waves=1)
    for waits in [[],[DRAIN]]:
        seq = [m.compile(decode(t)) for t in [MODE2,V,*waits,overwrite,"s_waitcnt lgkmcnt(0)"]]
        assert bool(explain(seq)["war_exposure"]) == (not waits)
