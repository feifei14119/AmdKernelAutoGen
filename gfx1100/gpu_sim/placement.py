"""Operand placement and matrix service intervals, independent of software clients."""

from hashlib import sha256
from collections import defaultdict
from statistics import median
import json


def calibrate(folder):
    """Use the complete four-chain factorial only. Other panels are held out."""
    manifest = json.loads((folder / "manifest.json").read_text())
    if len(manifest) < 3:
        raise ValueError("insufficient placement repetitions")
    runs = []
    fingerprints = set()
    inputs = set()
    for label, meta in sorted(manifest.items()):
        if not label.isdecimal() or meta["kind"] != "operand_layout":
            raise ValueError("invalid placement manifest")
        raw = (folder / f"run{label}.json").read_bytes()
        if sha256(raw).hexdigest() != meta["files"]["operand_layout.json"]:
            raise ValueError("placement evidence changed")
        data = json.loads(raw)
        if (data["waves"], data["mode"], data["unit"]) != (
            4,
            2,
            "GFX SCLK/instruction",
        ):
            raise ValueError("unknown placement scope")
        inputs.add((data["input_sha256"], meta["sources"]["operand_layout.py"]))
        if data["tg"] != 48 or len(inputs) != 1:
            raise ValueError("incompatible placement capture")
        if data["ticks_sha256"] in fingerprints:
            raise ValueError("duplicate placement capture")
        fingerprints.add(data["ticks_sha256"])
        samples = {}
        for r in data["rows"]:
            if r["chains"] != 4 or r["sources"] != [1, 1]:
                continue
            key = tuple(i % 4 for i in r["bases"])
            if len(key) != 3 or key in samples or not 0 < r["cycles"] < 1000:
                raise ValueError("invalid placement sample")
            samples[key] = r["cycles"]
        if len(samples) != 64:
            raise ValueError("incomplete placement factorial")
        runs.append((data["isa"], samples))
    if len({op for op, _ in runs}) != 1:
        raise ValueError("placement ISA mismatch")
    # Reject translations which fail to reproduce the relative residue class.
    observed = defaultdict(set)
    for a, b, c in runs[0][1]:
        t = round(median(s[a, b, c] for _, s in runs))
        observed[(b - a) % 4, (c - a) % 4].add(t)
    if any(len(v) != 1 for v in observed.values()):
        raise ValueError("unproven placement translation")
    values = [[min(observed[b, c]) for c in range(4)] for b in range(4)]
    return {runs[0][0]: dict(mode=2, waves=4, width=8, interval=values)}, manifest


def service(profile, inst, waves, mode, *, groups=1, warnings=None):
    """Sustained service only. Never change result visibility or retire times."""
    fallback = profile["matrix"][inst.op]
    cfg = profile.get("placement", {}).get(inst.op)
    if not cfg or mode != cfg["mode"]:
        return fallback
    # The original 48-TG panel has one group per WGP. A wave count
    # alone cannot identify occupancy or arbitration between groups.
    if groups != 1 or waves != cfg["waves"]:
        if warnings is not None:
            warnings.add("matrix placement outside calibrated residency; using base service")
        return fallback
    n = cfg["width"]
    if (
        len(inst.read) != 3 * n
        or len(inst.write) != n
        or inst.read[2 * n :] != inst.write
    ):
        return fallback
    a, b, c = [int(inst.read[i][1:]) for i in (0, n, 2 * n)]
    if min(abs(a - b), abs(b - c), abs(a - c)) < n:
        return fallback
    return cfg["interval"][(b - a) % 4][(c - a) % 4]
