import json
from pathlib import Path
import subprocess
import sys

import pytest

from harness.adapters import metamorphic


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    out = tmp_path_factory.mktemp("metamorphic")
    script = Path(metamorphic.__file__)
    subprocess.run([sys.executable, "-B", str(script), str(script.parents[2]), str(out)], check=True)
    metamorphic.validate(out)
    return (out / "metamorphic.json").read_text()


@pytest.mark.parametrize("mutation", ["cfg", "graph", "duplicate", "tie", "score", "coverage", "case"])
def test_reject_tampering(report, mutation, tmp_path):
    data = json.loads(report)
    view = data["cases"][0]["observations"][1]
    rows = view["rows"]
    if mutation == "cfg":
        data["controls"][1]["successors"][1] = [2]
    if mutation == "graph":
        view["edges"].clear()
    if mutation == "duplicate":
        rows[1] = rows[0]
    if mutation == "tie":
        rows[-1]["score"] += 1
        rows[-1]["replay"] += 1
    if mutation == "score":
        rows[0]["score"] = 0
    if mutation == "coverage":
        data["cases"][-1]["observations"][0]["rows"][0]["warnings"] = []
    if mutation == "case":
        data["cases"].pop()
    (tmp_path / "metamorphic.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        metamorphic.validate(tmp_path)
