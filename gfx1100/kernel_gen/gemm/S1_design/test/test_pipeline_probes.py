"""Exercise the same ranges used for planning and frozen replay."""

import json
import subprocess
import sys
from pathlib import Path

from gemm_strategies import CATALOG, catalog_ranges, load_strategies, pipeline_ranges
from gemm_types import OP, Problem, Tile
from hardware import PROFILE_PATH
from requirements.audit import Snapshot
from scheduler.graph import Structure
from scheduler.synthesis import proposals


def exploration(**axes):
    return load_strategies(CATALOG.with_name("exploration.json"), overrides=axes)["peek-perf"]


def test_sparse_neighbors_and_frozen_constraints():
    rule = exploration()
    hw = Snapshot(PROFILE_PATH).profile
    assert pipeline_ranges(rule, hw, {}, 0) == rule
    expanded = pipeline_ranges(rule, hw, {}, 1)
    seed, *others = catalog_ranges(expanded)
    assert seed == rule
    keys = {"bk", "tiles_per_round", "stagger", "lds_buffers", "prefetch_tiles", "vgpr_buffers"}
    for key in keys:
        assert any(set(r[key]) - set(seed[key]) for r in others)
    assert len(others) <= len(keys)
    # For BK32 the first aligned move is the existing stagger=2.
    aligned = exploration(bk=[32])
    extra = pipeline_ranges(aligned, hw, {"bk"}, 1)
    assert any(set(r["stagger"]) - set(rule["stagger"]) for r in catalog_ranges(extra))
    locked = dict(lds_buffers=[0], prefetch_tiles=[0], bk=[80], stagger=[1], tiles_per_round=[3])
    for row in catalog_ranges(pipeline_ranges(exploration(**locked), hw, locked, 2)):
        assert all(row[k] == v for k, v in locked.items())


def test_latency_registers_and_waves_bound_only_extra_probes():
    rule = exploration(waves_per_tg=[3, 7])
    op = OP["fp16"]
    hw = dict(
        vgpr_limit=32, lds_per_block=1024, line_bytes=128,
        chase_cycles={"DRAM": 320}, wmma_tg_cycles={"3": {op: 32}, "7": {op: 160}},
    )
    first, *more = catalog_ranges(pipeline_ranges(rule, hw, {}, 2))
    assert first == rule
    assert all(max(r["vgpr_buffers"]) <= 4 and max(r["lds_buffers"]) <= 4 for r in more)
    assert {tuple(r["waves_per_tg"]) for r in more if max(r["bk"]) > 64} == {(3,)}
    assert not any(max(r["prefetch_tiles"]) > 6 for r in more)
    assert pipeline_ranges(rule, {}, {}, 2) == rule


def test_fp16_cli_accepts_extended_geometry(tmp_path):
    out = tmp_path / "plan.json"
    subprocess.run([
        sys.executable, "-B", Path(__file__).resolve().parents[1] / "gemm_design.py",
        "--mode", "peek-perf", "--portfolio", "--synthesize", "--materialize-seeds",
        "--tile-k", "80", "--tiles-per-round", "3", "--stagger", "1",
        "--waves-per-tg", "4", "--wave-m", "32", "--wave-n", "32",
        "--evaluations", "20", "--json", out,
    ], cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    plan = json.loads(out.read_text())
    assert plan["constraints"]["pipeline_probes"] == 1
    for c in plan["candidates"]:
        ir = c["frozen_ir"]
        assert (ir["block_mnk"][2], ir["tiles_per_round"], ir["stagger"]) == (80, 3, 1)


def test_two_operands_can_have_independent_storage_and_lookahead():
    tile = Tile(2, 2, 2, 2, 32, True, 0, False, 3, 0, 3, 1, 2)
    p = Problem(384, 512, 640, "fp16", "rcr", (0, 0, 0))
    parent = ("probe", p, tile, Structure("AB", 3, 1, 2), False)
    for _, _, _, product, _ in proposals(parent):
        a, b = product.rings
        if (all(x != y for x, y in zip(a[1:4], b[1:4]))
                and product.fragment_depths[0] != product.fragment_depths[1]
                and product.leads[0] != product.leads[1]):
            return
    raise AssertionError("no asymmetric LDS, copy, prefetch and fragment proposal")


def test_extension_samples_reach_exact_model_within_budget(tmp_path):
    out = tmp_path / "plan.json"
    subprocess.run([
        sys.executable, "-B", Path(__file__).resolve().parents[1] / "gemm_design.py",
        "--mode", "peek-perf", "--portfolio", "--synthesize", "--materialize-seeds",
        "--waves-per-tg", "4", "--wave-m", "32", "--wave-n", "32",
        "--evaluations", "64", "--json", out,
    ], cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    plan = json.loads(out.read_text())
    rows = plan["automatic"]["structures"]
    assert len(rows) <= plan["automatic"]["budget"]["evaluations"] == 64
    assert all("control_parent" not in r for r in rows)
    scored = json.loads(out.with_suffix(".candidates.json").read_text())["candidates"]
    assert scored and all(r["writeback"]["n_permutation"] == 16 for r in scored)
    base = exploration()
    for key, tile in (("bk", "bk"), ("stagger", "stagger"), ("lds_buffers", "lds_buffers"),
                      ("prefetch_tiles", "prefetch"), ("vgpr_buffers", "vgpr_buffers"),
                      ("tiles_per_round", "panels_per_batch")):
        assert {r["tile"][tile] for r in rows} - set(base[key]), key
