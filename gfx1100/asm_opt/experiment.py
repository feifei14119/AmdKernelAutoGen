"""Immutable inputs, replay, isolated attempts and fixed-sample comparisons."""

import json
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import comparison, harness
from .advisor import RecordedAdvisor
from .analysis import dependencies
from .core import (
    API,
    ROOT,
    canonical,
    digest,
    event,
    guard,
    new,
    read,
    require,
    safe,
    save,
    sha,
    snapshot,
)
from .frontend import parse
from .models import NullModel, SteadyModel
from .plugin import contract, load
from .reorder import edit, verify
from .search import search


def version():
    return digest(
        {
            str(p.relative_to(ROOT)): sha(p)
            for p in sorted([*ROOT.glob("*.py"), *ROOT.glob("plugin/*.py")])
        }
    )


def resolve_plugin(spec):
    return spec if spec == "generic" else str(Path(spec).resolve())


def start(args):
    seed = args.seed.resolve()
    spec = resolve_plugin(args.plugin)
    parent = None
    if args.parent_run:
        pm, _, _, _, _, src, _ = replay_data(args.parent_run, args.parent_variant)
        require(spec == pm["plugin"], "parent plugin mismatch")
        for key, value in pm["context"].items():
            if value:
                obj = value if key == "candidate" else Path(value)
                require(getattr(args, key) in (None, obj), "parent context mismatch")
                setattr(args, key, obj)
        require(src.encode() == seed.read_bytes(), "parent seed mismatch")
        parent = {
            "run": str(args.parent_run.resolve()),
            "variant": args.parent_variant,
            "manifest": digest(pm),
        }
    protected = [seed]
    for ancestor in seed.parents:
        if ancestor.name == "asm":
            protected.append(ancestor)
            break
    if args.protect:
        protected.extend(p.resolve() for p in args.protect)
    for item in (args.model, args.advisor, args.baseline, args.plan):
        if item:
            protected.append(item.resolve())
    for p in protected:
        require(not args.out.resolve().is_relative_to(p), "output inside input")
    with guard(protected) as inputs:
        root = new(args.out)
        event(root, "start", inputs=inputs)
        try:
            plugin, ph = load(spec)
            raw = seed.read_bytes()
            source = raw.decode()
            (root / "seed.s").write_bytes(raw)
            p = parse(source)
            context = {
                "plan": str(args.plan.resolve()) if args.plan else None,
                "candidate": args.candidate,
                "baseline": str(args.baseline.resolve()) if args.baseline else None,
            }
            if any(context.values()) or hasattr(plugin, "identify"):
                require(hasattr(plugin, "identify"), "operator inputs require plugin.identify")
                plugin.identify(p, context)
            groups, extra = contract(plugin, p)
            graph = dependencies(p, extra)
            model = SteadyModel(args.model) if args.model else NullModel()
            config = {
                "level": args.level,
                "width": args.width,
                "budget": args.budget,
                "seed": args.random_seed,
                "region": args.region,
                "proposal_limit": args.proposal_limit,
                "allow_waits": args.allow_redundant_vm_wait,
            }
            if config["allow_waits"]:
                require(
                    spec == "generic" and args.level == "L2" and not args.plan,
                    "wait relaxation only available to generic L2 without design obligations",
                )
            symbols = re.findall(r"^\s*\.globl\s+(\S+)", source, re.MULTILINE)
            symbol = args.symbol or (symbols[0] if len(symbols) == 1 else None)
            require(not symbol or symbol in p.labels, "missing entry label")
            save(
                root / "advisor_context.json",
                {
                    "level": args.level,
                    "budget": args.budget,
                    "regions": graph["regions"],
                    "groups": groups,
                    "plugin": plugin.name,
                    "operator": plugin.advisor_context(p)
                    if hasattr(plugin, "advisor_context")
                    else {},
                    "allowed": [
                        "move_before",
                        "move_after",
                        "swap",
                        "hoist",
                        "sink",
                        "schedule_region",
                        "permute",
                    ]
                    + (["split_group", "interleave"] if args.level == "L2" else []),
                },
            )
            state = {
                "api": API,
                "engine": version(),
                "plugin": spec,
                "plugin_sha256": ph,
                "inputs": inputs,
                "context": context,
                "target": args.target,
                "symbol": symbol,
                "source": sha(seed),
                "parent": parent,
                "model": model.identity,
                "config": config,
                "python": sys.version,
                "argv": sys.argv,
            }
            save(root / "analysis.json", dict(code=p.code, labels=p.labels, groups=groups, **graph))
            save(root / "mapping.json", plugin.mapping(p) if hasattr(plugin, "mapping") else {})
            archive = {
                "archive": {},
                "rejected": [],
                "selected": [],
                "coverage": [],
                "attempted": 0,
                "stopped": "analysis",
            }
            if args.command == "tune":
                advisor = RecordedAdvisor(args.advisor) if args.advisor else None
                if advisor:
                    save(root / "advisor.json", advisor.records)
                archive = search(p, graph, groups, plugin, model, config, advisor)
            save(root / "search.json", archive)
            for key in archive["selected"]:
                row = archive["archive"][key]
                path = new(root / "candidates" / key)
                src = p.render(row["order"], row["fixes"])
                require(digest(src.encode()) == key, "candidate digest")
                (path / "kernel.s").write_text(src)
                save(path / "moves.json", row)
            state["artifacts"] = {
                name: sha(root / name)
                for name in (
                    "analysis.json",
                    "mapping.json",
                    "search.json",
                    "seed.s",
                    "advisor_context.json",
                )
            }
            save(root / "manifest.json", state)
            event(root, "ready", manifest=digest(state))
            return {
                "run": str(root),
                "instructions": len(p.code),
                "regions": len(graph["regions"]),
                "selected": archive["selected"],
                "legal": len(archive["archive"]),
                "status": "PENDING",
            }
        except Exception as e:
            event(root, "INVALID", reason=str(e))
            raise


def manifest(root):
    m = read(root / "manifest.json")
    events = [json.loads(s) for s in (root / "ledger.jsonl").read_text().splitlines()]
    require(
        any(e.get("stage") == "ready" and e.get("manifest") == digest(m) for e in events),
        "manifest changed",
    )
    require(m["api"] == API and m["target"] == "gfx1100", "incompatible manifest")
    for name, h in m["artifacts"].items():
        require(sha(root / name) == h, "artifact changed: " + name)
    return m


def replay_data(root, variant):
    m = manifest(root)
    require(m["engine"] == version(), "engine changed, create new run")
    require(all(snapshot(k) == h for k, h in m["inputs"].items()), "input changed")
    plugin, h = load(m["plugin"])
    require(h == m["plugin_sha256"], "plugin changed")
    p = parse((root / "seed.s").read_bytes().decode())
    if hasattr(plugin, "identify"):
        plugin.identify(p, m["context"])
    groups, extra = contract(plugin, p)
    graph = dependencies(p, extra)
    require(
        digest(
            (canonical(dict(code=p.code, labels=p.labels, groups=groups, **graph)) + "\n").encode()
        )
        == m["artifacts"]["analysis.json"],
        "graph drift",
    )
    level = m["config"]["level"]
    if variant == "baseline":
        actions = []
    else:
        archive = read(root / "search.json")["archive"]
        require(variant in archive, "unknown variant")
        actions = archive[variant]["actions"]
    order, fixes = edit(len(p.code), actions, level, groups)
    verify(p, graph, order, groups, level, fixes, m["config"]["allow_waits"])
    source = p.render(order, fixes)
    require(
        digest(source.encode()) == (m["source"] if variant == "baseline" else variant),
        "replay mismatch",
    )
    return m, p, order, fixes, plugin, source, graph


def replay(args):
    m, _p, order, fixes, _, source, _ = replay_data(args.run, args.variant)
    dest = new(args.out)
    (dest / "kernel.s").write_bytes(source.encode())
    save(dest / "replay.json", {"manifest": digest(m), "order": order, "fixes": fixes})
    return {"output": str(dest), "source_sha256": sha(dest / "kernel.s")}


def attempt(root, variant, kind):
    base = safe(root / "attempts" / variant)
    base.mkdir(exist_ok=True, parents=True)
    return Path(tempfile.mkdtemp(dir=base, prefix=f"{time.time_ns()}-{kind}-"))


def evaluator(args, m, plugin, path):
    if args.evaluator:
        require(
            args.elements is not None and args.elements > 0,
            "--elements must specify full verification count",
        )
        return harness.External(args.evaluator, m["symbol"], args.device, path, args.elements)
    require(hasattr(plugin, "make_evaluator"), "explicit evaluator required")
    return plugin.make_evaluator(m, path, args.device)


def evaluate(args):
    root = safe(args.run)
    m, p, order, fixes, plugin, source, _graph = replay_data(root, args.variant)
    symbol = m["symbol"]
    require(symbol, "no kernel entry")
    path = attempt(root, args.variant, "evaluate")
    event(root, "begin_evaluation", variant=args.variant, attempt=path.name)
    result = {
        "variant": args.variant,
        "manifest": digest(m),
        "attempt": path.name,
        "status": "INVALID",
    }
    try:
        base = harness.build(path / "original", p.source, symbol, list(range(len(p.code))))
        compiled = harness.build(path / "candidate", source, symbol, order)
        harness.check_binary(base, compiled, fixes)
        if args.variant == "baseline":
            require(base["co"] == compiled["co"], "zero-transform CO mismatch")
        result.update(co=compiled["co"], original_co=base["co"], status="COMPILED")
        if not args.compile_only:
            require(args.rounds >= 0 and args.repeats > 0, "invalid timing parameters")
            ev = evaluator(args, m, plugin, path)
            co = path / "candidate/kernel.co"
            identity = ev.identity
            result["repeats"] = args.repeats
            if args.variant != "baseline":
                baseline = ev.verify(path / "original/kernel.co")
                require(
                    baseline["co_sha256"] == base["co"] and baseline["verified"] > 0,
                    "baseline verification",
                )
                save(path / "original/verify.json", baseline)
            verified = ev.verify(co)
            require(
                verified["co_sha256"] == sha(co) == compiled["co"] and verified["verified"] > 0,
                "verification identity",
            )
            save(path / "verify.json", verified)
            result["verification_sha256"] = sha(path / "verify.json")
            result.update(
                status="VERIFIED",
                evaluator=identity,
                device=args.device,
                elements=verified["verified"],
            )
            if args.rounds:
                times = []
                for _ in range(args.rounds):
                    require(sha(co) == compiled["co"], "stale CO")
                    times.append(ev.measure(co, args.repeats))
                save(
                    path / "bench.json",
                    {"co": compiled["co"], "samples_us": times, "repeats": args.repeats},
                )
                result["samples_us"] = times
            if args.trace:
                require(sha(co) == compiled["co"], "CO changed before trace")
                capture = ev.capture(co, compiled["pcs"])
                require(capture["co_sha256"] == compiled["co"], "trace CO mismatch")
                save(path / "ttrace.json", capture)
                result["complete_waves"] = capture["trace"]["complete"]
                require(result["complete_waves"] > 0, "no mapped complete waves")
                if hasattr(plugin, "diagnostics"):
                    save(
                        path / "diagnostics.json",
                        plugin.diagnostics(capture["trace"], read(root / "mapping.json")),
                    )
            require(sha(co) == compiled["co"], "CO changed")
        result["evidence"] = {
            name: sha(path / name)
            for name in (
                "bench.json",
                "ttrace.json",
                "verify.json",
                "candidate/build.json",
                "original/build.json",
            )
            if (path / name).is_file()
        }
        save(path / "result.json", result)
        event(root, "evaluation", **result)
        return result
    except Exception as e:
        result.update(status="INVALID", reason=str(e))
        save(path / "result.json", result)
        event(root, "evaluation", **result)
        raise


def confirmed_input(root, variant, name, m):
    require(name and Path(name).name == name, "specific attempt required")
    path = safe(root / "attempts" / variant / name)
    result = read(path / "result.json")
    require(
        result["status"] == "VERIFIED"
        and result["variant"] == variant
        and result["manifest"] == digest(m)
        and result["attempt"] == name,
        "unverified attempt",
    )
    co = path / "candidate/kernel.co"
    registered = (json.loads(s) for s in (root / "ledger.jsonl").read_text().splitlines())
    require(
        any(e.get("stage") == "evaluation" and e == e | result for e in registered),
        "unregistered verification",
    )
    require(
        sha(path / "verify.json") == result["verification_sha256"], "verification record changed"
    )
    require(sha(co) == result["co"] == read(path / "verify.json")["co_sha256"], "CO mismatch")
    return co, result


def confirm(args):
    root = safe(args.run)
    m, _, _, _, plugin, _, _ = replay_data(root, args.variant)
    policy = read(args.policy)
    comparison.validate(policy)
    a, ar = confirmed_input(root, "baseline", args.reference, m)
    b, br = confirmed_input(root, args.variant, args.attempt, m)
    path = attempt(root, args.variant, "confirm")
    ev = evaluator(args, m, plugin, path)
    require(ar["co"] == br["original_co"], "baseline CO differs between attempts")
    require(
        ar["device"] == br["device"] == args.device
        and ar["evaluator"] == br["evaluator"] == ev.identity
        and ar["elements"] == br["elements"] == args.elements,
        "incompatible evaluations",
    )
    n = policy["confirm_pairs"]
    sequence = [i % 2 for i in range(n)]
    random.Random(policy["seed"]).shuffle(sequence)
    frozen = {
        "policy": policy,
        "sequence": sequence,
        "repeats": args.repeats,
        "reference": ar,
        "candidate": br,
    }
    save(path / "policy.json", frozen)
    # Reserve family-wide confirmation before sampling. Never recycle failures.
    family = safe(root / "confirmations")
    family.mkdir(exist_ok=True)
    import fcntl

    with (family / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        frozen_policy = family / "policy.json"
        if frozen_policy.exists():
            require(read(frozen_policy) == policy, "policy differs from frozen family")
        else:
            save(frozen_policy, policy)
    for i in range(policy["max_confirmations"]):
        try:
            with (family / str(i)).open("x") as f:
                f.write(str(path))
            break
        except FileExistsError:
            continue
    else:
        raise ValueError("confirmation budget exhausted")
    event(root, "confirm_start", attempt=path.name, policy=digest(frozen))
    pairs = []
    for j, reverse in enumerate(sequence):
        pair = [None, None]
        for side in (reverse, 1 - reverse):
            co, r = [(a, ar), (b, br)][side]
            require(sha(co) == r["co"], "changed after verification")
            pair[side] = ev.measure(co, args.repeats)
        pairs.append(pair)
        event(path, "pair", index=j, pair=pair)
    result = dict(
        **comparison.compare(pairs, policy),
        variant=args.variant,
        pairs=pairs,
        attempt=path.name,
        reference=args.reference,
        candidate=args.attempt,
        policy=digest(frozen),
    )
    save(path / "comparison.json", result)
    event(root, "confirm_end", **result)
    return result


def batch(args):
    """Evaluate the frozen shortlist. Never rank different workloads together."""
    import copy
    from statistics import median

    root = safe(args.run)
    manifest(root)
    selected = read(root / "search.json")["selected"]
    path = new(root / "batches" / str(time.time_ns()))
    save(path / "queue.json", ["baseline", *selected])
    results = []
    for key in ["baseline", *selected]:
        item = copy.copy(args)
        item.variant = key
        try:
            outcome = evaluate(item)
        except (ValueError, OSError, KeyError, RuntimeError, subprocess.SubprocessError) as e:
            outcome = {"variant": key, "status": "INVALID", "reason": str(e)}
        results.append(outcome)
        save(path / "results.json", results)
        if key == "baseline" and outcome["status"] == "INVALID":
            break
    measured = [r for r in results if r.get("samples_us") and r["status"] == "VERIFIED"]
    ranked = sorted(measured, key=lambda x: median(x["samples_us"]))
    summary = {
        "path": str(path),
        "attempts": results,
        "screening_order": [r["variant"] for r in ranked],
        "failures": sum(r["status"] == "INVALID" for r in results),
    }
    save(path / "screening.json", summary)
    require(not summary["failures"], f"batch failed, see {path}")
    return summary
