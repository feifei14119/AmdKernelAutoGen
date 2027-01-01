"""Self-contained, local visualization. Keep model and event units separate."""

from pathlib import Path

from .comparison import compare
from .core import canonical, digest, new, read, require, save, sha
from .experiment import manifest


def report(args):
    root = args.run.resolve()
    m = manifest(root)
    s = read(root / "search.json")
    graph = read(root / "analysis.json")
    mapping = read(root / "mapping.json")
    dest = new(args.out)
    comparisons, attempts, traces = [], [], {}
    for path in sorted((root / "attempts").glob("*/*")):
        if (path / "comparison.json").exists():
            record = read(path / "comparison.json")
            frozen = read(path / "policy.json")
            require(record["policy"] == digest(frozen), "comparison policy mismatch")
            recomputed = compare(record["pairs"], frozen["policy"])
            require(record == record | recomputed, "comparison drift")
            comparisons.append(record)
        if not (path / "result.json").exists():
            continue
        result = read(path / "result.json")
        require(result["manifest"] == digest(m), "attempt belongs to different manifest")
        for name, h in result.get("evidence", {}).items():
            require(sha(path / name) == h, "attempt evidence changed: " + name)
        if result["status"] == "VERIFIED":
            require(
                sha(path / "candidate/kernel.co") == result["co"]
                and sha(path / "verify.json") == result["verification_sha256"],
                "stale verification",
            )
        attempts.append(result)
        if result["status"] == "VERIFIED" and (path / "ttrace.json").exists():
            data = read(path / "ttrace.json")
            require(data["co_sha256"] == result["co"], "trace identity mismatch")
            traces[path.name] = data["trace"]
    by_attempt = {a["attempt"]: a for a in attempts}
    for comp in comparisons:
        for name in ("reference", "candidate"):
            require(by_attempt[comp[name]]["status"] == "VERIFIED", "missing comparison evidence")
    verified = {a["variant"] for a in attempts if a["status"] == "VERIFIED"}
    pending = [k for k in s["archive"] if k not in verified]
    need = [k for k, v in s["archive"].items() if v.get("gpu_sim", {}).get("coverage") != "supported"]
    requests = (
        [
            {
                "action": "check existing observations or request independent measurement",
                "parameter": "uncovered gpu_sim window",
                "unit": "sclk",
                "target": m["target"],
                "variants": need,
                "impact": "window ranking only",
                "fallback": "model-independent exploration",
            }
        ]
        if need
        else []
    )
    data = {
        "manifest": m,
        "attempts": attempts,
        "comparisons": comparisons,
        "pending": pending,
        "uncovered_regions": s.get("uncovered_regions", []),
        "coverage": s["coverage"],
        "rejected": s["rejected"],
        "probes": requests,
        "stopped": s["stopped"],
    }
    for name, value in [
        ("report", data),
        ("comparison", comparisons),
        ("probe_requests", requests),
        ("pending", pending),
    ]:
        save(dest / (name + ".json"), value)
    (dest / "probe_requests.md").write_text(
        "# Hardware evidence\n\n"
        + (
            "Uncovered gpu_sim window · sclk · gfx1100 · window ranking only. See probe_requests.json."
            if need
            else "No requests."
        )
    )
    rows = [
        "# asm_opt · " + str(m["symbol"]),
        "",
        f"Legal {len(s['archive'])} · pending {len(pending)} · rejected {len(s['rejected'])}",
        "",
        "## Attempts",
        "",
    ]
    rows += [
        f"- {a['attempt']} · {a['variant']} · {a['status']} · {a.get('co', '')} " for a in attempts
    ]
    rows += ["", "## Independent comparisons", ""]
    rows += [
        f"- {c['variant']} · {c['verdict']} · ratio {c['ratio']:.5f} · {c['interval']}"
        for c in comparisons
    ]
    (dest / "report.md").write_text("\n".join(rows or []) + "\n")
    detail = {
        "report": data,
        "graph": graph,
        "mapping": mapping,
        "archive": s["archive"],
        "traces": traces,
    }
    html = Path(__file__).with_name("view.html").read_text()
    (dest / "report.html").write_text(
        html.replace("__PAYLOAD__", canonical(detail).replace("<", "\\u003c"))
    )
    return {"output": str(dest), "pending": len(pending), "verified": len(verified)}
