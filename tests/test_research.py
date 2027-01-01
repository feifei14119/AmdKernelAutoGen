import json
from pathlib import Path
import subprocess

import pytest

from harness import sandbox
from harness.adapters import research


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    script = Path(research.__file__).resolve()
    out = tmp_path_factory.mktemp("research")
    root = script.parents[2]
    command = ["python3", "-B", str(script), str(root), str(out)]
    subprocess.run(sandbox.prepare(root, out, command, inputs=[script]), check=True)
    research.validate(out)
    return (out / "research.json").read_text()


def test_controlled_analysis(report):
    data = json.loads(report)
    assert {r["split"] for r in data["rows"]} == {"train"}
    assert all(set(row["arms"]) == set(research.ARMS) for row in data["rows"])
    study = data["analysis"]
    assert not study["promote"] and not study["hardware"]["new_measurement"]
    assert study["hardware"]["root_cause"] == "UNRESOLVED"
    assert study["hypothesis"]["level"] == "HYPOTHESIS"
    assert study["contrasts"]
    assert study["counterexamples"] == [r for r in study["contrasts"] if r["reduction"] <= 0]


@pytest.mark.parametrize("mutation", ["archive", "actual", "missing", "clock", "cpu",
                                     "hardware", "claim", "treatment", "leakage"])
def test_reject_altered_experiment(report, tmp_path, mutation):
    data = json.loads(report)
    sample = data["rows"][0]
    if mutation == "archive":
        data["archive_sha256"] = "0" * 64
    if mutation == "actual":
        sample["actual"] += 1
    if mutation == "missing":
        data["rows"].pop()
    if mutation == "clock":
        sample["arms"]["baseline"]["period"] += 1
    if mutation == "cpu":
        sample["arms"]["dispatch"]["cpu_ns"].pop()
    if mutation == "hardware":
        data["analysis"]["hardware"]["new_measurement"] = True
    if mutation == "claim":
        data["analysis"]["promote"] = True
    if mutation == "treatment":
        sample["arms"]["transition"]["spans"][0] += 1
    if mutation == "leakage":
        sample["split"] = "holdout"
    (tmp_path / "research.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        research.validate(tmp_path)


@pytest.mark.parametrize("field", ["model", "profile"])
@pytest.mark.parametrize("change_trace", [False, True])
def test_unverified_model_is_unresolved(report, tmp_path, field, change_trace):
    from harness import core
    from harness.adapters import gfx1100

    reference = json.loads(report)
    candidate = json.loads(report)
    candidate[field] = "0" * 64
    if change_trace:
        treatment = next(row["arms"]["transition"] for row in candidate["rows"]
                         if row["arms"]["transition"]["changed"])
        treatment["spans"][0] += 1
        candidate["analysis"] = research._analyze(candidate["rows"])
    with pytest.raises(ValueError, match="no independent replay"):
        research._verify(candidate, reference)
    (tmp_path / "research.json").write_text(json.dumps(candidate))
    row = dict(gate="research", status="pass", source=dict(commit="rev"),
               meta=dict(output=str(tmp_path), scope=dict(revision="rev"),
                         snapshot=dict(revision="rev"), verified=True))
    assert core.verdict(gfx1100, row) == "unresolved"
