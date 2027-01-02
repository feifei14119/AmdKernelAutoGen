"""CPU-only controlled replay against the public issue-pair training archive.

Never send holdout outcomes to the hypothesis generator, and never modify a
profile from these exploratory contrasts.
"""
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import process_time_ns


FACTORS = {
    "transition": "the changeover cost between compute and memory issue",
    "dispatch": "the dispatch spacing charged to memory operations",
    "handoff": "the modeled delay from a read request to compute issue",
}
ARMS = ("baseline", *FACTORS)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _archive(root):
    sys.path.insert(0, str(root.resolve() / "gfx1100"))
    from gpu_sim.audit.issue_report import ARCHIVE, evidence, POLICY

    rows, split = evidence(ARCHIVE)
    training = {}
    for row in rows:
        if row["split"] == "train":
            training[row["key"]] = {k: row[k] for k in
                                    ("source", "kind", "order", "wave", "actual", "stable", "split")}
    _require(len(training) == split["train"] > 0, "missing training probes")
    return dict(archive_sha256=hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
                policy=POLICY, training=training)


def _replay(code):
    from gpu_sim.fast import steady

    programs = {"baseline": code}
    for name in FACTORS:
        programs[name] = tuple(replace(op, **{name: 0}) for op in code)
    observations = {}
    for order in (ARMS, ARMS[::-1]):
        for arm in order:
            program = programs[arm]
            start = process_time_ns()
            sample = steady(program)
            elapsed = process_time_ns() - start
            row = observations.setdefault(arm, dict(**sample, cpu_ns=[],
                                          changed=sum(a != b for a, b in zip(code, program, strict=True))))
            _require(all(sample[k] == row[k] for k in sample), "non-repeatable CPU replay")
            row["cpu_ns"].append(elapsed)
    return observations


def _error(row, arm):
    return abs(row["arms"][arm]["period"] / row["actual"] - 1)


def _analyze(rows):
    eligible = [r for r in rows if r["stable"] and all(a["converged"] for a in r["arms"].values())]
    _require(eligible, "no stable, converged matched probes")
    worst = max(eligible, key=lambda r: _error(r, "baseline"))
    candidates = [k for k in FACTORS if worst["arms"][k]["changed"]]
    _require(candidates, "no applicable ablation for worst residual")
    selected = min(candidates, key=lambda k: _error(worst, k))
    others = [r for r in eligible if r is not worst and r["arms"][selected]["changed"]]
    contrasts = []
    for row in others:
        delta = _error(row, "baseline") - _error(row, selected)
        contrasts.append(dict(key=row["key"], reduction=delta))
    exceptions = [c for c in contrasts if c["reduction"] <= 0]
    return dict(
        observation=dict(level="OBSERVED", key=worst["key"], actual_sclk=worst["actual"],
                         predicted_sclk=worst["arms"]["baseline"]["period"],
                         relative_error=_error(worst, "baseline")),
        hypothesis=dict(level="HYPOTHESIS", factor=selected,
                        claim=f"Overestimating {FACTORS[selected]} contributes to the observed residual.",
                        alternatives=[v for k, v in FACTORS.items() if k != selected] +
                                     ["cache residency", "wave arbitration", "clock variation"],
                        selection="largest stable absolute relative error then smallest residual on that probe"),
        experiment=dict(controlled=["ISA", "wave count", "cache scenario", "profile", "loop count"],
                        treatments={k: f"zero only {k} on all compiled ops" for k in FACTORS},
                        orders=[list(ARMS), list(reversed(ARMS))], cpu_unit="process ns",
                        prediction_unit="simulated sclk per iteration", history="public train only"),
        excluded=[r["key"] for r in rows if r not in eligible],
        negative_controls=[r["key"] for r in eligible if not r["arms"][selected]["changed"]],
        contrasts=contrasts, counterexamples=exceptions,
        universal_improvement="REFUTED" if exceptions else "UNRESOLVED",
        hardware=dict(new_measurement=False, root_cause="UNRESOLVED", fix="UNPROVEN",
                      next_test=dict(
                          controls=["equal work", "register footprint", "addresses", "cache preparation",
                                    "dispatch geometry", "verified ISA hashes", "AUTO short warmup"],
                          treatment="Vary spacing at the issue boundary by moving independent ALU work.",
                          outcome="Repeat A/A then A/B and B/A. Compare cycles per iteration and issue gaps.",
                          falsifier="A stable effect opposite to the predicted ordering refutes this explanation.")),
        promote=False)


def _experiment(root):
    archive = _archive(root)
    from gpu_sim.api import model_id
    from gpu_sim.audit.issue_pairs import compiled
    from gpu_sim.profile import load, digest

    profile = load()
    training = archive.pop("training")
    rows = []
    for key, split, src, code in compiled(profile):
        if split != "train":
            continue
        reference = training.pop(key)
        _require(digest(src) == reference["source"], "probe or ISA changed")
        rows.append(dict(key=key, **reference, isa=src, arms=_replay(code)))
    _require(not training, "missing compiled probes")
    return dict(**archive, model=model_id(), profile=digest(profile), rows=rows)


def run(root, out):
    data = _experiment(root)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "research.json").open("x") as stream:
        json.dump(dict(**data, analysis=_analyze(data["rows"])), stream, allow_nan=False, indent=2)


def _verify(data, reference):
    for field in ("archive_sha256", "policy"):
        _require(data[field] == reference[field], "archive or protocol mismatch")
    for field in ("model", "profile"):
        value = data[field]
        _require(isinstance(value, str) and len(value) == 64 and len(bytes.fromhex(value)) == 32,
                 "missing model identity")
    expected = {row["key"]: row for row in reference["rows"]}
    _require(all(data[k] == reference[k] for k in ("profile", "model")),
             "unresolved: no independent replay for this model and profile")
    for row in data["rows"]:
        original = expected.pop(row["key"])
        _require(all(type(row[k]) is type(v) and row[k] == v for k, v in original.items() if k != "arms"),
                 "changed historical measurement")
        _require(hashlib.sha256(json.dumps(row["isa"]).encode()).hexdigest() == original["source"],
                 "ISA mismatch")
        _require(set(row["arms"]) == set(ARMS), "missing control or treatment")
        baseline = row["arms"]["baseline"]
        for name, arm in row["arms"].items():
            _require(type(arm["converged"]) is bool and arm["scope"] == "heuristic"
                     and type(arm["changed"]) is int and 0 <= arm["changed"] < len(row["isa"].splitlines())
                     and len(arm["cpu_ns"]) == 2 and all(type(t) is int and t > 0 for t in arm["cpu_ns"]),
                     "missing replay evidence")
            spans = arm["spans"]
            _require(len(spans) >= 4 and all(type(x) in (int, float) and math.isfinite(x) and x > 0
                                            for x in spans) and median(spans[-3:]) == arm["period"],
                     "invalid simulated period")
            # Wall-independent simulation fields must match the trusted run exactly.
            expected_arm = dict(original["arms"][name], cpu_ns=arm["cpu_ns"])
            _require(json.dumps(arm, sort_keys=True, allow_nan=False) ==
                     json.dumps(expected_arm, sort_keys=True, allow_nan=False),
                     "simulator transcript disagrees with trusted replay")
            if name == "baseline" or not arm["changed"]:
                _require(arm["changed"] == 0 and arm["spans"] == baseline["spans"],
                         "control changed without an intervention")
    _require(not expected and data["analysis"] == _analyze(data["rows"]), "incomplete or altered conclusions")


def validate(out):
    """Decode the original archive again using trusted code outside the candidate."""
    script = Path(__file__).resolve()
    try:
        raw = subprocess.check_output([sys.executable, "-I", "-B", str(script), "--reference"],
                                      cwd=script.parents[2], timeout=60)
        _verify(json.loads((Path(out) / "research.json").read_text()), json.loads(raw))
    except (KeyError, TypeError, OSError, IndexError, OverflowError, subprocess.SubprocessError) as exc:
        raise ValueError(f"invalid research evidence: {exc}") from exc


if __name__ == "__main__":
    if sys.argv[1:] == ["--reference"]:
        print(json.dumps(_experiment(Path(__file__).resolve().parents[2]), allow_nan=False))
    else:
        run(*map(Path, sys.argv[1:]))
