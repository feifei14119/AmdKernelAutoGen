"""CPU replay of Mode 2 independent-read contrasts. No fitting or search."""

import argparse
import gzip
import json
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from statistics import median, mean

from hw_prob.gpu_sim_prob import exposure, marginal
from ..api import model_id
from ..fast import Model, State as Fast
from ..isa import decode
from ..profile import ROOT, PROVIDER, check, digest, load, read, save
from ..state import State


def samples(folders, probe):
    """Verify uncompressed hashes and pair identical designs, not repeated measurements."""
    name = probe.__name__.split(".")[-1]
    seen, captures = set(), []
    for folder in folders:
        def raw(key):
            path = folder / key
            if path.exists():
                return path.read_bytes()
            return gzip.decompress((folder / (key + ".gz")).read_bytes())

        meta = read(folder / "manifest.json")
        key = name + ".json"
        encoded = raw(key)
        check(meta["kind"] == name and sha256(encoded).hexdigest() == meta["files"][key],
              "panel digest")
        capture = json.loads(encoded)
        ticks = raw("ticks")
        identity = sha256(ticks).hexdigest()
        check(identity == capture["artifacts"]["ticks"] and identity not in seen, "duplicate or altered ticks")
        check(capture["mode"] == 2 and capture["tg"] == 1
              and digest(capture["profiles"]) == digest(list(probe.panel())), "changed panel")
        check(probe.analyze(ticks.decode().splitlines()) == capture["results"], "sample replay drift")
        seen.add(identity)
        captures.append(capture["results"])
    check(captures, "empty panel")
    return zip(*captures, strict=True)


def predictions(profile):
    @lru_cache(None)
    def model(waves):
        return Model(profile, waves=waves, cache="GL0")

    @lru_cache(None)
    def predict(probe, row, waves):
        # Local / primed addresses. Unverified cache level; no cold-page inference.
        # marginal starts at 12 mod 128. exposure did not archive the disassembly,
        # so use the same nominal start on both sides of its contrast.
        full = State(profile, waves=waves, cache="GL0", detail=False, pc=12)
        fast = Fast()
        for line in probe.timed(row):
            x = decode(line, full.pc, dep_mode=2)
            full.step(x)
            fast.step(model(waves).compile(x))
        # Both windows end with a full counter wait and VA drain.
        return {"full": full.finish()["elapsed_sclk"], "fast": fast.clock}

    return predict


def comparison(profile, folders=()):
    folders = folders or [PROVIDER / "regression/marginal" / str(i) for i in (1, 2, 3)]
    predict = predictions(profile)
    values = []
    excluded = defaultdict(int)
    for probe, paths in (
        (marginal, folders),
        (exposure, [PROVIDER / "regression/exposure" / str(i) for i in (1, 2, 3)]),
    ):
        sweep = probe is marginal
        label = "marginal" if sweep else "exposure"
        for rows in samples(paths, probe):
            first = rows[0]
            attrs = ("pipe", "waves", "space", "width_bits", "policy")
            keys = attrs + (("burst", "per_read", "shift") if sweep else ("prefix",))
            spec = {key: first[key] for key in keys}
            check(all(all(r[key] == spec[key] for key in keys) for r in rows), "row drift")
            w = spec["waves"]
            if spec["policy"] == "rotating" or w > profile["simds_per_wgp"]:
                excluded[label] += 1
                continue
            shape = (spec["per_read"], spec["burst"], spec["shift"]) if sweep else spec["prefix"]
            gaps = marginal.LENGTHS if sweep else exposure.gaps(spec["pipe"])
            points = defaultdict(dict)
            for i, n in enumerate(gaps):
                prefix = (spec["pipe"], shape, n)
                control = predict(probe, prefix + ("control", 0), w)
                mixed = predict(probe, prefix + (spec["space"], spec["width_bits"]//32), w)
                for engine in mixed:
                    points[engine][n] = mixed[engine] - control[engine]
                if not sweep:
                    check(all(r["points"][i]["gap"] == n for r in rows), "gap drift")
                    observed = [r["points"][i]["excess"]["median"] for r in rows]
                    values.append(dict(panel=label, **spec, gap=n, observed=observed,
                                       **{key: col[n] for key, col in points.items()}))
            if sweep:
                a, b, c = gaps
                observed = [r["extra_vs_arithmetic"]["slope"]["median"] for r in rows]
                values.append(dict(panel=label, **spec, observed=observed,
                                   residual=[r["extra_vs_arithmetic"]["midpoint_residual"]["median"] for r in rows],
                                   residual_prediction={key: col[b]-(col[c]+col[a])/2 for key, col in points.items()},
                                   **{key: (col[c]-col[a])/(c-a) for key, col in points.items()}))
    groups = defaultdict(list)
    for row in values:
        for engine in ("fast", "full"):
            key = "/".join([row["panel"], engine, row["pipe"]])
            groups[key].append(abs(row[engine] - median(row["observed"])))
    summary = {key: dict(n=len(v), mae=mean(v), max=max(v)) for key, v in groups.items()}
    fast_id = digest({f.name: f.read_text() for f in (ROOT / "fast").glob("*.py")})
    return dict(model=model_id(), fast=fast_id, profile=digest(profile), excluded_rows=excluded, summary=summary,
                scope="Mode 2 single TG local and primed only. SCLK/read slopes or SCLK exposure.",
                rows=values)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="*", type=Path)
    parser.add_argument("-o", type=Path, required=True)
    args = parser.parse_args()
    save(args.o, comparison(load(), args.folders))
