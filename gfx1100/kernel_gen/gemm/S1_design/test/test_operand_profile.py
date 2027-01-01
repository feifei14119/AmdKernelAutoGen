import json
import pytest
import hardware
from operand_profile import extract, reduce_layout


def test_operand_layout_provenance_and_validation():
    record = json.loads(hardware.PROFILE_PATH.read_text())
    cap = record["captures"]["operand_layout"]
    assert cap == extract(
        sorted((hardware.SIM_PROB / "regression/operand_layout").glob("run*.json"))
    )
    reference = hardware.resolve_profile(record)
    assert len(reference["operand_layout"]["classes"]) == 16
    assert hardware.load_profile(None)["operand_layout"] == reference["operand_layout"]
    for run in cap["runs"]:
        run["cycles"][-1] += 2
    with pytest.raises(ValueError, match="not invariant"):
        reduce_layout(cap, 32)
    del record["captures"]["operand_layout"]
    assert "operand_layout" not in hardware.resolve_profile(record)


def test_no_repeated_samples():
    cap = json.loads(hardware.PROFILE_PATH.read_text())["captures"]["operand_layout"]
    cap["runs"][0] = cap["runs"][1]
    with pytest.raises(ValueError, match="independent"):
        reduce_layout(cap, 32)
