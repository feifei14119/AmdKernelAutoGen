"""A clean checkout must run without local outputs or archived regression tools."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_entry_and_dependency_boundary():
    assert {p.name for p in ROOT.glob("*.py")} == {"workflow.py"}
    for folder in ("workflow", "asm_opt_plugin", "S0_algorithm", "S1_design", "S2_hip",
                   "S3_asm", "S4_preSchedule", "S5_isaOpt", "S6_bench", "S7_report"):
        for p in (ROOT / folder).rglob("*.py"):
            if {"test", "tests", "out", "runs", "plans"} & set(p.relative_to(ROOT).parts):
                continue
            for node in ast.walk(ast.parse(p.read_bytes())):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [alias.name for alias in node.names]
                    if isinstance(node, ast.ImportFrom) and node.module:
                        names.append(node.module)
                    assert all("peekperf_regression" not in name.split(".") for name in names), p


def test_publish_keeps_report_sources_and_replaces_only_output(tmp_path, monkeypatch):
    from asm_opt.core import save
    from workflow import clean, stage_outputs
    from S7_report import report_web

    monkeypatch.setattr(clean, "ROOT", tmp_path)
    stage = tmp_path / "S7_report"
    stage.mkdir()
    source = stage / "report_web.py"
    source.write_text("source")
    delivery = tmp_path / "delivery"
    delivery.mkdir()
    save(delivery / "manifest.json", {"batch": "42"})
    (delivery / "recommended.s").write_text("asm")

    def build(batch, bundle, dest):
        dest.mkdir()
        (dest / "index.html").write_text("report")
        host = dest / "program"
        host.mkdir()
        (host / "host.cpp").write_text("host")
        (host / "run.sh").write_text("run")
        assembly = host / "kernel.s"
        assembly.write_bytes((bundle / "recommended.s").read_bytes())
        return assembly, "kernel", "archive"

    monkeypatch.setattr(report_web, "build", build)
    for _ in range(2):
        stage_outputs.publish_report(tmp_path / "42", delivery)
        assert source.read_text() == "source"
        assert (tmp_path / "out/archive/kernel.s").read_text() == "asm"
        assert (stage / "out/.generated").read_text().strip() == "42"


def test_custom_baseline_output_cannot_enter_sources(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import pytest
    from workflow import baseline, clean

    monkeypatch.setattr(clean, "ROOT", tmp_path)
    for name in ("workflow", "S1_design", "S3_asm", "S5_isaOpt", "S6_bench", "S7_report", "peekperf_regression"):
        dest = tmp_path / name / "custom"
        with pytest.raises(ValueError, match="protected workflow directory"):
            baseline.run(SimpleNamespace(out=dest), [])
        assert not dest.exists()
