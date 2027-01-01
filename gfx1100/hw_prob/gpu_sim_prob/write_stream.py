"""Export the independent clock observations, keeping unstable groups and split labels."""
import json
from pathlib import Path
import sys

from .traffic import cases, summary


def export(source):
    capture = json.loads(Path(source).read_text())
    assert capture["panel"] == "write_stream"
    rows = []
    for row, spec in zip(capture["rows"], cases("write_stream"), strict=True):
        if row["spec"] != spec or summary(row["points"], spec["lo"]) != (row["sclk"], row["stable"]):
            raise ValueError("capture mismatch")
        rows.append(dict(spec=spec, points=row["points"], stable=row["stable"]))
    return dict(hashes=capture["hashes"], unit="shader cycles per drained burst", rows=rows)


if __name__ == "__main__":
    with open(sys.argv[2], "x") as f:
        json.dump(export(sys.argv[1]), f, separators=(",", ":"))
        f.write("\n")
