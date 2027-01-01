"""Offline synthesis must share the global evaluation budget with seeds."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(tmp_path, *extra):
    out = tmp_path / "budget.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            ROOT / "gemm_design.py",
            "--mode",
            "peek-perf",
            "--tiles-per-round",
            "1",
            "--search-space",
            ROOT / "search_space/peak-4-8-12.json",
            "--plan",
            out,
            *extra,
        ],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(out.read_text())["automatic"]
    c = result["coverage"]
    assert result["budget"]["sweep"]
    assert c["structures"] == sum(g["structures"] for g in c["groups"])
    assert c["derived_legal"] == sum(g["derived"] for g in c["synthesis_paths"])
    assert sum(g["total"] for g in c["synthesis_paths"]) == c["legal"]
    assert "Design 探索" in out.with_suffix(".md").read_text()
    assert c["attempts"] == c["pool"] == sum(g["pool"] for g in c["groups"])
    assert c["attempts"] <= result["budget"]["evaluations"]
    assert c["derived"] == c["derived_pool"] + c["derived_deferred"] + c.get(
        "derived_rejected", 0
    )
    assert c["derived_pool"] == sum(g["derived_pool"] for g in c["groups"])
    return result


@pytest.mark.parametrize("budget", [3, 6])
def test_waves_preserve_seeds_then_share_children(tmp_path, budget):
    result = run(
        tmp_path,
        *"--wave-m 32 --wave-n 16 --tile-k 16 --waves-per-tg 4 8 12".split(),
        *"--lds-buffers 0 --prefetch-tiles 0 --synthesize 2 --evaluations".split(),
        str(budget),
    )
    c = result["coverage"]
    assert result["stop"] == "evaluation_budget"
    assert c["derived_deferred"] > 0
    assert [g["axes"]["waves_per_tg"] for g in c["groups"]] == [4, 8, 12]
    for group in c["groups"]:
        assert group["legal"] == group["pool"] == budget // 3
        assert group["derived_pool"] == budget // 3 - 1


def test_portfolio_admits_each_path_before_repetitions(tmp_path):
    result = run(
        tmp_path,
        *"--wave-m 32 --wave-n 16 --tile-k 16 --waves-per-tg 4".split(),
        *"--lds-buffers 0 2 --prefetch-tiles 0 2 --synthesize 2 --evaluations 8 --portfolio".split(),
    )
    structures = [r["structure"] for r in result["structures"]]
    assert {(s["staged"], bool(s.get("cells"))) for s in structures} == {
        (path, derived) for path in ("", "A", "B", "AB") for derived in (False, True)
    }


def test_oversize_uniform_parent_can_yield_valid_mixed_schedule(tmp_path):
    result = run(
        tmp_path,
        *"--waves-m 2 --waves-n 2 --wave-m 64 --wave-n 64 --tile-k 32".split(),
        *"--vgpr-buffers 2 --lds-buffers 0 --prefetch-tiles 0 --synthesize 16 --evaluations 10".split(),
    )
    c = result["coverage"]
    assert c["speculative_shortlisted"] > 0
    assert 0 < c["legal"] <= c["derived_pool"] == c["pool"]
    for row in result["structures"]:
        assert row["structure"]["cells"]
        assert min(map(min, row["structure"]["fragment_depths"])) == 1


def archived_plans(folder):
    from scheduler.artifacts import extract
    rows = json.loads((folder / "budget.candidates.json").read_bytes())["candidates"]
    return [extract(folder / "budget.json", r["id"]) for r in rows]


def test_product_handoff_keeps_seed_evidence(tmp_path):
    result = run(
        tmp_path,
        *"--wave-m 32 --wave-n 16 --tile-k 16 --waves-per-tg 4".split(),
        *"--lds-buffers 0 2 --prefetch-tiles 0 2 --synthesize 2 --evaluations 8 --portfolio --products-only".split(),
    )
    plan = json.loads((tmp_path / "budget.json").read_text())
    pairs = result["coverage"]["product_controls"]
    assert len(result["structures"]) == 8 + len(pairs)
    assert len(plan["validation_order"]) == 2 + len(pairs)
    assert set(pairs) <= set(plan["validation_order"])
    assert all(c["assessment"]["ranks"]["nominal"] == 1 for c in plan["candidates"])
    assert sum("rings" in p["candidates"][0]["frozen_ir"] for p in archived_plans(tmp_path)) == 4 + len(pairs)
    assert all("rings" in r["frozen_ir"] for r in plan["candidates"])


def test_witnesses_diversify_within_each_path_without_losing_nominal_leaders():
    from scheduler.selection import portfolio_representatives

    def row(rank, square, depth, path):
        return dict(
            rank=rank,
            ranks={"nominal": 1},
            waves=2,
            reasons=[],
            bound=dict(transfer_pressure=0),
            tile=dict(
                repeat_m=2,
                repeat_n=2 if square else 3,
                bk=16,
                lds_buffers=depth,
                vgpr_buffers=1,
                prefetch=1,
                panels_per_batch=1,
            ),
            structure=dict(
                staged=path,
                copies=1,
                write_lead=1,
                read_lead=1,
                fragment_depths=[[1], [1]],
            ),
        )

    rows = [
        row(1, True, 1, "A"),
        row(2, False, 1, "A"),
        row(3, False, 2, "A"),
        row(4, True, 1, "B"),
    ]
    for pool in (rows, rows[::-1]):
        result = portfolio_representatives(pool, exploration=True)
        assert [r["rank"] for r in result] == [1, 3, 4]
    rows[2]["ranks"]["nominal"] = 2
    assert [r["rank"] for r in portfolio_representatives(rows, True)] == [1, 2, 4]


def test_uniform_materialization_preserves_origin_and_cells(tmp_path):
    result = run(
        tmp_path,
        *"--wave-m 32 --wave-n 16 --tile-k 16 --waves-per-tg 4".split(),
        *"--lds-buffers 0 2 --prefetch-tiles 0 2 --synthesize 2 --evaluations 8 --portfolio --materialize-seeds".split(),
    )
    plan = json.loads((tmp_path / "budget.json").read_text())
    report = (tmp_path / "budget.md").read_text()
    assert report.index("## Algorithm") < report.index("## 独立 Design 探索")
    uniforms = [c for p in archived_plans(tmp_path) for c in p["candidates"] if c["assessment"].get("uniform_seed")]
    assert {c["frozen_ir"]["staged"] for c in uniforms} == {"", "A", "B", "AB"}
    for candidate in uniforms:
        ir = candidate["frozen_ir"]
        assert set(ir["rings"]) == set(ir["staged"])
        assert ir["schedule"]["structure"]["cells"] == [[0, 1]]
    assert result["coverage"]["derived_legal"] == 4


def test_expanding_joint_budget_retains_previous_ids(tmp_path):
    previous = set()
    for budget in [24, 31, 32, 33, 64, 96]:
        out = tmp_path / str(budget)
        out.mkdir()
        run(
            out,
            *"--wave-m 32 --wave-n 32 --tile-k 16 --waves-per-tg 4".split(),
            *"--lds-buffers 0 1 2 --prefetch-tiles 0 1 2 --synthesize 3 --portfolio --materialize-seeds --evaluations".split(),
            str(budget),
        )
        records = json.loads((out / "budget.candidates.json").read_text())["candidates"]
        current = {r["id"] for r in records if "control_parent" not in r}
        assert previous <= current
        previous = current


def test_parent_frontiers_balance_before_prefix_cutoff():
    from scheduler.space import balanced_parents

    sources = ([(9, 1), (9, 2), (9, 3), (3, 1), (3, 2)], [(3, 11), (3, 12)])
    expected = [(3, 1), (9, 1), (3, 11), (9, 2), (3, 2), (9, 3), (3, 12)]
    for n in range(1, len(expected) + 2):
        assert list(balanced_parents(sources, lambda parent: parent[0], n)) == expected[:n]


def test_fair_prefix_respects_prior_choices_and_exhaustion():
    from scheduler.coverage import fair_prefix

    streams = {9: [1, 2], 3: [3, 4, 5, 6], 1: []}
    assert list(fair_prefix(streams, {9: 1}, 5)) == [3, 4, 1, 5, 2]
    assert list(fair_prefix(streams, {9: 1}, 8)) == [3, 4, 1, 5, 2, 6]


def test_grouped_pool_balances_unequal_family_counts():
    from scheduler.coverage import grouped_pool

    pool = {
        ((w,), family): {family: [((i,), "op", w, family, i, False) for i in range(7)]}
        for w, count in [(2, 3), (6, 1)] for family in range(count)
    }
    for budget in (4, 6, 8, 14):
        result = list(grouped_pool(pool, budget, True))
        assert len(result) == budget
        assert {(r[1], r[2]) for r in result} == {(2, 0), (2, 1), (2, 2), (6, 0)}
        if budget >= 6:
            assert sum(r[1] == 6 for r in result) == budget // 2


def test_allocations_counted_separately_and_share_budget(tmp_path):
    from scheduler.synthesis import load_space

    for policy in ("streamed", "dedicated"):
        folder = tmp_path / policy
        folder.mkdir()
        path = folder / "axes.json"
        axes = dict(load_space(), allocations=[policy], pivots=["A"], widths=[1], orders=["stripe"])
        path.write_text(json.dumps(axes))
        result = run(
            folder,
            *"--wave-m 64 --wave-n 32 --tile-k 16 --waves-per-tg 4".split(),
            *"--lds-buffers 2 --prefetch-tiles 2 --vgpr-buffers 1 --synthesize 1 --evaluations 32".split(),
            "--portfolio", "--materialize-seeds", "--synthesis-space", str(path)
        )
        c = result["coverage"]
        assert c["derived_legal"] > 0
        for field in ("proposals", "pool", "legal"):
            total = c["derived" if field == "proposals" else "derived_" + field]
            assert c["streamed_" + field] == (total if policy == "streamed" else 0)
        assert c["streamed_legal"] == sum(r["streamed"] for r in c["synthesis_paths"])


def test_distinct_wave_and_tg_reuse_share_nested_budget(tmp_path):
    previous = set()
    for budget in (64, 128, 256):
        folder = tmp_path / str(budget)
        folder.mkdir()
        result = run(
            folder,
            *"--waves-per-tg 4 --tile-k 64 --lds-buffers 1 2 3 --vgpr-buffers 3 4".split(),
            *"--prefetch-tiles 1 2 3 --portfolio --synthesize 2 --materialize-seeds".split(),
            "--evaluations", str(budget),
        )
        c = result["coverage"]
        assert c["streamed_frontier"] and c["streamed_grid_frontier"]
        assert c["streamed_grid_pool"] <= c["streamed_pool"] <= c["derived_pool"]
        rows = json.loads((folder / "budget.candidates.json").read_text())["candidates"]
        current = {r["id"] for r in rows if "control_parent" not in r}
        assert previous <= current
        previous = current
    assert 0 < c["streamed_grid_pool"] < c["streamed_pool"]
    assert c["streamed_alternative_frontier"] > 0
    assert 0 < c["streamed_alternative_pool"] <= c["streamed_pool"] - c["streamed_grid_pool"]


@pytest.mark.parametrize("copies,write", [(1,1), (2,1), (2,2), (3,1)])
def test_fixed_capacity_preserves_opposite_copy_dependencies(copies, write):
    from scheduler.program import recycles_current_write
    from scheduler.space import axes

    rule = {"copy_slots":[copies], "write_lead":[write], "paths":["A"]}
    states = set()
    for load in (write+copies-1, write+copies):
        specs = list(axes(rule, write+1, load, 2, 2, {}))
        assert specs
        for spec in specs:
            assert spec.copies == copies
            states.add(recycles_current_write(spec.copies,load,spec.write_lead))
    assert states == {True, False}
    assert not recycles_current_write(0,0,0)


def test_joint_savings_preserve_new_parent_class(tmp_path):
    result = run(
        tmp_path,
        "--search-space", str(ROOT / "search_space/exploration.json"),
        *"--tile-k 64 --prefetch-tiles 2 --vgpr-buffers 3 --lds-buffers 2".split(),
        *"--portfolio --synthesize 2 --materialize-seeds --evaluations 128".split(),
    )
    counts = result["coverage"]
    assert counts["streamed_rebased_frontier"] > 0
    assert 0 < counts["scalar_pool"] <= counts["derived_pool"]


@pytest.mark.parametrize("wm,wn,axis", [(32, 16, "A"), (16, 32, "B")])
def test_product_options_are_frozen_and_replayed(tmp_path, wm, wn, axis):
    from gemm_pipeline import analyze_resources, build_pipeline, semantic_digest
    from scheduler.search import pair_lds
    from scheduler.verifier import verify
    from copy import deepcopy

    args = [
        "--wave-m", str(wm), "--wave-n", str(wn),
        *"--tile-k 16 --waves-per-tg 4 --lds-buffers 0 2 --prefetch-tiles 0 2".split(),
        *"--synthesize 2 --evaluations 8 --portfolio --materialize-seeds".split(),
    ]
    base = tmp_path / "base"
    base.mkdir()
    run(base, *args)
    original = json.loads((base / "budget.json").read_text())
    old_ids = {c["symbol"] for c in original["candidates"] if "inst_prefetch_distance" not in c["frozen_ir"]}
    assert all("lds_pair_axis" not in c["frozen_ir"] for c in original["candidates"])
    assert original["constraints"]["n_permutation"] == 16
    assert all("inst_prefetch_distance" not in c["frozen_ir"] for c in original["candidates"])
    assert all(c["frozen_ir"]["writeback"]["n_permutation"] == 16 for c in original["candidates"])

    result = run(tmp_path, *args, "--wave-pair-lds", "--inst-prefetch-distance", "3")
    plan = json.loads((tmp_path / "budget.json").read_text())
    counts = result["coverage"]["product_options"]["selected"]
    assert counts["inst_prefetch"] == len(plan["validation_order"])
    assert sum(counts["wave_pair_lds"].values()) == len(plan["validation_order"])
    from collections import Counter
    base_rows = [r for r in json.loads((tmp_path / "budget.candidates.json").read_text())["candidates"]
                 if "control_parent" not in r]
    assert Counter(r["wave_pair_lds"] for r in base_rows) == {axis: 4, "no_even_axis": 2, "no_lds": 2}
    assert all(r["product_space"]["distances"] == [3] for r in base_rows)
    assert not old_ids.intersection(plan["validation_order"])
    for archived in archived_plans(tmp_path):
        c = archived["candidates"][0]
        ir = c["frozen_ir"]
        pipe = build_pipeline(archived, "test", c["symbol"])
        assert pipe["inst_prefetch_distance"] == c["implementation"]["inst_prefetch_distance"] == 3
        assert (pipe.get("lds_pair_axis") == axis) == (axis in ir["rings"])
        assert semantic_digest(dict(ir, inst_prefetch_distance=1)) != c["semantic_sha256"]
        with pytest.raises(ValueError, match="预取"):
            verify(dict(ir, inst_prefetch_distance=0))
        if "lds_pair_axis" not in pipe:
            with pytest.raises(ValueError, match="配对轴"):
                verify(dict(ir, lds_pair_axis=axis))
            continue
        no_pair = deepcopy(ir)
        del no_pair["lds_pair_axis"]
        assert semantic_digest(no_pair) != c["semantic_sha256"]
        resources = analyze_resources(no_pair, plan["profile"])
        assert (ir["resources"]["vgpr_address_reserve"] - resources["vgpr_address_reserve"]
                == ir["block_mnk"][2] // 8)
        # No spare address registers: keep the ordinary legal mapping.
        constrained = dict(plan["profile"], vgpr_limit=resources["vgpr_est"])
        resources = analyze_resources(no_pair, constrained)
        assert pair_lds(no_pair, constrained) == "VGPR"
        assert "lds_pair_axis" not in no_pair and no_pair["resources"] == resources
    plan["constraints"]["inst_prefetch_distance"] = 1
    with pytest.raises(ValueError, match="Design 请求"):
        build_pipeline(plan, "test")
