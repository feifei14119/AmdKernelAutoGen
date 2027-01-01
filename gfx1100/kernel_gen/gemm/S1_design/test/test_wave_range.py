"""Wide peak exploration and its matched input-layout controls."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from contract import validate_plan


def test_wave_range(tmp_path):
    output = tmp_path / "plan.json"
    cli = Path(__file__).resolve().parents[1] / "gemm_design.py"
    subprocess.run([
        sys.executable, "-B", cli, "--mode", "peek-perf", "--portfolio",
        "--synthesize", "--materialize-seeds", "--wave-range", "1", "16",
        "--pre-shuffle", "--wave-m", "32", "--wave-n", "32", "--tile-k", "16",
        "--tiles-per-round", "1", "--prefetch-tiles", "0", "2", "--lds-buffers",
        "0", "2", "--vgpr-buffers", "1", "2", "--evaluations", "150", "--json", output,
    ], cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    plan = json.loads(output.read_text())
    validate_plan(plan)
    rows = {r["symbol"]: r for r in plan["candidates"]}
    assert rows and all(r["assessment"]["ranks"]["nominal"] == 1 for r in rows.values())
    assert plan["constraints"]["n_permutation"] == 16
    assert 1 <= sum("pre_shuffle" not in r["frozen_ir"] for r in rows.values()) <= 8
    for row in rows.values():
        wb = row["frozen_ir"]["writeback"]
        assert (wb["n_permutation"], wb["width_B"], wb["layout"]) == (16, 16, "compact")
        assert row["knowledge_review"]["output_permutation"]["status"] == "represented"
        assert row["launch_contract"]["ld_multiple"] == [8, 8, 4]
        route, = row["assessment"]["product_space"]["outputs"]
        assert route["width_B"] == 16 and route["n_permutation"] == 16
        assert route["ds_writes_per_wave"] == route["ds_reads_per_wave"] == route["stores_per_wave"]
    del plan["constraints"]["n_permutation"]
    with pytest.raises(ValueError, match="置换"):
        validate_plan(plan)
    plan["constraints"]["n_permutation"] = 16
    assert plan["automatic"]["coverage"]["peak_only"]
    stats = plan["automatic"]["coverage"]
    assert {g["axes"]["waves_per_tg"] for g in stats["groups"] if g["legal"]} == set(range(1, 17))
    assert stats["derived_legal"] <= stats["derived_pool"]
    assert stats["pool"] == stats["attempts"]
    assert {r["basis"] for r in stats["wave_search"]["refinements"]} == {
        "operand_layout", "tg_period", "wave_scaled",
    }
    for parent, layouts in stats["pre_shuffle"].items():
        assert set(layouts) == {"A", "B", "AB"}
        for packed, key in layouts.items():
            child = rows[key]
            assert child["launch_contract"]["pre_shuffle"] == packed
            assert child["semantic_sha256"] != rows[parent]["semantic_sha256"]
            assert child["tile"] == rows[parent]["tile"]
            assert f"_pack{packed}" in child["kernel_symbol"]
    original = plan["candidates"][-1]["score_Tops"]
    plan["candidates"][-1]["score_Tops"] *= 0.71
    with pytest.raises(ValueError, match="并列第一"):
        validate_plan(plan)
    plan["candidates"][-1]["score_Tops"] = original
    plan["constraints"]["wave_range"] = [1, 15]
    with pytest.raises(ValueError, match="wave"):
        validate_plan(plan)
