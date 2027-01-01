"""Rebuild portable offline Design reports without modifying or reranking the plan."""

import json
from hashlib import sha256
from pathlib import Path

from gemm_design import markdown_report
from gemm_pipeline import render_web
from requirements import report as feedback
from scheduler import artifacts


def companion(source, suffix, expected):
    path = source.with_suffix(suffix)
    if not path.is_file():
        return None
    content = path.read_bytes()
    if expected and sha256(content).hexdigest() != expected:
        raise ValueError(f"Design companion digest mismatch: {path.name}")
    return content


def inputs(source, data):
    """Check optional evidence before moving an existing managed delivery."""
    auto = data["automatic"]
    archive = auto.get("archive")
    files = {}
    rows = probes = None
    if archive:
        for suffix, key in ((".candidates.json", "index_sha256"), (".search.jsonl.gz", "sha256")):
            blob = companion(source, suffix, archive[key])
            if blob is not None:
                files[suffix] = blob
        if ".candidates.json" in files:
            index = json.loads(files[".candidates.json"])
            rows = index["candidates"]
            if index["archive_sha256"] != archive["sha256"] or not set(
                data["validation_order"]
            ).issubset({r["id"] for r in rows}):
                raise ValueError("Design index does not match frozen plan")

    expected = auto.get("probe_requests_sha256")
    probe = companion(source, ".probe_requests.json", expected)
    # The standalone CLI can split S1_design/plans and S1_design/report.
    root = Path(__file__).resolve().parent
    if probe is None and source.resolve().parent == root / "plans":
        probe = companion(root / "report" / source.name, ".probe_requests.json", expected)
    if probe is not None:
        record = json.loads(probe)
        if expected:
            probes = record
        elif rows is not None and (
            record.get("mode") == "search"
            and dict(record["summary"], sha256=record["profile"]["sha256"]) == data["profile_check"]
            and {i for g in record["groups"] for i in g["candidates"]} == {r["id"] for r in rows}
            and all(record["query"][k] == data["constraints"][k] for k in ("mode", "dtype", "cache"))
        ):
            probes = record
    return files, rows, probes


def rebuild(source, plan, data):
    files, rows, probes = inputs(source, data)
    report = plan.with_suffix(".md")
    for suffix, content in files.items():
        plan.with_suffix(suffix).write_bytes(content)
    for i, sym in enumerate(data["validation_order"]):
        suffix = ("." + sym if i else "") + ".pipeline"
        text = plan.with_suffix(suffix + ".json").read_text()
        plan.with_suffix(suffix + ".html").write_text(render_web(text))

    body = markdown_report(
        data, plan, report, sha256(plan.read_bytes()).hexdigest(),
        plan.with_suffix(".pipeline.json"), plan.with_suffix(".pipeline.html"),
    )
    if rows is not None:
        detail, extras = artifacts.report(data, plan, report, rows, have_archive=".search.jsonl.gz" in files)
        for path, text in extras.items():
            path.write_text(text)
        body += detail
    else:
        missing = data["automatic"]["missing_probes"]
        plan.with_suffix(".missing_probes.json").write_text(json.dumps(missing, ensure_ascii=False, indent=2))
        body += "\n缺少可核验的全量候选索引，仅展示冻结计划的入队设计。[探针缺项](plan.missing_probes.json)\n"
    if ".search.jsonl.gz" not in files:
        body += "\n未提供冻结搜索归档，无法提取其他候选。\n"
    if probes is not None:
        for path, text in feedback.files(probes, report).items():
            path.write_text(text)
        body += f"\n{feedback.headline(probes)} [参数需求](plan.probe_requests.md) · [JSON](plan.probe_requests.json)\n"
    else:
        body += "\n缺少可核验的完整探针需求记录，保留计划中的 profile_check 和探针缺项。\n"
    report.write_text(body)
