from copy import deepcopy
import pytest
from asm_opt.depctr import DRAIN
from asm_opt.test.test_duplex import A, V, UA
from asm_opt.test.test_causal_war import W
from asm_opt.actions import prune_wait as rt
from asm_opt.actions.continuation import coordinates
from asm_opt.actions.bundles import mapping
from S5_isaOpt.test.test_drain_join import synthetic


def fixture():
    sp = synthetic([W, A, DRAIN, V, V, UA])
    sp.cfg["prune_wait"] = True
    sp.controls["fixture@parent"] = sp.program, {"order": sp.ids}, sp.loops
    return sp


def test_terminal_and_cold_replay():
    sp = fixture()
    row = dict(
        family="fixture@parent", id="parent", order=sp.ids, confirmed=True, cycles=1
    )
    stats = {"rejected": []}
    assert not list(rt.proposals(sp, [row | dict(confirmed=False)], stats))
    ((tag, order, parent),) = rt.proposals(sp, [row], stats)
    assert parent == "parent" and not stats["rejected"]
    trial = dict(family=tag, order=order)
    q, z = sp.prove(trial)
    paths = sp.controls[tag][2]
    frame = coordinates(order, z)
    assert set(frame.omitted) == set(z["prune_wait"]["removed"])
    frame.verify(q, paths, sp.loops, sp.scopes)
    bad = deepcopy(paths)
    bad[0]["positions"].pop()
    with pytest.raises(ValueError):
        frame.verify(q, bad, sp.loops, sp.scopes)
    with pytest.raises(ValueError):
        frame.apply(order)
    with pytest.raises(ValueError):
        mapping(sp, q, order, z, paths)
    assert fixture().prove(trial) == (q, z)
    with pytest.raises(ValueError):
        list(rt.variants(sp, order, tag))
    with pytest.raises(ValueError):
        sp.prove(trial | dict(family="terminal+other+" + tag + "@cold"))
    cold = fixture()
    cold.cfg["prune_wait"] = False
    with pytest.raises(ValueError):
        cold.prove(trial)


def test_clock_co_and_window(tmp_path):
    from types import SimpleNamespace
    from asm_opt import harness
    from asm_opt.frontend import parse
    from asm_opt.micro import prune_wait as pw
    from asm_opt.test.kernels.generate import HEADER, FOOTER
    from asm_opt_plugin import measure_core as mc
    from asm_opt_plugin.prune_wait import check_clocks

    if not (harness.ROCM / "llvm/bin/clang").exists():
        pytest.skip("requires ROCm LLVM, no device")
    rows = [
        "s_cmp_eq_u32 s8, s8",
        "s_cbranch_scc1 .Lexit",
        ".Lloop:",
        DRAIN,
        W,
        "v_add_nc_u32 v8, v4, v7",
        "s_cbranch_scc0 .Lloop",
        ".Lexit:",
    ]
    text = (
        (HEADER + "\n".join(rows) + "\n" + FOOTER)
        .format(name="trial")
        .replace("sgpr 16", "sgpr 32")
        .replace("sgpr_count: 16", "sgpr_count: 32")
    )
    p = parse(text)
    start, stop = p.labels[".Lloop"], p.labels[".Lexit"]
    group = list(range(start, stop))
    _, q, z, paths = next(
        pw.variants(
            p, [dict(positions=group, period=1)], allowed=set(group), scopes=[group]
        )
    )
    assert z["removed"] == [start + 1]
    args = 64, 64, "trial"
    work = tmp_path / "work"
    (work / "parent").mkdir(parents=True)
    old = harness.build(
        work / "parent" / "build", text, "trial", list(range(len(p.code)))
    )
    child = harness.build(work / "build", q.source, "trial", pw.kept(len(p.code), z))
    pw.check_binary(p, old, child, z)
    stamp = mc.build(
        tmp_path, q.source, "test", *args, work / "build", window=(start, stop - 1)
    )
    controls = {"fixture": (p, None, None)}
    obj = SimpleNamespace(
        m=64,
        n=64,
        name="trial",
        ids=range(len(p.code)),
        controls=controls,
        mapped=SimpleNamespace(
            doc={"attributes": {"clock": {"start": start, "stop": stop}}}
        ),
    )
    proof = dict(prefix="fixture", prune_wait=z)

    def check(d, data):
        check_clocks(obj, d, tmp_path, dict(id="test"), q, proof, data)

    check(work, stamp)
    # Reuse the same fully built parent with fresh audit directories.
    for name, patch in (
        ("hash", dict(clock_sha256="forged")),
        ("window", dict(same_core_bytes=[0, 1])),
    ):
        d = tmp_path / name
        d.mkdir()
        (d / "parent").symlink_to(work / "parent", target_is_directory=True)
        with pytest.raises(ValueError):
            check(d, stamp | patch)
