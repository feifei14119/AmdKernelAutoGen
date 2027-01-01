from types import SimpleNamespace
from asm_opt.analysis import dependencies
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import depctr
from asm_opt.micro.domain import Domain
from asm_opt.micro.tiered import compile_paths, proposal_model
from asm_opt_plugin.fragments import guarded_edges
from asm_opt_plugin.mapping import SemanticMapping
from gpu_sim.profile import load
from asm_opt_plugin.online_space import Space
from asm_opt.micro.lineages import interleave, rotate


def synthetic(extra=None):
    # Exercise the production generator and step replay on a synthetic path,
    # without constructing a design, loading any bundle or invoking a worker.
    obj = Space.__new__(Space)
    body = [
        MODE2, "s_waitcnt lgkmcnt(0)", "v_add_f32 v20, v0, v10", DRAIN,
        "ds_load_b32 v0, v50", "s_waitcnt vmcnt(0)", "s_barrier",
        "v_mul_f32 v21, v8, v11", DRAIN, "ds_load_b32 v8, v50",
        "s_waitcnt lgkmcnt(0)", "s_endpgm",
    ]
    if extra:
        body[4:10] = extra
    obj.program = p = parse("\n".join(body))
    obj.cfg = dict(strategy="structural", wait_level=2, depctr_share=.1,
                   release_share=.15, elite=2, cut_attempts=0)
    obj.tiles = 1
    obj.ids = list(range(len(p.code)))
    obj.symbol = "synthetic"
    obj.controls = {}
    obj.imported = []
    obj.mapped = m = SemanticMapping.__new__(SemanticMapping)
    m.p, m.graph = p, dependencies(p)
    m.steady = range(1, len(body) - 1)
    m.doc = dict(steps=[(m.steady.start, m.steady.stop)])
    m.period, m.wmma_per_tile = 1, 0
    m.base = SimpleNamespace(pipe=dict(tiles=1, waves_per_tg=1, grid=1), bk=1)
    obj.allowed = set(m.steady) - {1}
    obj.scopes = [sorted(obj.allowed)]
    obj.graph = dependencies(p, list(guarded_edges(p, m.graph, list(m.steady))))
    obj.domain = Domain(p, obj.graph, obj.allowed, obj.scopes, wait_level=2)
    obj.loops = [dict(positions=list(m.steady), period=1)]
    obj.model = load()
    obj.launch_waves = m.base.pipe["waves_per_tg"]
    obj.paths = compile_paths(p, obj.loops, proposal_model(obj))
    obj.base = obj.spec("asm", obj.ids, None)
    return obj


def test_join_selection_and_replay():
    space = synthetic()
    rows, stats = space.generate([], 4, 1, 1, 1)
    row, = rows
    assert stats["fast"] == 1 and stats["joins"]["selected"] == 1
    assert row["action"]["mechanism"] == "joint_drain"
    child, proof = space.prove(row)
    assert proof["depctr"]["moves"] == {"3": 4}
    assert row["parent"] == proof["control"]
    mapped, fixes = depctr.binary_order(row["order"], proof)
    assert not fixes and mapped[2:6] == [2, 7, 3, 4]
    old = dict(row, family=next(space.retimed(row["order"])))
    original = space.prove(old)
    space.controls.clear()
    assert space.prove(old) == original
    assert space.prove(row) == (child, proof)
    assert space.continue_control(dict(row, proof=proof), row["order"]) == row["family"]


def test_budget_rotation():
    streams = [[1, 2, 3], [], [4], [5, 6]]
    assert list(interleave(streams)) == [1, 4, 5, 2, 6, 3]
    assert {next(interleave(rotate(streams, i))) for i in range(len(streams))} == {1, 4, 5}


def test_default_full_budget_and_switches():
    from pathlib import Path
    from S5_isaOpt.online import configuration

    path = Path(__file__).resolve().parents[1] / "config/default.json"
    for overrides, expected in [
        ({}, True), ({"depctr_share": 0}, False),
        ({"release_share": 0}, False), ({"wait_level": 1}, False),
    ]:
        space = synthetic()
        space.cfg = configuration(path, 1, dict(overrides, detail=0))
        space.groups = []
        rows, stats = space.generate([], 0, 16, 42, 128)
        assert stats["fast"] <= 128 and len(rows) <= 16
        assert bool(stats["joins"]["selected"]) == expected
        for row in rows:
            space.prove(row)


def test_contiguous_readers_beyond_single_move_radius():
    space = synthetic(
        [f"v_mul_f32 v{r+20}, v{r}, v51" for r in range(8, 17)]
        + ["ds_load_b32 v0, v50", DRAIN]
        + [f"ds_load_b32 v{r}, v50" for r in range(8, 17)]
    )
    rows, stats = space.generate([], 4, 1, 1, 1)
    row, = rows
    assert stats["joins"]["selected"] == 1
    assert row["order"] == space.ids
    child, proof = space.prove(row)
    assert proof["depctr"]["moves"] == {"3": 12}
    space.controls.clear()
    assert space.prove(row) == (child, proof)


def test_refill_cold_replay():
    from asm_opt.micro import refill
    from asm_opt import bursts
    from asm_opt_plugin.fragments import guarded_edges

    obj = synthetic(["ds_load_b32 v0, v50", "s_waitcnt vmcnt(0)", "ds_load_b32 v8, v50"])
    p = parse(obj.program.source.replace(DRAIN, "v_mul_f32 v21, v8, v11\n" + DRAIN))
    obj.program = obj.mapped.p = p
    obj.ids = list(range(len(p.code)))
    m = obj.mapped
    m.graph = dependencies(p)
    m.steady = range(1, len(p.code) - 1)
    m.doc = dict(steps=[(m.steady.start, m.steady.stop)])
    obj.allowed = set(m.steady) - {1}
    obj.scopes = [sorted(obj.allowed)]
    obj.graph = dependencies(p, list(guarded_edges(p, m.graph, list(m.steady), refill=True)))
    obj.domain = Domain(p, obj.graph, obj.allowed, obj.scopes, wait_level=2)
    obj.loops = [dict(positions=list(m.steady), period=1)]
    name, order = next(refill.propose(obj.domain, obj.loops))
    row = obj.spec(name, order, None)
    child, proof = obj.prove(row)
    assert proof["guards"] == [6]
    assert [x.text for x in child.code][3:7] == [
        DRAIN, "ds_load_b32 v0, v50", "v_mul_f32 v21, v8, v11", DRAIN
    ]
    path, = bursts.remap_loops(obj.loops, proof)
    assert path["positions"] == list(range(1, len(child.code) - 1))
    obj.controls.clear()
    assert obj.prove(row) == (child, proof)


def test_partial_wait_feedback_and_replay():
    from asm_opt.micro import lgkm
    from asm_opt.micro.continuation import identity
    import pytest

    layout = [
        "ds_load_b32 v0, v50", "ds_load_b32 v8, v50 offset:64",
        lgkm.FULL, "v_mul_f32 v21, v0, v11", "v_mul_f32 v22, v8, v12",
    ]
    for guarded in (True, False):
        space = synthetic(layout if guarded else layout[:-1])
        tag = next(space.partial(space.ids))
        row = space.spec(tag, space.ids, space.base["id"])
        child, proof = space.prove(row)
        assert ("guards" in proof) == guarded
        assert lgkm.replay(space.program, space.loops, {
            k: v for k, v in proof.items() if k in ("lgkm", "guards")
        }) == child
        assert space.continue_control(dict(row, proof=proof), space.ids) == tag
        assert identity(space.ids, proof)[0] == "lgkm"
        space.controls.clear()
        assert space.prove(row) == (child, proof)
        space.controls.clear()
        space.cfg["wait_level"] = 1
        with pytest.raises(ValueError, match="disabled"):
            space.prove(row)


def test_partial_vm_feedback_and_replay():
    from asm_opt.micro import vmcnt
    from asm_opt.micro.continuation import identity

    space = synthetic([
        vmcnt.FULL, "global_load_b32 v0, v50, s[0:1]",
        "global_load_b32 v8, v50, s[0:1] offset:64",
        vmcnt.FULL, "v_mul_f32 v21, v0, v11", "v_mul_f32 v22, v8, v12",
    ])
    tag = next(space.partial_vm(space.ids))
    row = space.spec(tag, space.ids, space.base["id"])
    child, proof = space.prove(row)
    assert "guards" in proof and "lgkm" not in proof
    assert identity(space.ids, proof)[0] == "vmcnt"
    space.controls.clear()
    assert space.prove(row) == (child, proof)
    assert space.continue_control(dict(row, proof=proof), space.ids) == tag


def test_wait_layer_after_shift_and_cold_replay():
    from asm_opt.micro import layered, ladder, lgkm, vmcnt
    from asm_opt import bursts
    import pytest

    obj = synthetic(["v_mov_b32 v30, v24", "ds_load_b32 v0, v50", "ds_load_b32 v8, v50 offset:64",
                     lgkm.FULL, "v_mul_f32 v21, v0, v11", "v_mul_f32 v22, v8, v12"])
    order = obj.ids
    row = next(obj.ladders(order))
    assert row.startswith("ladder_lgkm_")
    trial = obj.spec(row, order, None)
    first = obj.prove(trial)
    obj.controls.clear()
    assert obj.prove(trial) == first
    with pytest.raises(ValueError, match="unknown layer"):
        list(obj.after_schedule(order, "layer+forge"))
    controls = list(obj.retimed(order)) + list(obj.generations(order))
    found = []
    for prefix in controls:
        for tag in obj.after_schedule(order, prefix.split("@")[0]):
            row = obj.spec(tag, order, None)
            child, record = obj.prove(row)
            parent, base = obj.prove(dict(family=prefix, order=order))
            proof = record["layer"]
            match = next(m for m in [ladder, lgkm, vmcnt] if m.__name__.split(".")[-1] in proof)
            assert match.replay(parent, bursts.remap_loops(obj.loops, base), proof) == child
            assert len(layered.mapping(parent, proof)) == len(child.code)
            found.append((row,child,record))
    assert found
    for row,child,record in found:
        obj.controls.clear()
        assert obj.prove(row)==(child,record)


def test_distinct_wait_layers_remap_insertions():
    from asm_opt.micro import layered, ladder, lgkm, vmcnt
    from asm_opt import bursts

    obj = synthetic([
        vmcnt.FULL, "global_load_b32 v1, v50, s[0:1]",
        "global_load_b32 v2, v50, s[0:1] offset:64", vmcnt.FULL,
        "v_mul_f32 v21, v1, v11", "v_mul_f32 v22, v2, v12",
        "ds_load_b32 v3, v50", "ds_load_b32 v4, v50 offset:64",
        lgkm.FULL, "v_mul_f32 v23, v3, v13", "v_mul_f32 v24, v4, v14",
    ])
    order = obj.ids
    tested = set()
    for gen in (obj.partial, obj.partial_vm, obj.ladders):
        for prefix in list(gen(order)):
            parent, proof = obj.prove(dict(family=prefix, order=order))
            first = proof.get("ladder", {}).get("counter") or ("lgkm" if "lgkm" in proof else "vm")
            loops = bursts.remap_loops(obj.loops, proof)
            for tag in list(obj.after_schedule(order, prefix.split("@")[0])):
                record = obj.spec(tag, order, None)
                child, full = obj.prove(record)
                layer = full["layer"]
                next_kind = layer.get("ladder", {}).get("counter") or ("lgkm" if "lgkm" in layer else "vm")
                assert next_kind != first
                policy = ladder if "ladder" in layer else (lgkm if "lgkm" in layer else vmcnt)
                assert policy.replay(parent, loops, layer) == child
                assert len(layered.mapping(parent,layer)) == len(child.code)
                assert bursts.remap_loops(loops,layer) == obj.controls[tag][2]
                obj.controls.clear()
                assert obj.prove(record) == (child,full)
                tested.add(first)
    assert tested == {"lgkm","vm"}


def test_reschedule_after_both_queues_cold():
    from asm_opt.micro import lgkm, vmcnt
    from asm_opt import bursts
    import pytest

    obj = synthetic([
        vmcnt.FULL, "global_load_b32 v1, v50, s[0:1]",
        "global_load_b32 v2, v50, s[0:1] offset:64", vmcnt.FULL,
        "v_mul_f32 v21, v1, v11", "v_mul_f32 v22, v2, v12",
        "ds_load_b32 v3, v50", "ds_load_b32 v4, v50 offset:64",
        lgkm.FULL, "v_mul_f32 v23, v3, v13", "v_mul_f32 v24, v4, v14",
        "v_mul_f32 v25, v10, v15", DRAIN
    ])
    found = set()
    for first in list(obj.ladders(obj.ids)):
        second = next(obj.after_schedule(obj.ids, first.split("@")[0]), None)
        if second is None:
            continue
        tags = list(obj.after_waits(obj.ids, second.split("@")[0]))
        for tag in tags[:2]:
            row = dict(family=tag, order=obj.ids)
            p, proof = obj.prove(row)
            base = proof["prefix_proof"]
            assert base["prefix"] == first
            found.add(base["prefix_proof"]["ladder"]["counter"])
            loops = bursts.remap_loops(obj.loops, base["prefix_proof"])
            assert bursts.remap_loops(loops, base["layer"]) == obj.controls[tag][2]
            obj.controls.clear()
            assert obj.prove(row) == (p, proof)
    assert found == {"vm", "lgkm"}
    for malformed in ("layer+depctr_1+ladder_vm_1", "layer+layer+vmcnt_1+lgkm_1", "weave+fake"):
        with pytest.raises(ValueError, match="invalid scheduling prefix"):
            list(obj.after_waits(obj.ids, malformed))


def test_stepwise_motion_after_certified_waits():
    from asm_opt.micro import vmcnt
    import pytest

    obj = synthetic([
        vmcnt.FULL, "global_load_b32 v1, v50, s[0:1]",
        "global_load_b32 v2, v50, s[0:1] offset:64", vmcnt.FULL,
        "v_mul_f32 v21, v1, v11", "v_mul_f32 v22, v2, v12",
        "v_mul_f32 v23, v4, v13", DRAIN
    ])
    source = next(obj.ladders(obj.ids)).split("@")[0]
    start = next(obj.after_waits(obj.ids,source)).split("@")[0].split("+")[-1]
    for marker in ["plain", start]:
        for depth in range(2):
            if not depth:
                edits = []
            tag = next(obj.slides(obj.ids,source,marker,edits,seed=depth))
            row = dict(family=tag, order=obj.ids)
            child, proof = obj.prove(row)
            assert proof["prefix"].startswith(source+"@")
            obj.controls.clear()
            assert obj.prove(row)==(child,proof)
            edits = tag.split("@")[0].split("~")[1:]
        with pytest.raises(ValueError):
            obj.restore_control(tag.replace("@","~0.1@"),obj.ids)


def test_ordinary_wait_source_is_independent_of_composed_cache():
    from asm_opt.micro.lineages import plain_sources

    history = [dict(family=family, id=i) for i, family in enumerate(
        ["asm", "transform@abcd", "position_insert", "fixed"])
    ]
    expected = [history[0], history[2]]
    for cache in ({"fixed": 1}, {"fixed": 1, "transform@abcd": 2}):
        assert list(plain_sources(history * 2, cache)) == expected


def test_opt_in_lead_cut_cold_replay():
    import pytest
    from pathlib import Path
    from S5_isaOpt.online import configuration
    preset = Path(__file__).resolve().parents[1] / "config/default.json"
    assert configuration(preset, 1)["lead_cut"] is False
    with pytest.raises(ValueError):
        configuration(preset, 1, {"lead_cut": 1})
    obj = synthetic([
        "ds_load_b32 v0, v50", "s_waitcnt lgkmcnt(0)", "v_mul_f32 v21, v8, v11",
        DRAIN, "ds_load_b32 v8, v50",
    ])
    with pytest.raises(ValueError, match="lead cut disabled"):
        list(obj.anchors(obj.ids, hall=True))
    obj.cfg["lead_cut"] = True
    tag = next(obj.anchors(obj.ids, hall=True))
    assert tag.startswith("anchors_hall_")
    row = dict(family=tag, order=obj.ids)
    expected = obj.prove(row)
    obj.controls.clear()
    assert obj.prove(row) == expected


def test_lead_color_optional_and_cache_eviction():
    import pytest
    from pathlib import Path
    from S5_isaOpt.online import configuration

    path = Path(__file__).resolve().parents[1] / "config/default.json"
    assert not configuration(path, 1)["lead_color"]
    with pytest.raises(ValueError):
        configuration(path, 1, {"lead_color": 1})
    obj = synthetic([
        "ds_load_b32 v0, v50", "s_waitcnt lgkmcnt(0)", "v_mul_f32 v21, v0, v11", DRAIN,
    ])
    p = parse(obj.program.source + "\n.amdhsa_next_free_vgpr 51")
    obj.program = p
    obj.mapped.p = p
    with pytest.raises(ValueError, match="lead cut disabled"):
        list(obj.anchors(obj.ids, color=True))
    obj.cfg["lead_color"] = True
    tag = next(obj.anchors(obj.ids, color=True))
    assert tag.startswith("anchors_color_")
    row = dict(family=tag, order=obj.ids)
    expected = obj.prove(row)
    assert expected[1]["allocation"]["batch"]
    obj.controls.clear()
    assert obj.prove(row) == expected


def test_lead_queue_rebuilds_inserted_positions(tmp_path):
    from copy import deepcopy
    from pathlib import Path
    import pytest
    from asm_opt.actions import queue_lead
    from S5_isaOpt.online import configuration
    from asm_opt.actions.continuation import coordinates

    path = Path(__file__).resolve().parents[1] / "config/default.json"
    assert not configuration(path, 1)["lead_queue"]
    with pytest.raises(ValueError):
        configuration(path, 1, {"lead_queue": "yes"})
    obj = synthetic([
        "s_waitcnt vmcnt(0)", "global_load_b32 v1, v50, s[0:1]",
        "global_load_b32 v2, v50, s[0:1] offset:64", "s_waitcnt vmcnt(0)",
        "v_mul_f32 v21, v1, v11", "v_mul_f32 v22, v2, v12",
        "v_mul_f32 v23, v4, v13", DRAIN,
    ])
    with pytest.raises(ValueError, match="invalid lead queue prefix"):
        list(queue_lead.variants(obj, obj.ids, "ladder_vm_1"))
    obj.cfg["lead_queue"] = True
    stats = {"rejected": []}
    tag, order, _ = next(queue_lead.proposals(obj, stats))
    assert tag.startswith("lead_queue+ladder_vm_1+") and not stats["rejected"]
    row = dict(family=tag, order=order)
    child, record = obj.prove(row)
    assert record["prefix_proof"]["guards"] and record["lead_replay"]
    frame = coordinates(order, record)
    frame.verify(child, obj.controls[tag][2], obj.loops, obj.scopes)
    obj.controls.clear()
    assert obj.prove(row) == (child, record)
    bad = deepcopy(record)
    bad["lead_replay"] = ""
    with pytest.raises(ValueError, match="lead queue proof drift"):
        obj._assemble(tmp_path, row, child, bad, {})
    obj.controls.clear()
    obj.cfg["lead_queue"] = False
    with pytest.raises(ValueError, match="invalid lead queue prefix"):
        obj.prove(row)
