"""Portable baseline contract, ranking, inventory and verification."""

import shutil
from collections import defaultdict
from math import isfinite
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from asm_opt.core import digest, read, require, save, sha
from workflow import clean
from workflow.result_portal import flat_isa, install

SCHEMA = "gemm-offline/3"
RANKING = "steady_flop_per_sclk"


def wave_contract(plan):
    """Retain the scalar for uniform jobs. Mixed jobs bind each queued entry."""
    by_symbol = {row["symbol"]: row["model"]["threads"] for row in plan["candidates"]}
    waves = {}
    for symbol in plan["validation_order"]:
        threads = by_symbol[symbol]
        require(type(threads) is int and 0 < threads <= 1024 and threads % 32 == 0,
                "invalid wave32 launch width")
        waves[symbol] = threads // 32
    if len(set(waves.values())) == 1:
        return next(iter(waves.values()))
    return waves


def rate(problem, cycles):
    """Full-grid GEMM FLOP/sclk, valid for a single resident round."""
    if cycles is None:
        return None
    require(isfinite(cycles) and cycles > 0, "invalid sclk/K")
    return 2 * problem["m"] * problem["n"] / cycles


def throughput(item):
    value = item.get("flop_per_sclk")
    return f"{value:.3f}" if value is not None else "—"


def score(item):
    # Original v3 archives predate cross-shape ranking. They are accepted
    # only for a single M,N per group, where ordering by cycles is equivalent.
    if "flop_per_sclk" in item:
        return item["flop_per_sclk"]
    return -item["sclk_per_k"]


def alternatives(b, rows):
    folder = Path("candidates") / b.cand["symbol"]
    for row in rows:
        prediction = row["prediction"]
        yield dict(
            symbol=b.cand["symbol"],
            variant=row["id"],
            parent=row["parent"],
            stage=row["stage"],
            family=row["family"],
            source=str(folder / row["source"]),
            source_sha256=row["source_sha256"],
            sclk_per_k=prediction.get("sclk_per_k"),
            flop_per_sclk=rate(b.cand["problem"], prediction.get("sclk_per_k")),
            max_clause=max((x["count"] for x in row["proof"].get("clauses", [])), default=0),
            control=row["proof"].get("control"),
            scope=prediction.get("scope"),
            interleaving=row["interleaving"],
            sensitivities={
                name: max(v["sclk_per_k"] for v in values)
                for name in ("alternate_cache", "ordered_lds_dispatch")
                if (values := [p["scenarios"][name] for p in prediction.get("paths", [])])
                and prediction.get("sclk_per_k") is not None
                and all(v["converged"] for v in values)
            },
            reason=prediction.get("reason"),
        )


def rank(rows):
    scored = [x for x in rows if x["sclk_per_k"] is not None]
    # Exact model ties prefer the smallest transformation. No empirical error bound.
    return sorted(
        scored,
        # Preserve ASM generation order within each design on equal scores,
        # matching the parent selected by asm.static_search.
        key=lambda x: (
            -score(x),
            x["stage"] == "isa_opt",
            x["parent"] is not None,
            x["symbol"],
            x["source"] if x["stage"] == "isa_opt" else "",
        ),
    )


def controls(own):
    """Pair the longest emitted clause with its exact unhinted control.
    Also preserve every burst family irrespective of the simulator's ordering.
    """
    clauses = [r for r in own if r.get("max_clause")]
    if clauses:
        longest = max(r["max_clause"] for r in clauses)
        pool = [r for r in clauses if r["max_clause"] == longest]
        marked = (rank(pool) or pool)[0]
        plain = [x for x in own if x["variant"] == marked["control"] and not x.get("max_clause")]
        require(len(plain) == 1, "missing unhinted control")
        yield f"S_CLAUSE × {longest}", marked
        yield "同序无提示", plain[0]
    for row in own:
        if row["family"].startswith(("burst_", "vm_drain", "vm_partial")):
            yield row["family"], row


def mixes(own):
    return [x for x in own if x["stage"] == "isa_opt" and any(x.get("interleaving", {}).values())]


def explain(own):
    l2 = [r for r in own if r["stage"] == "isa_opt"]
    if not l2:
        return "无 isa_opt 变体"
    mixed = mixes(own)
    base = rank([r for r in own if r["stage"] != "isa_opt"])
    scored = rank(l2)
    if not scored:
        reason = "isa_opt 未评分"
    elif not base or scored[0]["sclk_per_k"] < base[0]["sclk_per_k"]:
        reason = "isa_opt 最优"
    elif scored[0]["sclk_per_k"] == base[0]["sclk_per_k"]:
        reason = "同分，保留较早阶段"
    else:
        reason = "isa_opt 模拟用时更长"
    return f"isa_opt 稳态 LDS/WMMA 穿插 {len(mixed)}/{len(l2)}，{reason}"


def publish(batch):
    """Mirror an immutable batch at result/offline without modifying the batch."""
    dest = batch.parent.parent
    require(dest == clean.ROOT / "S5_isaOpt/out/offline" and batch.parent.name == "history", "bad batch path")
    s = verify(batch)
    if (dest / "manifest.json").is_file():
        require(inventory(dest) == read(dest / "manifest.json")["files"], "damaged previous delivery")
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "offline"
        shutil.copytree(batch, stage)
        if not (stage / "summary.md").is_file():
            export(stage, s, read(stage / "alternatives.json"))
        verify(stage)
        install(stage, dest)


def export(root, summary, items):
    from S7_report.offline import page, write_summary

    if summary["until"] == "isa_opt":
        # Keep the proof records tied to the structured ASM. All final exports,
        # including handoff paths and unranked fallbacks, use its flat twin.
        summary["kernel_format"] = "flat"
        items = [dict(item) for item in items]
        for item in items:
            if item["stage"] == "asm":
                src = Path(item["source"])
                require(sha(root / src) == item["source_sha256"], "ASM source drift")
                flat = src if src.name.endswith(".flat.s") else src.with_suffix(".flat.s")
                item.update(source=str(flat), source_sha256=sha(root / flat))
    summary["ranking"] = RANKING
    groups = defaultdict(list)
    for item in items:
        groups[item["group"]].append(item)
    picks = []
    queue = []
    if summary["until"] == "asm":
        (root / "kernels").mkdir(exist_ok=True)
        queue = [item["source"] for item in items]
        groups.clear()
    for group, rows in groups.items():
        ranked = rank(rows)
        selected = ranked[0] if ranked else next(x for x in rows if x["stage"] == "asm")
        label = "recommended" if ranked else "fallback"
        dst = root / "kernels" / group / (label + ".s")
        dst.parent.mkdir(parents=True, exist_ok=True)
        copyfile(root / selected["source"], dst)
        ties = [x["source"] for x in ranked if score(x) == score(selected)]
        picks.append(
            dict(
                **selected,
                label=label,
                file=str(dst.relative_to(root)),
                ties=ties,
                top3=[x["source"] for x in ranked[:3]],
            )
        )
        queue.extend([selected["source"], *ties])
        for symbol in sorted({x["symbol"] for x in rows}):
            own = [x for x in rows if x["symbol"] == symbol]
            best = rank(own)
            queue.append(own[0]["source"])
            queue.extend(row["source"] for _, row in controls(own))
            if best:
                queue.extend([best[0]["source"], best[-1]["source"]])
            mixed = mixes(own)
            if mixed:
                queue.append((rank(mixed) or mixed)[0]["source"])
            for scenario in ("alternate_cache", "ordered_lds_dispatch"):
                valid = [x for x in own if scenario in x.get("sensitivities", {})]
                if valid:
                    queue.append(min(valid, key=lambda x: x["sensitivities"][scenario])["source"])
            queue.extend(x["source"] for x in own if x["family"] == "joint_dag")
    if picks:
        # Prefer directly modeled paths over a homogeneous-wave proxy. Do not
        # compare cycles across assumptions. A scored choice beats a fallback.
        default = min(
            picks,
            key=lambda x: (x["label"] == "fallback", not x["group"].startswith("single-path")),
        )
        summary["default_group"] = default["group"]
        copyfile(root / default["file"], root / (default["label"] + ".s"))
    summary.update(recommendations=picks, variants=len(items), scored=len(rank(items)))
    write_summary(root, summary, items)
    save(root / "alternatives.json", items)
    save(root / "summary.json", summary)
    save(
        root / "handoff.json",
        dict(
            kind="offline_proposal",
            requires_gpu_validation=True,
            priority=list(dict.fromkeys(queue)),
            all_variants="alternatives.json",
            summary_sha256=sha(root / "summary.json"),
        ),
    )
    page(root, summary, items)
    if items:
        save(
            root / "manifest.json",
            dict(
                schema=SCHEMA,
                kind="offline_proposal",
                files=inventory(root),
                kernel_format=summary.get("kernel_format"),
            ),
        )


def inventory(root):
    result = {}
    for child in root.iterdir():
        require(not child.is_symlink(), "symlink in bundle")
        if child.name == "history" and root.name == "offline" and child.is_dir():
            continue
        for path in child.rglob("*") if child.is_dir() else (child,):
            require(not path.is_symlink(), "symlink in bundle")
            if path.is_file() and path != root / "manifest.json":
                result[str(path.relative_to(root))] = sha(path)
    return result


def verify(root):
    manifest = read(root / "manifest.json")
    require(
        manifest["schema"] == SCHEMA and manifest["kind"] == "offline_proposal",
        "GPU-verified HIP/ASM package required, run offline fresh --gpu",
    )

    def winner_of(rows):
        require(all(x["stage"] in {"asm", "isa_opt"} for x in rows), "unexpected stage")
        return (rank(rows) or rows)[0]

    files = inventory(root)
    require(files == manifest["files"], "offline bundle altered or incomplete")
    s = read(root / "summary.json")
    handoff = read(root / "handoff.json")
    items_present = bool(s["variants"])
    require(
        s["kind"] == "offline_proposal"
        and not s["gpu_verified"]
        and (s["recommendations"] or (s["until"] == "asm" and items_present))
        and handoff["summary_sha256"] == files["summary.json"]
        and handoff["requires_gpu_validation"],
        "invalid handoff",
    )
    from contract import load_candidate, validate_plan

    from S3_asm import gpu_baseline

    plan = root / "design/plan.json"
    data = read(plan)
    validate_plan(data)
    frozen = read(root / "frozen.json")
    require(
        frozen["schema"] == SCHEMA
        and frozen["plan_sha256"] == sha(plan)
        and frozen.get("waves") == wave_contract(data)
        and s.get("baseline_validation") == "gfx1100-full"
        and [c["symbol"] for c in s["candidates"]] == data["validation_order"],
        "unverified candidate queue",
    )
    items = read(root / "alternatives.json")
    normalized = s.get("ranking") == RANKING
    if not normalized:
        require(
            "ranking" not in s
            and not any("flop_per_sclk" in x for x in items)
            and not any(row["frozen_ir"].get("fragment_depths") for row in data["candidates"]),
            "missing full-grid ranking",
        )
    verified = set()
    for c in s["candidates"]:
        if c["status"] != "generated":
            continue
        key = c["symbol"]
        require(c.get("verified_stages") == list(gpu_baseline.STAGES), "missing GPU checks")
        cand = load_candidate(plan, key)
        folder = root / "candidates" / key
        gpu_baseline.check(cand, folder)
        expected = gpu_baseline.sources(folder, cand["kernel_symbol"])
        parents = [row for row in items if row["symbol"] == key and row["stage"] == "asm"]
        require(
            len(parents) == 1
            and root / parents[0]["source"] == expected["flat" if s["until"] == "isa_opt" else "asm"],
            "unverified ASM parent",
        )
        require(c["problem"] == cand["problem"], "problem drift")
        if normalized:
            group = "dual-path" if cand["model"]["block_mnk"][2] == 16 else "single-path"
            if data["constraints"]["mode"] != "peek-perf":
                group += "-" + digest(cand["problem"])[:12]
            require(c["group"] == group, "incorrect comparison group")
            rows = read(folder / "predictions.json")["rows"]
            actual = [item for item in items if item["symbol"] == key]
            projected = list(alternatives(SimpleNamespace(cand=cand), rows))
            require(len(projected) == len(actual), "prediction count drift")
            for model, item in zip(projected, actual):
                if model["stage"] == "asm" and s["until"] == "isa_opt":
                    model.update(
                        source=str(expected["flat"].relative_to(root)), source_sha256=sha(expected["flat"])
                    )
                require(item == dict(model, group=c["group"]), "prediction or ranking drift")
            require(
                all(x["source"] in handoff["priority"] for _, x in controls(actual)),
                "missing hardware controls",
            )
        verified.add(key)
    require(verified and verified == {x["symbol"] for x in items}, "unverified candidate")
    require(s["variants"] == len(items) and s["scored"] == len(rank(items)), "incorrect variant counts")
    flat = manifest.get("kernel_format") == "flat"
    require(manifest.get("kernel_format") == s.get("kernel_format"), "format drift")
    known = set()
    for row in items:
        require(files[row["source"]] == row["source_sha256"], "source drift")
        if flat and row["stage"] == "asm":
            path = Path(row["source"])
            require(path.name.endswith(".flat.s"), "expected Flat ASM")
            structured = path.with_suffix("").with_suffix(".s")
            require(
                flat_isa((root / structured).read_text()) == (root / path).read_text(),
                "flat baseline drift",
            )
        if row["parent"]:
            require((row["symbol"], row["parent"]) in known, "missing parent")
        known.add((row["symbol"], row["variant"]))
    require(set(handoff["priority"]) <= {x["source"] for x in items}, "invalid priority")
    for c in s["candidates"]:
        if "exported" in c:
            own = [x for x in items if x["symbol"] == c["symbol"]]
            best = winner_of(own)
            e = c["exported"]
            require(
                files[e["file"]] == e["sha256"] == best["source_sha256"]
                and e["variant"] == best["variant"],
                "wrong named export",
            )
            if flat:
                text = (root / e["file"]).read_text()
                require(text == flat_isa(text), "expected flat kernel")
    if s["until"] == "asm" and not s["recommendations"]:
        require(
            len({x["symbol"] for x in items}) == len(items)
            and all(x["stage"] == "asm" and x["parent"] is None for x in items),
            "expected one ASM baseline per design",
        )
        for item in items:
            file = Path(item["source"]).with_suffix(".flat.s")
            require(files[str(file)] == files["kernels/" + file.name], "flat export mismatch")
    if s["until"] == "isa_opt":
        labels = [pick["group"] for pick in s["recommendations"]]
        default = min(
            s["recommendations"],
            key=lambda x: (x["label"] == "fallback", not x["group"].startswith("single-path")),
        )
        require(s["default_group"] == default["group"], "wrong default comparison group")
        require(
            len(labels) == len(set(labels))
            and set(labels) == {x["group"] for x in items}
            and s["default_group"] in labels,
            "missing representative",
        )
    for pick in s["recommendations"]:
        group = [x for x in items if x["group"] == pick["group"]]
        if not normalized:
            sizes = {
                (c["problem"]["m"], c["problem"]["n"])
                for c in s["candidates"]
                if c.get("group") == pick["group"]
            }
            require(len(sizes) == 1, "cannot rank differing M,N by raw cycles")
        winner = winner_of(group)
        ranked = rank(group)
        require(
            pick["label"] == ("recommended" if ranked else "fallback"), "incorrect recommendation label"
        )
        require(
            pick["ties"] == [x["source"] for x in ranked if score(x) == score(winner)]
            and pick["top3"] == [x["source"] for x in ranked[:3]]
            and all(path in handoff["priority"] for path in pick["ties"]),
            "wrong ties or shortlist",
        )
        require(
            all(pick[k] == v for k, v in winner.items()) and files[pick["file"]] == winner["source_sha256"],
            "wrong representative",
        )
        if flat:
            text = (root / pick["file"]).read_text()
            require(text == flat_isa(text), "expected flat group winner")
        if pick["group"] == s["default_group"]:
            require(files[pick["label"] + ".s"] == winner["source_sha256"], "wrong exported source")
    return s
