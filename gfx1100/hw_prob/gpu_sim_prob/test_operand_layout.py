import json
from statistics import median
from itertools import product

import pytest

from .operand_layout import ROOT, ISA, analyze, generate, panel, sha


def test_accumulation_and_rotating_sources():
    folder = ROOT / "regression/operand_layout"
    manifests = json.loads((folder / "manifest.json").read_text())
    runs = []
    for name, entry in manifests.items():
        path = folder / f"run{name}.json"
        assert entry["files"]["operand_layout.json"] == sha(path)
        result = json.loads(path.read_text())
        assert result["isa"] == ISA and result["mode"] == 2 and result["waves"] == 4
        assert entry["sources"]["mixed.hip"] == sha(ROOT / "mixed.hip")
        import hashlib

        assert (
            result["input_sha256"]
            == hashlib.sha256(generate(list(panel()), 4).encode()).hexdigest()
        )
        runs.append(result["rows"])
    assert len(runs) == 3
    # Infer classes from a complete factorial. The rotating source family is
    # evaluated independently and does not participate in the classification.
    measured = {}
    for case, *samples in zip(panel(), *runs, strict=True):
        chains, length, a, b, c, left, right = case
        for s in samples:
            assert (s["chains"], s["length"], *s["bases"], *s["sources"]) == case
        cost = median(s["cycles"] for s in samples)
        key = (b - a) % 4, (c - a) % 4
        if chains == 4:
            assert measured.setdefault(key, round(cost)) == round(cost)
        if chains > 1:
            assert abs(cost - measured[key]) < 0.5
    assert len(measured) == 16 and set(measured.values()) == {32, 33, 34}


def test_reject_incorrect_or_incomplete_capture():
    lines = [
        f"{n} {r}" + f" {n * 512}" * 48 + " 0" * 48
        for n, r in product((64, 192, 320), range(6))
    ]
    case = list(panel())[:1]
    assert list(analyze(lines, case, 1))[0]["cycles"] == 32
    with pytest.raises(ValueError, match="incomplete"):
        list(analyze(lines[:-1], case, 1))
    lines[0] = lines[0][:-1] + "1"
    with pytest.raises(ValueError, match="bad accumulator"):
        list(analyze(lines, case, 1))
