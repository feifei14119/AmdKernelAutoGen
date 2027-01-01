"""Exercise phase checkpoints and the delivery boundary without a GPU."""

from pathlib import Path

import pytest
from asm_opt.core import save, sha
from S4_preSchedule.stage import export_store
from S5_isaOpt import core_prefix, stages
from S5_isaOpt.online import configuration


def test_online_store_default():
    preset = Path(__file__).resolve().parents[1] / "config/online_joint.json"
    assert configuration(preset, 1)["store_graph"] is True


def make_core(root):
    job = dict(context=dict(queue=["one", "two"]), steps={})
    best = dict(symbol="two", winner="selected", cycles=321)
    core = root / best["symbol"] / best["winner"]
    core.parent.mkdir()
    core.with_suffix(".s").write_text("core")
    core.with_suffix(".co").write_bytes(b"object")

    def checkpoint(key, record, start):
        assert key not in job["steps"]
        save(root / key, record)
        job["steps"][key] = sha(root / key)

    checkpoint("one.final.json", dict(winner="other"), 0)
    return job, best, core, checkpoint


def test_freeze_requires_every_confirmation_and_cannot_move(tmp_path):
    job, best, core, checkpoint = make_core(tmp_path)
    with pytest.raises(ValueError, match="confirmation incomplete"):
        stages.freeze(tmp_path, job, best, "budget", checkpoint)
    checkpoint("two.final.json", best, 0)
    first = stages.freeze(tmp_path, job, best, "budget", checkpoint)
    assert first == stages.freeze(tmp_path, job, best, "budget")
    with pytest.raises(ValueError, match="frozen core changed"):
        stages.freeze(tmp_path, job, best, "time", checkpoint)
    core.with_suffix(".co").write_bytes(b"changed")
    with pytest.raises(ValueError, match="frozen core changed"):
        stages.freeze(tmp_path, job, best, "budget", checkpoint)


@pytest.mark.parametrize("selected", ["serial", "trial"])
def test_writeback_is_bound_to_frozen_core(tmp_path, monkeypatch, selected):
    job, best, core, checkpoint = make_core(tmp_path)
    checkpoint("two.final.json", best, 0)
    core_row = stages.freeze(tmp_path, job, best, "budget", checkpoint)
    panel = dict(schema=stages.PROTOCOL, parent=best["winner"], selected=selected,
                 provisional="trial", freeze_sha256=job["steps"][stages.FREEZE],
                 search=dict(generated=5, pruned=4), seconds=0.5,
                 rows=[dict(id="serial", source_sha256=core_row["source_sha256"]), dict(id="trial")],
                 panels=[dict(samples=[[dict(p50=x)] for x in (100, 102, 83)])])
    checkpoint(stages.WRITEBACK, panel, 0)
    compared = []
    monkeypatch.setattr(core_prefix, "verify_binary", lambda *args: compared.append(args))
    output = tmp_path / "writeback/trial" if selected == "trial" else core
    result = stages.verify_output(tmp_path, job, best, "budget", output)
    assert result["tested"] == 1
    assert result["serial_cycles"] == 100
    assert result["selected_cycles"] == (83 if selected == "trial" else 100)
    assert compared == ([(core.with_suffix(".co"), output.with_suffix(".co"), "core")]
                        if selected == "trial" else [])
    save(tmp_path / stages.WRITEBACK, dict(panel, freeze_sha256="stale"))
    with pytest.raises(ValueError, match="not bound"):
        stages.verify_output(tmp_path, job, best, "budget", output)


def test_store_preschedule_replay_does_not_replace_core(tmp_path):
    source = tmp_path / "search.s"
    source.write_text("writeback")
    dest = tmp_path / "S4"
    dest.mkdir()
    (dest / "prescheduled.s").write_text("first")
    target = export_store(source, sha(source), dest)
    assert target.read_text() == "writeback"
    assert (dest / "prescheduled.s").read_text() == "first"
    target.write_text("tampered")
    with pytest.raises(ValueError, match="export drift"):
        export_store(source, sha(source), dest)


def test_resume_after_store_interrupt_never_reopens_core(tmp_path, monkeypatch):
    """Run the real checkpoint/selection path with CPU stand-ins for GPU operations."""
    from types import SimpleNamespace
    from asm_opt.core import read
    from clock_control import lease
    from S5_isaOpt import online, store_selection

    root = tmp_path / "search"
    calls = []
    symbol = "design"
    preset = Path(__file__).resolve().parents[1] / "config/default.json"

    plan = tmp_path / "plan.json"
    plan.write_text("{}")

    def inputs(*_):
        data = dict(knowledge_manifest={"controls": {}}, validation_order=[symbol],
                    candidates=[dict(symbol=symbol, frozen_ir=dict(waves_per_tg=1))])
        return data, {symbol: tmp_path}, dict(
            queue=[symbol], dep_mode=2, plan=sha(plan),
            model=online.model_id(), tools=online.tools(),
        )

    class Space:
        base = dict(id="flat")
        mapped = None

        def __init__(self, *args):
            self.cfg = args[-1]

        def build(self, dest, row):
            for ext in ("s", "co"):
                (dest / (row["id"]+"."+ext)).write_text("flat")

    def finalize(*args):
        calls.append("confirm")
        return dict(symbol=symbol, winner="flat", rate=100, ids=["flat", "flat"], cycles=321)

    def measure_store(out, best, space, ctx, device):
        freeze = read(out / stages.FREEZE)
        assert freeze["winner"] == best["winner"] and freeze["stop"] == "budget"
        calls.append("store")
        if calls.count("store") == 1:
            raise InterruptedError()
        return dict(schema=stages.PROTOCOL, parent=best["winner"], selected="serial",
                    provisional="serial", search=dict(generated=0, pruned=0), seconds=0.5,
                    rows=[dict(id="serial", source_sha256=freeze["source_sha256"])], panels=[])

    monkeypatch.setattr(lease, "current", lambda: None)
    monkeypatch.setattr(online.workpoint, "auto_requested", lambda: True)
    monkeypatch.setattr(online.fcntl, "flock", lambda *_: None)
    monkeypatch.setattr(online, "inputs", inputs)
    monkeypatch.setattr(online, "compile_hosts", lambda *_: None)
    monkeypatch.setattr(online, "Clock", lambda *_: SimpleNamespace(worker=SimpleNamespace(close=lambda: None)))
    monkeypatch.setattr(online, "Regression", lambda *_: SimpleNamespace(receipt={}))
    monkeypatch.setattr(online, "Space", Space)
    monkeypatch.setattr(online, "optimize", lambda *_: calls.append("core") or "budget")
    monkeypatch.setattr(online, "finalize", finalize)
    monkeypatch.setattr(store_selection, "run", measure_store)
    monkeypatch.setattr(store_selection, "delivery", lambda out, best, cfg: out / symbol / best["winner"])

    def run():
        return online.run(tmp_path / "plan.json", root, preset,
                          overrides=dict(att=False, periodic_seeds=0))

    with pytest.raises(InterruptedError):
        run()
    frozen = sha(root / stages.FREEZE)
    summary = run()
    assert calls == ["core", "confirm", "store", "store"]
    assert sha(root / stages.FREEZE) == frozen == read(root / stages.WRITEBACK)["freeze_sha256"]
    assert summary["winner"] == "flat" and summary["writeback"]["selected"] == "serial"
    ctx = read(root / "checkpoint.json")["context"]
    assert ctx["source_guard"] == online.source_guard.VERSION
    assert ctx["tools"] == summary["tools"] == online.tools()
