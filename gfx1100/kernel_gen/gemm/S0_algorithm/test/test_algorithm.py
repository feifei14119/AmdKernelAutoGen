from itertools import product
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/"S1_design"))
from S0_algorithm import gemm
from contract import validate_plan
from gemm_pipeline import frozen_digest


def test_rectangular_tail_and_reuse():
    a = [[-1, 2, 1, 3, 4], [1, 2, 3, 4, 5], [4, 0, -3, 1, 1]]
    b = [[1, 2], [3, 4], [0, 0], [5, 6], [1, -1]]
    c = [[24, 20], [32, 29], [10, 13]]
    assert gemm.reference(a,b) == c
    for tile in product([1, 2, 7], repeat=3):
        assert gemm.blocked(a,b,tile) == c
    steps = gemm.example()["steps"]
    assert steps[0]["partial"] == [[4,1],[-2,-1]]
    assert steps[0]["id"] == steps[1]["previous"]
    assert steps[2]["previous"] is None and steps[0]["A"] == steps[2]["A"]
    assert [s["final"] for s in steps] == [False,True,False,True]


def test_bad_shapes():
    for a,b in [([], [[0]]), ([[0],[1,2]], [[2]]), ([[0,1]], [[1]])]:
        with pytest.raises(ValueError):
            gemm.reference(a,b)
    with pytest.raises(ValueError):
        gemm.example((1,1,0))


def test_layout_and_work():
    for abc in product("rc",repeat=3):
        expected = tuple((x if order=="r" else y)+pad
                         for order,x,y,pad in zip(abc,[5,7,7],[3,5,3],[1,2,3]))
        assert gemm.leading_dimensions(3,7,5,abc,[1,2,3]) == expected
    assert gemm.useful_ops(3,7,5) == 210
    for dtype, size in [("fp16",2),("bf16",2),("fp32",4),("int8",1)]:
        assert gemm.logical_bytes(3,7,5,dtype) == 50*size+84
        assert gemm.semantics(dtype)["output"] == ("int32" if dtype=="int8" else "fp32")


def test_frozen_plan(tmp_path):
    plan = tmp_path/"plan.json"
    subprocess.run([sys.executable, "-B", ROOT/"S1_design/gemm_design.py", "128","128","128",
                    "--trials","32","--plan",plan], cwd=tmp_path, check=True)
    data = json.loads(plan.read_text())
    validate_plan(data)
    assert data["algorithm"]["semantics"] == gemm.semantics("fp16")
    assert "Algorithm" in plan.with_suffix(".md").read_text()
    assert data["algorithm"]["source"] == "S0_algorithm/gemm.py"
    data["algorithm"]["source"] = "algorithm/gemm.py"
    data["automatic"]["algorithm_sha256"] = frozen_digest(data["algorithm"])
    validate_plan(data)
    data["algorithm"]["semantics"]["reduction"] = "i"
    with pytest.raises(ValueError, match="Algorithm"):
        validate_plan(data)
    data["automatic"]["algorithm_sha256"] = frozen_digest(data["algorithm"])
    with pytest.raises(ValueError, match="Algorithm"):
        validate_plan(data)
    data = json.loads(plan.read_text())
    data["candidates"][-1]["model_reference"]["useful_ops"] += 2
    with pytest.raises(ValueError, match="Algorithm"):
        validate_plan(data)


def test_workflow_algorithm_only(tmp_path):
    raw = subprocess.check_output(
        [sys.executable, "-B", ROOT/"workflow.py", "algorithm", "--tile", "1", "3", "2",
         "--layout", "crr", "--pad", "1", "2", "0", "--dtype", "int8", "--json"],
        cwd=tmp_path, text=True)
    data = json.loads(raw)
    assert data["ld"] == [3, 5, 3]
    assert data["algorithm"]["accumulator"] == "int32"
    assert data["steps"][0]["B"] == data["steps"][2]["B"]
    assert data["C"] == gemm.example()["C"]
    assert not list(tmp_path.iterdir())
