"""New instruction combinations for ATT evaluation only, separate from acceptance."""

import argparse
import json
import lzma
from pathlib import Path

from . import capture, catalog, kernel, model, paths, provenance, target
from .provenance import require

ARCHIVE = Path(paths.BUNDLED) / "issue_unseen_v1.json.xz"


def cases():
    for w in sorted(catalog.WMMA_VARIANT):
        for i, counts in enumerate(
            ((3,), (5,), (7,), (9,), (1, 3, 2, 5), (4, 1, 0, 6), (2, 7, 1, 0), (0, 5, 3, 6))
        ):
            yield kernel.Case(
                f"iv_{w}_{i}",
                [["v_add_f32"] * n for n in counts * (12 // len(counts))],
                wmma=w,
                align=8 * i + 4,
            )
    for i, op in enumerate(
        ("ds_load_b128", "ds_store_b128", "global_load_b128", "global_store_b128")
    ):
        for j, counts in enumerate(
            ((1, 2, 3), (2, 1, 4), (3, 1, 2), (4, 3, 2), (1, 3, 5), (5, 2, 1))
        ):
            yield kernel.Case(f"mv_{i}_{j}", [[op] * n for n in counts * 2], align=8 * j)


def run():
    target.require_current()
    require(
        Path(paths.RESULTS).resolve() != Path(paths.BUNDLED).resolve(), "isolated results required"
    )
    all_cases = list(cases())
    data = {}
    for i in range(0, len(all_cases), 12):
        result = capture.run(f"new_issue_{i}", all_cases[i : i + 12], paths.WORK)
        data.update(result["cases"])
    return data


def score(raw, verify_source=False):
    p = model.load_params()
    out = {}
    require(set(raw) == {c.name for c in cases()}, "case coverage")
    for c in cases():
        r = raw[c.name]
        require(
            not r["error"]
            and r["quality"]["valid"]
            and (
                not verify_source
                or r["provenance"]["case_signature"] == provenance.case_signature(c)
            ),
            "invalid capture",
        )
        a = model.case_seq(r)
        require(a[0]["addr"] % 64 == c.align, "wrong alignment")
        result = model.score_case(r, p)
        name = (
            "memory"
            if c.name.startswith("mv_")
            else "regular"
            if len({len(g) for g in c.groups}) == 1
            else "irregular"
        )
        d = out.setdefault(name, dict(rows=0, exact=0, cases=0, exact_cases=0, absolute_ticks=0))
        d["rows"] += result["n"]
        d["exact"] += result["exact"]
        d["absolute_ticks"] += result["abs"]
        d["cases"] += 1
        d["exact_cases"] += result["abs"] == 0
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    a = ap.parse_args()
    if a.gpu:
        require(not a.archive.exists(), "new archive required")
        data = run()
        with lzma.open(a.archive, "xb") as f:
            f.write(json.dumps(data, separators=(",", ":")).encode())
    if a.archive.resolve() == ARCHIVE.resolve():
        require(
            provenance.file_hash(ARCHIVE)
            == "22178181d6cd848f8781528b9135e4483cb24acc52302647229dc473c108f148",
            "unseen evidence drift",
        )
    with lzma.open(a.archive) as f:
        report = score(json.load(f), a.gpu)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
