import json
from pathlib import Path
from . import common as core

ROOT = Path(__file__).resolve().parent


def test_release_control_matrix():
    folder = ROOT / "regression/release"
    manifest = json.loads((folder / "manifest.json").read_text())
    path = folder / "release.json"
    assert core.sha(path) == manifest["files"]["release.json"]
    assert core.sha(ROOT / "release.hip") == manifest["sources"]["release.hip"]
    data = json.loads(path.read_text())
    seen = set()
    for row in data["rows"]:
        key = tuple(
            row[k]
            for k in ("source", "bits", "waves", "gap", "younger_matrix", "limit")
        )
        assert key not in seen
        seen.add(key)
        assert 0 <= row["bad_lanes"] <= data["reps"] * 32 * row["waves"]
        if row["limit"] == 0:
            assert not row["bad_lanes"]
    sources = {
        (f"matrix_{side}_{half}", bits)
        for side in "ABC"
        for half in ["low", "high"]
        for bits in [32, 128]
    }
    sources.update({("vector", 32), ("trans", 32)})
    assert seen == {
        (s, b, w, g, y, l)
        for s, b in sources
        for w in [1, 4]
        for g, y in [(0, 0), (4, 0), (8, 0), (16, 0), (0, 1)]
        for l in [-1, 0, 1]
    }
