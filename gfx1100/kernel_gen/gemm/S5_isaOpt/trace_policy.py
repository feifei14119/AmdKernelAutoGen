"""Online ATT budget and immutable trace evidence for a single search."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from asm_opt.core import digest, read, require, sha
from asm_opt.harness import inspect_binary
from ttrace_tools import decode
from ttrace_tools import bindings, observations
from asm_opt.trace_feedback import hypotheses, project, stall_chains
from asm_opt.trace_feedback import local_context, parent_constraints, verified_projection


def validate(cfg):
    policy = cfg.get("trace_policy")
    if policy is None:
        return
    require(isinstance(policy, dict) and set(policy) ==
            {"captures", "improvement", "patience", "error", "sites", "proposals", "share"}
            and all(type(policy[k]) is int and policy[k] > 0
                    for k in ("captures", "patience", "sites", "proposals"))
            and all(type(policy[k]) in (float, int) and 0 < policy[k] <= 1
                    for k in ("improvement", "error", "share")), "invalid ATT budget")
    cfg.setdefault("prefetch_workers", 0)
    cfg.setdefault("round_prefetch_workers", 0)


def trigger(policy, records):
    prior = [r["stats"]["capture"] for r in records if "capture" in r["stats"]]
    if not prior:
        return "seed" if records and records[0]["stats"].get("trace_deferred") else "baseline"
    if len(prior) >= policy["captures"]:
        return None
    last = records[-1]
    if any(r.get("advance") and r["increment"] >= policy["improvement"] for r in last["rows"]):
        return "advance"
    if len(records) - prior[-1]["round"] >= policy["patience"]:
        recent = records[-policy["patience"]:]
        if not any(x.get("advance") for r in recent for x in r["rows"]):
            return "plateau"
        if (last["quality"].get("mape") or 0) > policy["error"]:
            return "prediction_error"
    return None


def analyze(folder, base, row, window, *, projection=4):
    co, source = folder / "trace.co", folder / "trace.s"
    require(sha(co) == row["plain_sha256"] and sha(source) == row["source_sha256"],
            "feedback code object drift")
    from asm_opt.frontend import parse
    program = parse(source.read_text())
    size = len(program.code)
    with TemporaryDirectory() as tmp:
        pcs = inspect_binary(Path(tmp), co, row["kernel"], list(range(size)))["pcs"]
    if projection in (3, 4):
        ids = verified_projection(base, pcs, row)
    else:
        ids = bindings(base, pcs, row["order"]) if projection is None else project(base, pcs, row)
    raw = decode(folder / "raw", pcs, row["kernel"])
    observed = observations(raw, ids, window, sha(co), sha(source))
    if projection == 4:
        observed["chains"] = stall_chains(program, raw, ids, window)
    return observed


def capture(space, row, ctx, plan, output, device, reason, rnd, policy):
    from shutil import copyfile
    from tempfile import mkdtemp
    folder = Path(mkdtemp(prefix="feedback-", dir=output))
    for ext, field in (("s", "source_sha256"), ("co", "plain_sha256")):
        path = ctx[0] / (row["id"] + "." + ext)
        require(sha(path) == row[field], "unverified ATT input")
        copyfile(path, folder / ("trace." + ext))
    if reason == "seed":
        original = ctx[0] / (space.base["id"] + ".co")
        require(sha(original) == space.base["plain_sha256"], "original ATT input drift")
        copyfile(original, folder / "base.co")
    root = Path(__file__).resolve().parents[1]
    subprocess.run([root / "S3_asm/run.sh", "ttrace", plan, "--kernel", space.symbol,
                    "--code-object", folder / "trace.co", "--out-dir", folder / "raw",
                    "--json", folder / "receipt.json"], check=True,
                   env=dict(os.environ, HIP_VISIBLE_DEVICES=str(device)))
    receipt = read(folder / "receipt.json")
    require(receipt["symbol"] == space.symbol and receipt["plan_sha256"] == sha(plan),
            "feedback receipt mismatch")
    from asm_opt.frontend import parse
    size = len(parse((folder / "trace.s").read_text()).code)
    clock = space.mapped.doc["attributes"]["clock"]
    window = [clock["start"], clock["stop"] + size - len(space.ids)]
    observation = analyze(folder, ctx[3]["pcs"], row, window)
    # Queue ownership must follow the captured parent, including its control edits.
    hints = hypotheses(space.domain, observation, parent_constraints(space, row),
                       policy["sites"])
    return dict(projection=4, reason=reason, round=rnd, folder=folder.name, receipt=sha(folder / "receipt.json"),
                parent=row["id"], observation=observation, hints=hints)


def guide(space, ctx, plan, out, device, history, records, rnd):
    policy = space.cfg["trace_policy"]
    previous = [r for r in records if r["symbol"] == space.symbol]
    reason = trigger(policy, previous)
    current = next((r for r in reversed(history) if r.get("advance")), space.base)
    fresh = None
    if reason:
        fresh = capture(space, current, ctx, plan, out, device, reason, rnd, policy)
    bind(space, history, latest(previous, fresh))
    return fresh


def latest(previous, fresh=None):
    past = [r["stats"]["capture"] for r in previous if "capture" in r["stats"]]
    if fresh:
        past.append(fresh)
    # Raw observations remain usable for continued controls even when
    # no independent source move is possible.
    if past[-1].get("projection") in (3, 4):
        return past[-1]
    return next((e for e in reversed(past) if e["hints"]), past[-1])


def bind(space, history, evidence):
    """Derive the same continuation in a cold CPU worker and on the GPU host."""
    current = next((r for r in reversed(history) if r.get("advance")), space.base)
    from asm_opt.micro.continuation import supports
    proof = current.get("proof", {})
    controlled = proof.get("control") is not None
    # A stale receipt still identifies the worker input for replay, but
    # must not transfer any hint or position weight to the new champion.
    if evidence["parent"] != current["id"]:
        space.trace_feedback = dict(parent=current["id"], order=current["order"],
                                    receipt=digest(evidence), direct=False, hot={},
                                    hints=[], control=None, expired=True)
        return
    if evidence.get("projection") == 4:
        observed = evidence["observation"]
        # The CPU-only worker has no built baseline. Its identity and the
        # receipt are rechecked on the live host before it can be admitted.
        for attr, key in (("plain_sha256", "co"), ("source_sha256", "source")):
            if attr in current:
                require(current[attr] == observed[key], "trace parent artifact drift")
    direct = ((not controlled or supports(proof)) and
              space.domain.accepts(current["order"]))
    parent = current
    # A loose resource target is only a budget hint. Leave at least
    # half the local quota available when measured throughput is low.
    floor = current.get("model_assessment", {}).get("model_floor")
    cycles = current.get("cycles")
    scale = max(.5, min(1., floor / cycles)) if floor and cycles else 1.
    space.trace_feedback = dict(scale=scale, direct=direct, hot=local_context(current, evidence),
                                order=parent["order"], parent=parent["id"],
                                control=current if direct and controlled else None,
                                hints=evidence["hints"], receipt=digest(evidence))


def audit(root, context, rounds):
    """Replay capture triggers, parent lineage and raw events from the archive."""
    from collections import defaultdict
    policy = context["config"].get("trace_policy")
    if not policy:
        return
    history, latest, originals = defaultdict(list), {}, {}
    for rec in rounds:
        s, stats = rec["symbol"], rec["stats"]
        if stats.get("trace_deferred"):
            require(context["config"].get("periodic_seeds", 0) > 0
                    and "periodic" in stats and not history[s] and rec["round"] == 0 and "capture" not in stats
                    and "trace" not in stats and not any(
                        r.get("action", {}).get("mechanism") == "trace_move"
                        for r in rec["rows"]), "invalid trace deferral")
            history[s].append(rec)
            continue
        request = trigger(policy, history[s])
        evidence = stats.get("capture")
        require(bool(request) == bool(evidence), "trace trigger drift")
        if evidence:
            row = next((r for prev in reversed(history[s]) for r in reversed(prev["rows"])
                        if r.get("advance")), rec["base"])
            require(evidence["parent"] == row["id"] and evidence["reason"] == request
                    and evidence["round"] == rec["round"], "trace lineage drift")
            name = evidence["folder"]
            require(Path(name).name == name and name.startswith("feedback-"), "bad trace path")
            folder = root / name
            require(sha(folder / "receipt.json") == evidence["receipt"], "trace receipt drift")
            if request == "seed":
                base = history[s][0]["base"]
                require(sha(folder / "base.co") == base["plain_sha256"], "original ATT drift")
                with TemporaryDirectory() as tmp:
                    originals[s] = inspect_binary(Path(tmp), folder / "base.co", base["kernel"],
                                                  base["order"])["pcs"]
            if request == "baseline":
                with TemporaryDirectory() as tmp:
                    originals[s] = inspect_binary(Path(tmp), folder / "trace.co", row["kernel"],
                                                  row["order"])["pcs"]
            observed = evidence["observation"]
            require(analyze(folder, originals[s], row, observed["window"], projection=evidence.get("projection")) == observed,
                    "trace projection drift")
            if (evidence.get("projection") in (None, 3, 4) or evidence["hints"]
                    or not latest.get(s, {}).get("hints")):
                latest[s] = evidence
        log = stats["trace"]
        require(log["receipt"] == digest(latest[s]) and log["proposed"] <= policy["proposals"],
                "trace proposal drift")
        if latest[s].get("projection") == 4:
            current = next((x for prev in reversed(history[s]) for x in reversed(prev["rows"])
                            if x.get("advance")), rec["base"])
            if current["id"] != latest[s]["parent"]:
                require(not any(log.get(key) for key in ("proposed", "reserved", "selected", "compared"))
                        and not any(row.get("trace_weight") for row in rec["rows"]),
                        "expired feedback influenced search")
        for row in rec["rows"]:
            if row.get("action", {}).get("mechanism") == "trace_move":
                action = row["action"]
                require(action["observation"] in latest[s]["hints"], "unbound trace move")
                if latest[s].get("projection") == 4:
                    from asm_opt.trace_feedback import counterfactual
                    parent = next((x for prev in reversed(history[s])
                                   for x in reversed(prev["rows"]) if x.get("advance")), rec["base"])
                    require(row["parent"] == latest[s]["parent"] == parent["id"],
                            "unbound trace parent")
                    comparison = counterfactual(parent, row, proxy=stats["model_scope"]["shared_simd_proxy"])
                    require(action.get("counterfactual") == comparison, "trace comparison drift")
                if "trace_edits" in action:
                    edits = action["trace_edits"]
                    parent = next((x for prev in reversed(history[s])
                                   for x in reversed(prev["rows"]) if x.get("advance")), rec["base"])
                    require(row["parent"] == latest[s]["parent"] == parent["id"] and
                            len(edits) > 1 and edits[0]["observation"] == action["observation"],
                            "invalid compound trace lineage")
                    order = parent["order"].copy()
                    for edit in edits:
                        require(edit["observation"] in latest[s]["hints"], "unbound compound move")
                        start = order.index(edit["moved"])
                        order.insert(start + edit["delta"], order.pop(start))
                    require(order == row["order"], "compound trace order drift")
        history[s].append(rec)


def summary(rounds):
    from collections import Counter
    counts = Counter()
    for rec in rounds:
        stats = rec["stats"]
        if "trace" not in stats:
            continue
        capture = stats.get("capture")
        if capture:
            counts[capture["reason"]] += 1
            counts["waves"] += len(capture["observation"]["waves"])
            if capture.get("projection") == 4:
                counts["critical_hints"] += sum(bool(h.get("critical_ticks")) for h in capture["hints"])
        for key in ("compared", "predicted_faster"):
            if key in stats["trace"]:
                counts[key] += stats["trace"][key]
        trials = [r for r in rec["rows"] if r.get("action", {}).get("mechanism") == "trace_move"]
        counts.update(proposed=stats["trace"]["proposed"], selected=stats["trace"]["selected"],
                      measured=len(trials), promoted=sum(bool(r.get("advance")) for r in trials))
    return dict(counts)
