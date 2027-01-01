"""Read-only validation of post-delivery crossover runs. No kernel generation."""
import argparse
import json
from itertools import combinations
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from asm_opt.core import read, require, sha
from asm_opt.micro.feedback import paired
from S5_isaOpt import workpoint
from S5_isaOpt.diagnostics.online_report import replay_samples


def bind(directory, online, batch, row):
    require(batch.isdecimal() and len(row["id"]) == 64
            and all(x in "0123456789abcdef" for x in row["id"]), "invalid crossover ID")
    archive = online / batch / "audit"
    files = read(archive / "manifest.json")["files"]

    def verified(name):
        require(sha(archive / name) == files[name], "changed archive " + name)
        return read(archive / name)

    summary = verified("summary.json")
    checkpoint = verified("evidence/checkpoint.json")
    require(summary["winner"] == row["id"], "not the archived winner")
    for name in sorted(checkpoint["steps"]):
        if name.startswith("round-") and Path(name).name == name:
            rec = verified("evidence/" + name)
            if row in [rec["base"], *rec["rows"]]:
                break
    else:
        raise ValueError("missing measured winner")
    require(sha(archive / "recommended.s") == files["recommended.s"] == row["source_sha256"],
            "unbound source")
    for suffix, key in ((".s", "source_sha256"), (".co", "plain_sha256"), (".clock.co", "clock_sha256")):
        require(sha(directory / (row["id"] + suffix)) == row[key], "changed " + suffix)
    return checkpoint["context"]["config"]["policy"]


def compare_panel(samples, policy):
    require(len(samples) == 4 and all(len(arm) == policy["confirm_pairs"] for arm in samples),
            "missing crossover arm or block")
    for arm in samples:
        require(all(a["position"] + b["position"] == len(samples) - 1
                    for a, b in zip(arm[::2], arm[1::2], strict=True)), "unbalanced pairs")

    def comparison(a, b):
        x, y = samples[a], samples[b]
        d = paired([v["p50"] for v in x], [v["p50"] for v in y], policy)
        return workpoint.corroborate(d, x, y, policy)

    aa = [workpoint.aa_ok(comparison(k, k + 1)) for k in (0, 2)]
    matched = all(workpoint.comparable(x, y) for x, y in combinations(samples, 2))
    checks = [comparison(i, i + 2) for i in (0, 1)]
    return dict(aa=aa, comparable=matched, pairs=[
        dict(cycles=d["verdict"], outer=d["outer"]["verdict"]) for d in checks])


def recorded_protocols(context):
    """Archives predating explicit provenance always contained both panels."""
    current = {"short": workpoint.SHORT_AUTO}
    legacy = dict(current, long=workpoint.AUTO)
    if "manifests" not in context:
        require("protocols" not in context, "missing crossover provenance")
        return legacy
    modes = context.get("protocols")
    require(modes in (current, legacy) and
            context.get("order") in ([["short"]] if modes == current else
                                     [["short", "long"], ["long", "short"]]),
            "crossover protocol drift")
    return current if modes == current else legacy


def audit(directory, online):
    context = read(directory / "context.json")
    modes = recorded_protocols(context)
    rows = context["rows"]
    require(context["arms"] == [0, 0, 1, 1] and context["panels"] == 2 and len(rows) == 2
            and len(set(context["seeds"])) == len(context["seeds"]) == 2
            and all(rows[0][k] == rows[1][k] for k in ("m", "n", "k", "clock", "rotation", "waves")),
            "unmatched crossover inputs")
    if "manifests" in context:
        require(all(b.isdecimal() for b in context["batches"])
                and context["manifests"] == [sha(online / b / "audit/manifest.json")
                                             for b in context["batches"]]
                and context["host_sha256"] == sha(directory / "clock"),
                "crossover provenance drift")
    policies = [bind(directory, online, b, r) for b, r in zip(context["batches"], rows, strict=True)]
    require(policies[0] == policies[1], "different statistical policies")
    policy = dict(policies[0], confirm_pairs=context["blocks"])
    results = dict(scope="post-delivery diagnosis only", batches=context["batches"],
                   context=sha(directory / "context.json"), co=[r["plain_sha256"] for r in rows],
                   blocks=context["blocks"], reps=context["reps"], policy=policy, protocols={})
    flops = 2 * rows[0]["m"] * rows[0]["n"] * rows[0]["k"]
    paired_inputs = None
    for name, mode in modes.items():
        panels = []
        stamps = []
        with TemporaryDirectory() as folder:
            for i in range(context["panels"]):
                panel = (directory / f"{name}-{i}").resolve()
                (Path(folder) / f"panel{i}").symlink_to(panel, target_is_directory=True)
                stamps.append(sha(panel / "samples.json"))
                panels.append(dict(samples=read(panel / "samples.json")))
                require(all(s["point"]["copies"] == rows[0]["rotation"]["copies"]
                            for arm in panels[-1]["samples"] for s in arm), "rotation drift")
            cfg = dict(protocol=mode, dispatch_guard=True, final_reps=context["reps"])
            replay_samples(Path(folder), ".", panels, cfg, waves=rows[0]["waves"])
        keys = [[(r["seed"], r["offset"], r["position"]) for r in arm]
                for p in panels for arm in p["samples"]]
        require(paired_inputs is None or keys == paired_inputs, "cross-protocol pairing drift")
        paired_inputs = keys
        checks = [compare_panel(p["samples"], policy) for p in panels]
        stable = all(workpoint.comparable(*arms)
                     for arms in zip(*(p["samples"] for p in panels), strict=True))
        admitted = stable and all(c["comparable"] and all(c["aa"]) for c in checks)
        metrics = []
        for i in range(len(rows)):
            arm = [s for p in panels for j, a in enumerate(context["arms"])
                   if a == i for s in p["samples"][j]]
            cycles = median(s["p50"] for s in arm)
            ns = median(s["point"]["outer_ns"] for s in arm)
            metrics.append(dict(cycles=cycles, outer_ns=ns, nominal=flops * rows[i]["clock"]/1e6/cycles,
                                outer_tflops=flops/1e3/ns,
                                effective_mhz=median(s["point"]["effective_mhz"] for s in arm)))
        results["protocols"][mode] = dict(metrics=metrics, panels=checks, samples=stamps, stable=stable,
                                         comparable=admitted)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--online", type=Path, default=Path("S5_isaOpt/out/online"))
    args = parser.parse_args()
    result = audit(args.directory, args.online)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    if not all(r["comparable"] for r in result["protocols"].values()):
        raise SystemExit("Crossover is diagnostic only: unstable controls or working points")


if __name__ == "__main__":
    main()
